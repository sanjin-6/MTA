import json
import logging
import math
import os
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import ValidationError

from backend.asr_pipeline import transcribe_audio
from backend.audio_utils import extract_audio_segment
from backend.llm_analyzer import (
    LLMAnalysisError,
    LLMConfigurationError,
    analyze_rcm,
)
from backend.rcm_workbook import export_workpaper, read_rcm_objectives
from backend.schemas import RCMPreview, RCMRootAnalysis, TranscriptResponse

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

MAX_AUDIO_BYTES = 500 * 1024 * 1024
MAX_WORKBOOK_BYTES = 50 * 1024 * 1024
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a"}

app = FastAPI(title="Audit Interview Assistant", version="0.1.0")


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


async def _save_audio_upload(upload: UploadFile) -> Path:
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
                if size > MAX_AUDIO_BYTES:
                    raise HTTPException(status_code=413, detail="Audio exceeds the 500 MB upload limit.")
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


@app.post("/rcm/preview", response_model=RCMPreview)
async def preview_rcm(file: Annotated[UploadFile, File()]) -> RCMPreview:
    content = _workbook_bytes(file.filename, await _read_upload(file, MAX_WORKBOOK_BYTES))
    try:
        return RCMPreview(objectives=read_rcm_objectives(content))
    except (ValueError, InvalidFileException) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/transcribe", response_model=TranscriptResponse)
async def transcribe(file: Annotated[UploadFile, File()]) -> TranscriptResponse:
    audio_path = await _save_audio_upload(file)
    try:
        segments = await run_in_threadpool(transcribe_audio, audio_path)
        return TranscriptResponse(segments=segments)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        logger.warning("Transcription could not be completed: %s", exc)
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    finally:
        audio_path.unlink(missing_ok=True)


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


@app.post("/analyze", response_model=RCMRootAnalysis)
async def analyze(
    file: Annotated[UploadFile, File()],
    transcript: Annotated[str, Form(min_length=1)],
) -> RCMRootAnalysis:
    if not transcript.strip():
        raise HTTPException(status_code=422, detail="Transcript must contain interview text.")
    content = _workbook_bytes(file.filename, await _read_upload(file, MAX_WORKBOOK_BYTES))
    try:
        objectives = read_rcm_objectives(content)
    except (ValueError, InvalidFileException) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    try:
        return await run_in_threadpool(analyze_rcm, objectives, transcript)
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LLMAnalysisError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.post("/export")
async def export(
    file: Annotated[UploadFile, File()],
    analysis: Annotated[str, Form(min_length=1)],
) -> StreamingResponse:
    content = _workbook_bytes(file.filename, await _read_upload(file, MAX_WORKBOOK_BYTES))
    try:
        parsed_analysis = RCMRootAnalysis.model_validate(json.loads(analysis))
        workbook = export_workpaper(content, parsed_analysis)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid analysis payload: {exc}") from exc
    except (ValueError, InvalidFileException) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return StreamingResponse(
        iter([workbook]),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="audit_workpaper.xlsx"'},
    )
