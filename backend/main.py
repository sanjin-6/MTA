import asyncio
import json
import logging
import math
import os
import tempfile
import threading
import uuid
from dataclasses import dataclass, field
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Annotated

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import ValidationError

from backend.asr_pipeline import TranscriptionResult, transcribe_audio
from backend.audio_utils import extract_audio_segment
from backend import voiceprint_store
from backend.llm_analyzer import (
    LLMAnalysisError,
    LLMConfigurationError,
    analyze_rcm,
    sanitize_analysis_for_export,
)
from backend.rcm_workbook import export_workpaper, read_rcm_objectives
from backend.rcm_history import parse_historical_rcm, read_rcm_objectives_from_csv
from backend.transcript_correction import correct_transcript
from backend.schemas import (
    RCMPreview,
    RCMAnalysisJobResponse,
    RCMObjective,
    RCMRootAnalysis,
    RCMRowAnalysis,
    TranscriptCorrectionRequest,
    TranscriptCorrectionResponse,
    TranscriptResponse,
    TranscriptionJobResponse,
    TranscriptSegment,
    VoiceprintProfile,
)
from backend.xfyun_voiceprint import (
    VoiceprintConfigurationError,
    VoiceprintError,
    XfyunVoiceprintClient,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = Path(os.getenv("LOG_DIR", str(PROJECT_ROOT / "logs")))
LOG_FILE = LOG_DIR / "backend.log"


def _configure_logging() -> None:
    level = os.getenv("LOG_LEVEL", "INFO").upper()
    root = logging.getLogger()
    if getattr(root, "_mta_file_handler", None) is not None:
        return
    root.setLevel(level)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not any(
        isinstance(handler, logging.StreamHandler)
        and not isinstance(handler, RotatingFileHandler)
        for handler in root.handlers
    ):
        stream_handler = logging.StreamHandler()
        stream_handler.setFormatter(formatter)
        root.addHandler(stream_handler)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            LOG_FILE,
            maxBytes=int(os.getenv("LOG_MAX_BYTES", str(10 * 1024 * 1024))),
            backupCount=int(os.getenv("LOG_BACKUP_COUNT", "5")),
            encoding="utf-8",
        )
    except OSError as exc:
        root.warning(
            "File logging unavailable at %s; continuing with console logging: %s",
            LOG_FILE,
            exc,
        )
        return
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)
    # Mark configured run so duplicate imports (e.g. in tests) do not add handlers again.
    try:
        setattr(root, "_mta_file_handler", file_handler)
    except AttributeError:
        pass


_configure_logging()
logger = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 500 * 1024 * 1024
MAX_WORKBOOK_BYTES = 50 * 1024 * 1024
MAX_STORED_TRANSCRIPTION_JOBS = 100
MAX_STORED_RCM_ANALYSIS_JOBS = 100
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a"}

app = FastAPI(title="Audit Interview Assistant", version="0.1.0")

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


@dataclass
class _TranscriptionJob:
    response: TranscriptionJobResponse
    events: list[dict[str, object]] = field(default_factory=list)


_transcription_jobs: dict[str, _TranscriptionJob] = {}
_transcription_tasks: dict[str, asyncio.Task[None]] = {}


@dataclass
class _RCMAnalysisJob:
    response: RCMAnalysisJobResponse
    events: list[dict[str, object]] = field(default_factory=list)


_rcm_analysis_jobs: dict[str, _RCMAnalysisJob] = {}
_rcm_analysis_tasks: dict[str, asyncio.Task[None]] = {}
def _positive_env_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if raw.isdigit() and int(raw) >= 1:
        return int(raw)
    return default


_asr_semaphore = asyncio.Semaphore(_positive_env_int("ASR_CONCURRENCY", 3))


def _publish_job_event(job_id: str, response: TranscriptionJobResponse) -> None:
    job = _transcription_jobs.get(job_id)
    if job is None:
        return
    job.response = response
    job.events.append(response.model_dump(mode="json"))


def _publish_rcm_analysis_event(job_id: str, response: RCMAnalysisJobResponse) -> None:
    job = _rcm_analysis_jobs.get(job_id)
    if job is None or job.response.status in {"completed", "failed"}:
        return
    if response.analysis is None and job.response.analysis is not None:
        response = response.model_copy(
            update={
                "analysis": job.response.analysis,
                "batch_results": response.batch_results or job.response.batch_results,
            }
        )
    job.response = response
    job.events.append(response.model_dump(mode="json"))


async def _run_rcm_analysis_job(
    job_id: str,
    objectives: list[RCMObjective],
    transcript: str,
    historical_rcm: str | None = None,
) -> None:
    job = _rcm_analysis_jobs[job_id]
    _publish_rcm_analysis_event(
        job_id,
        job.response.model_copy(
            update={
                "status": "running",
                "progress": 5,
                "stage": "preparing",
                "message": "正在准备 RCM 分析",
            }
        ),
    )
    event_loop = asyncio.get_running_loop()
    analysis_warnings: list[str] = []
    partial_results: dict[str, RCMRowAnalysis] = {}
    warnings_lock = threading.Lock()

    def report_warning(message: str) -> None:
        logger.warning("RCM analysis job %s: %s", job_id, message)
        with warnings_lock:
            if message not in analysis_warnings:
                analysis_warnings.append(message)

    def report_progress(progress: int, message: str) -> None:
        stage = (
            "preparing"
            if progress <= 10
            else "connecting"
            if progress <= 20
            else "validating"
            if progress >= 85
            else "model"
        )
        event_loop.call_soon_threadsafe(
            _publish_rcm_analysis_event,
            job_id,
            RCMAnalysisJobResponse(
                job_id=job_id,
                status="running",
                progress=progress,
                stage=stage,
                message=message,
            ),
        )

    def report_batch(results: list[RCMRowAnalysis]) -> None:
        with warnings_lock:
            partial_results.update(
                {result.objective_no: result for result in results}
            )
            snapshot = [
                result.model_copy(deep=True)
                for result in partial_results.values()
            ]

        def publish() -> None:
            current = _rcm_analysis_jobs[job_id].response
            _publish_rcm_analysis_event(
                job_id,
                current.model_copy(
                    update={
                        "batch_results": [
                            result.model_copy(deep=True) for result in results
                        ],
                        "analysis": RCMRootAnalysis(results=snapshot),
                        "message": f"已收到 {len(snapshot)} 项控制目标的阶段性分析结果",
                    }
                ),
            )

        event_loop.call_soon_threadsafe(publish)

    try:
        analysis = await run_in_threadpool(
            analyze_rcm,
            objectives,
            transcript,
            report_progress,
            historical_rcm,
            report_warning,
            report_batch,
        )
        _publish_rcm_analysis_event(
            job_id,
            RCMAnalysisJobResponse(
                job_id=job_id,
                status="completed",
                progress=100,
                stage="completed",
                message="RCM 诊断完成",
                analysis=analysis,
                warnings=analysis_warnings.copy(),
            ),
        )
    except LLMAnalysisError as exc:
        logger.error("RCM analysis job %s failed: %s", job_id, exc)
        _publish_rcm_analysis_event(
            job_id,
            RCMAnalysisJobResponse(
                job_id=job_id,
                status="failed",
                progress=job.response.progress,
                stage="failed",
                message="RCM 诊断失败",
                error=str(exc),
            ),
        )
    except Exception as exc:
        logger.exception("RCM analysis job %s failed.", job_id)
        _publish_rcm_analysis_event(
            job_id,
            RCMAnalysisJobResponse(
                job_id=job_id,
                status="failed",
                progress=job.response.progress,
                stage="failed",
                message="RCM 诊断失败",
                error=str(exc),
            ),
        )
    finally:
        _rcm_analysis_tasks.pop(job_id, None)


async def _run_transcription_job(job_id: str, audio_path: Path) -> None:
    job = _transcription_jobs[job_id]
    _publish_job_event(
        job_id,
        job.response.model_copy(
            update={"status": "running", "progress": 5, "message": "正在启动转录任务"}
        ),
    )
    event_loop = asyncio.get_running_loop()

    def report_progress(progress: int, message: str) -> None:
        event_loop.call_soon_threadsafe(
            _publish_job_event,
            job_id,
            TranscriptionJobResponse(
                job_id=job_id,
                status="running",
                progress=progress,
                message=message,
            ),
        )

    try:
        async with _asr_semaphore:
            result = await run_in_threadpool(transcribe_audio, audio_path, report_progress)
        if isinstance(result, TranscriptionResult):
            segments = result.segments
            speaker_matches = result.speaker_matches
        else:
            segments = result
            speaker_matches = []
        _publish_job_event(
            job_id,
            TranscriptionJobResponse(
                job_id=job_id,
                status="completed",
                progress=100,
                message="转录完成",
                segments=segments,
                speaker_matches=speaker_matches,
            ),
        )
    except Exception as exc:
        logger.exception("Transcription job %s failed.", job_id)
        _publish_job_event(
            job_id,
            TranscriptionJobResponse(
                job_id=job_id,
                status="failed",
                progress=job.response.progress,
                message="转录失败",
                error=str(exc),
            ),
        )
    finally:
        audio_path.unlink(missing_ok=True)
        _transcription_tasks.pop(job_id, None)


async def _read_upload(upload: UploadFile, maximum_bytes: int) -> bytes:
    data = bytearray()
    while chunk := await upload.read(1024 * 1024):
        data.extend(chunk)
        if len(data) > maximum_bytes:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds the {maximum_bytes // (1024 * 1024)} MB upload limit.",
            )
    return bytes(data)


def _ensure_voiceprint_group(client: XfyunVoiceprintClient) -> str:
    group = voiceprint_store.group_id()
    if not voiceprint_store.is_group_created():
        try:
            client.create_group(group)
        except VoiceprintError:
            try:
                client.query_features(group)
            except VoiceprintError:
                raise
        voiceprint_store.mark_group_created()
    return group


async def _save_audio_upload(
    upload: UploadFile, maximum_bytes: int = MAX_AUDIO_BYTES
) -> Path:
    extension = Path(upload.filename or "").suffix.lower()
    if extension not in AUDIO_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Audio must be an MP3, WAV, or M4A file.")
    handle = tempfile.NamedTemporaryFile(prefix="audit-audio-", suffix=extension, delete=False)
    path = Path(handle.name)
    completed = False
    try:
        size = 0
        with handle:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > maximum_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Audio exceeds the {maximum_bytes // (1024 * 1024)} MB upload limit.",
                    )
                handle.write(chunk)
        completed = True
    finally:
        if not completed:
            path.unlink(missing_ok=True)
    return path


def _workbook_bytes(filename: str | None, content: bytes) -> bytes:
    if Path(filename or "").suffix.lower() != ".xlsx":
        raise HTTPException(status_code=400, detail="RCM workbook must be an .xlsx file.")
    return content


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/voiceprints", response_model=list[VoiceprintProfile])
async def list_voiceprints() -> list[VoiceprintProfile]:
    return [VoiceprintProfile(**profile) for profile in voiceprint_store.profiles()]


@app.post("/voiceprints", response_model=VoiceprintProfile, status_code=201)
async def register_voiceprint(
    file: Annotated[UploadFile, File()],
    display_name: Annotated[str, Form(min_length=1, max_length=100)],
) -> VoiceprintProfile:
    name = display_name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="显示姓名不能为空。")
    audio_path = await _save_audio_upload(file, maximum_bytes=25 * 1024 * 1024)
    try:
        client = XfyunVoiceprintClient()
        group = await run_in_threadpool(_ensure_voiceprint_group, client)
        feature_id = voiceprint_store.new_feature_id()
        await run_in_threadpool(client.register, group, feature_id, name, audio_path)
        voiceprint_store.add_profile(feature_id, name)
        return VoiceprintProfile(feature_id=feature_id, display_name=name)
    except VoiceprintConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except VoiceprintError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        audio_path.unlink(missing_ok=True)


@app.delete("/voiceprints/{feature_id}", status_code=204)
async def delete_voiceprint(feature_id: str) -> Response:
    if voiceprint_store.profile_name(feature_id) is None:
        raise HTTPException(status_code=404, detail="声纹档案不存在。")
    try:
        client = XfyunVoiceprintClient()
        await run_in_threadpool(client.delete, voiceprint_store.group_id(), feature_id)
        voiceprint_store.remove_profile(feature_id)
    except VoiceprintConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except VoiceprintError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return Response(status_code=204)


@app.post("/jobs/transcription", response_model=TranscriptionJobResponse, status_code=202)
async def start_transcription_job(
    file: Annotated[UploadFile, File()],
) -> TranscriptionJobResponse:
    audio_path = await _save_audio_upload(file)
    for old_job_id, old_job in list(_transcription_jobs.items()):
        if len(_transcription_jobs) < MAX_STORED_TRANSCRIPTION_JOBS:
            break
        if old_job.response.status in {"completed", "failed"}:
            _transcription_jobs.pop(old_job_id, None)
            _transcription_tasks.pop(old_job_id, None)
    if len(_transcription_jobs) >= MAX_STORED_TRANSCRIPTION_JOBS:
        audio_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=503,
            detail="Too many transcription jobs are running. Wait for one to finish and retry.",
        )
    job_id = uuid.uuid4().hex
    response = TranscriptionJobResponse(
        job_id=job_id,
        status="queued",
        progress=0,
        message="已接收音频，等待转录",
    )
    _transcription_jobs[job_id] = _TranscriptionJob(
        response=response,
        events=[response.model_dump(mode="json")],
    )
    _transcription_tasks[job_id] = asyncio.create_task(
        _run_transcription_job(job_id, audio_path)
    )
    return response


@app.get("/jobs/{job_id}", response_model=TranscriptionJobResponse)
async def get_transcription_job(job_id: str) -> TranscriptionJobResponse:
    job = _transcription_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Transcription job was not found.")
    return job.response


@app.get("/jobs/{job_id}/events")
async def transcription_job_events(job_id: str) -> StreamingResponse:
    if job_id not in _transcription_jobs:
        raise HTTPException(status_code=404, detail="Transcription job was not found.")

    async def stream_events():
        event_index = 0
        last_heartbeat = asyncio.get_running_loop().time()
        while True:
            job = _transcription_jobs.get(job_id)
            if job is None:
                return
            while event_index < len(job.events):
                event = job.events[event_index]
                event_index += 1
                yield f"event: progress\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if job.response.status in {"completed", "failed"}:
                return
            await asyncio.sleep(0.25)
            now = asyncio.get_running_loop().time()
            if now - last_heartbeat >= 15:
                yield ": keep-alive\n\n"
                last_heartbeat = now

    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="frontend-assets")


@app.get("/")
async def frontend_index() -> FileResponse:
    index_path = FRONTEND_DIST / "index.html"
    if not index_path.is_file():
        raise HTTPException(
            status_code=503,
            detail="Frontend assets are not built. Run `npm run build` in the frontend directory.",
        )
    return FileResponse(index_path)


@app.post("/rcm/preview", response_model=RCMPreview)
async def preview_rcm(file: Annotated[UploadFile, File()]) -> RCMPreview:
    content = _workbook_bytes(file.filename, await _read_upload(file, MAX_WORKBOOK_BYTES))
    try:
        return RCMPreview(objectives=read_rcm_objectives(content))
    except (ValueError, InvalidFileException) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/transcribe",  response_model=TranscriptResponse)
async def transcribe(file: Annotated[UploadFile, File()]) -> TranscriptResponse:
    audio_path = await _save_audio_upload(file)
    try:
        result = await run_in_threadpool(transcribe_audio, audio_path)
        if isinstance(result, TranscriptionResult):
            return TranscriptResponse(
                segments=result.segments,
                speaker_matches=result.speaker_matches,
            )
        return TranscriptResponse(segments=result)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        logger.warning("Transcription could not be completed: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        audio_path.unlink(missing_ok=True)


@app.post("/transcript/correct", response_model=TranscriptCorrectionResponse)
async def correct_transcript_endpoint(
    request: Annotated[TranscriptCorrectionRequest, Body()],
) -> TranscriptCorrectionResponse:
    try:
        return await run_in_threadpool(correct_transcript, request.segments)
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LLMAnalysisError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/audio/segment")
async def audio_segment(
    file: Annotated[UploadFile, File()],
    start: Annotated[float, Form(ge=0)],
    end: Annotated[float, Form(gt=0)],
) -> Response:
    if not math.isfinite(start) or not math.isfinite(end) or end <= start:
        raise HTTPException(status_code=422, detail="Segment end must be greater than its start.")
    audio_path = await _save_audio_upload(file)
    try:
        segment = await run_in_threadpool(extract_audio_segment, audio_path, start, end)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        audio_path.unlink(missing_ok=True)
    return Response(content=segment, media_type="audio/wav", headers={"Cache-Control": "no-store"})


def _objectives_from(content: bytes, filename: str | None) -> list[RCMObjective]:
    if Path(filename or "").suffix.lower() == ".csv":
        return read_rcm_objectives_from_csv(content)
    return read_rcm_objectives(content)


async def _resolve_rcm_inputs(
    file: UploadFile | None,
    historical_rcm_file: UploadFile | None,
) -> tuple[bytes, str | None]:
    historical_rcm: str | None = None
    historical_content: bytes | None = None
    if historical_rcm_file is not None:
        historical_content = await _read_upload(historical_rcm_file, MAX_WORKBOOK_BYTES)
        historical_rcm = parse_historical_rcm(historical_content, historical_rcm_file.filename)

    if file is not None:
        content = _workbook_bytes(file.filename, await _read_upload(file, MAX_WORKBOOK_BYTES))
        return content, historical_rcm
    if historical_content is None:
        raise HTTPException(
            status_code=422,
            detail="请上传 RCM 工作簿或历史 RCM 底稿表格。",
        )
    return historical_content, historical_rcm


@app.post("/analyze", response_model=RCMRootAnalysis)
async def analyze(
    file: Annotated[UploadFile | None, File()] = None,
    transcript: Annotated[str, Form()] = "",
    historical_rcm_file: Annotated[UploadFile | None, File()] = None,
) -> RCMRootAnalysis:
    content, historical_rcm = await _resolve_rcm_inputs(file, historical_rcm_file)
    if not transcript.strip() and not historical_rcm:
        raise HTTPException(
            status_code=422,
            detail="请在访谈逐字稿与历史 RCM 底稿中至少提供一项。",
        )
    try:
        objectives = _objectives_from(content, file.filename if file else historical_rcm_file.filename if historical_rcm_file else None)
    except (ValueError, InvalidFileException) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        return await run_in_threadpool(
            analyze_rcm, objectives, transcript.strip(), None, historical_rcm
        )
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LLMAnalysisError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post(
    "/jobs/rcm-analysis",
    response_model=RCMAnalysisJobResponse,
    status_code=202,
)
async def create_rcm_analysis_job(
    file: Annotated[UploadFile | None, File()] = None,
    transcript: Annotated[str, Form()] = "",
    historical_rcm_file: Annotated[UploadFile | None, File()] = None,
) -> RCMAnalysisJobResponse:
    content, historical_rcm = await _resolve_rcm_inputs(file, historical_rcm_file)
    if not transcript.strip() and not historical_rcm:
        raise HTTPException(
            status_code=422,
            detail="请在访谈逐字稿与历史 RCM 底稿中至少提供一项。",
        )
    filename = file.filename if file else historical_rcm_file.filename if historical_rcm_file else None
    try:
        objectives = _objectives_from(content, filename)
    except (ValueError, InvalidFileException) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    for old_job_id, old_job in list(_rcm_analysis_jobs.items()):
        if len(_rcm_analysis_jobs) < MAX_STORED_RCM_ANALYSIS_JOBS:
            break
        if old_job.response.status in {"completed", "failed"}:
            _rcm_analysis_jobs.pop(old_job_id, None)
            _rcm_analysis_tasks.pop(old_job_id, None)
    if len(_rcm_analysis_jobs) >= MAX_STORED_RCM_ANALYSIS_JOBS:
        raise HTTPException(
            status_code=503,
            detail="Too many RCM analysis jobs are running. Wait for one to finish and retry.",
        )

    job_id = uuid.uuid4().hex
    response = RCMAnalysisJobResponse(
        job_id=job_id,
        status="queued",
        progress=0,
        stage="queued",
        message="已接收诊断任务，等待分析",
    )
    _rcm_analysis_jobs[job_id] = _RCMAnalysisJob(
        response=response,
        events=[response.model_dump(mode="json")],
    )
    _rcm_analysis_tasks[job_id] = asyncio.create_task(
        _run_rcm_analysis_job(job_id, objectives, transcript.strip(), historical_rcm)
    )
    return response


@app.get(
    "/jobs/rcm-analysis/{job_id}",
    response_model=RCMAnalysisJobResponse,
)
async def get_rcm_analysis_job(job_id: str) -> RCMAnalysisJobResponse:
    job = _rcm_analysis_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="RCM analysis job was not found.")
    return job.response


@app.get("/jobs/rcm-analysis/{job_id}/events")
async def rcm_analysis_job_events(job_id: str) -> StreamingResponse:
    if job_id not in _rcm_analysis_jobs:
        raise HTTPException(status_code=404, detail="RCM analysis job was not found.")

    async def stream_events():
        event_index = 0
        last_heartbeat = asyncio.get_running_loop().time()
        while True:
            job = _rcm_analysis_jobs.get(job_id)
            if job is None:
                return
            while event_index < len(job.events):
                event = job.events[event_index]
                event_index += 1
                yield f"event: progress\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            if job.response.status in {"completed", "failed"}:
                return
            await asyncio.sleep(0.25)
            now = asyncio.get_running_loop().time()
            if now - last_heartbeat >= 15:
                yield ": keep-alive\n\n"
                last_heartbeat = now

    return StreamingResponse(
        stream_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/export")
async def export(
    file: Annotated[UploadFile, File()],
    analysis: Annotated[str, Form(min_length=1)],
    transcript: Annotated[str, Form()] = "",
) -> StreamingResponse:
    content = _workbook_bytes(file.filename, await _read_upload(file, MAX_WORKBOOK_BYTES))
    try:
        parsed_analysis = RCMRootAnalysis.model_validate(json.loads(analysis))
        sanitized_analysis, pending_issues = sanitize_analysis_for_export(
            parsed_analysis, transcript
        )
        workbook = export_workpaper(content, sanitized_analysis, pending_issues)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid analysis payload: {exc}") from exc
    except LLMAnalysisError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (ValueError, InvalidFileException) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return StreamingResponse(
        iter([workbook]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": 'attachment; filename="audit_workpaper.xlsx"',
            "X-Pending-Review-Count": str(len(pending_issues)),
        },
    )
