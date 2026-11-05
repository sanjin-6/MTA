import asyncio
from io import BytesIO
import json

import httpx
import pytest
from openpyxl import Workbook, load_workbook

from backend import main
from backend.main import app
from backend.llm_analyzer import LLMAnalysisError
from backend.schemas import (
    EvidenceReference,
    RCMRootAnalysis,
    RCMRowAnalysis,
    TranscriptCorrectionResponse,
    TranscriptSegment,
)


async def _request(method: str, path: str, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        return await client.request(method, path, **kwargs)


def _workbook_bytes() -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Key Procedure", "Control objective"])
    worksheet.append(["Manager review", "1. Approvals are authorized"])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


def test_health_endpoint() -> None:
    response = asyncio.run(_request("GET", "/health"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_export_sanitizes_unverifiable_evidence_and_lists_pending_review() -> None:
    analysis = RCMRootAnalysis(
        results=[
            RCMRowAnalysis(
                objective_no="1",
                current_control_activities="已完成审批",
                control_frequency="",
                walkthrough_document="",
                control_gap="",
                deficiency="",
                is_deficiency=False,
                reference="",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        start=1,
                        end=4,
                        quote="模型编造的内容",
                    )
                ],
            )
        ]
    )
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批"
    )

    response = asyncio.run(
        _request(
            "POST",
            "/export",
            files={
                "file": (
                    "controls.xlsx",
                    _workbook_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            data={
                "analysis": analysis.model_dump_json(),
                "transcript": transcript,
            },
        )
    )

    assert response.status_code == 200
    assert response.headers["x-pending-review-count"] == "1"
    workbook = load_workbook(BytesIO(response.content))
    assert "待复核清单" not in workbook.sheetnames
    main_sheet = next(
        name for name in workbook.sheetnames if not name.startswith("__MTA")
    )
    sheet = workbook[main_sheet]
    status_col = None
    issue_col = None
    for header_row in range(1, min(sheet.max_row, 50) + 1):
        for column in range(1, sheet.max_column + 1):
            header = str(sheet.cell(header_row, column).value or "").strip()
            if header == "Evidence Review Status":
                status_col = column
            elif header == "Evidence Review Issue":
                issue_col = column
    assert status_col is not None and issue_col is not None
    statuses = {
        str(sheet.cell(row, status_col).value)
        for row in range(1, sheet.max_row + 1)
    }
    assert "待人工复核" in statuses


def test_voiceprint_registration_listing_and_deletion(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    monkeypatch.setenv("XFYUN_VOICEPRINT_DB_PATH", str(tmp_path / "voiceprints.sqlite3"))
    calls: list[tuple[object, ...]] = []

    class FakeVoiceprintClient:
        def register(self, group, feature_id, name, audio_path) -> None:
            assert audio_path.is_file()
            calls.append(("register", group, feature_id, name))

        def delete(self, group, feature_id) -> None:
            calls.append(("delete", group, feature_id))

    monkeypatch.setattr(main, "XfyunVoiceprintClient", FakeVoiceprintClient)
    monkeypatch.setattr(main, "_ensure_voiceprint_group", lambda client: "test-group")

    async def run_voiceprint_flow() -> tuple[httpx.Response, httpx.Response, httpx.Response]:
        registered = await _request(
            "POST",
            "/voiceprints",
            files={"file": ("sample.wav", b"audio sample", "audio/wav")},
            data={"display_name": "王经理"},
        )
        feature_id = registered.json()["feature_id"]
        listed = await _request("GET", "/voiceprints")
        deleted = await _request("DELETE", f"/voiceprints/{feature_id}")
        return registered, listed, deleted

    registered, listed, deleted = asyncio.run(run_voiceprint_flow())

    assert registered.status_code == 201
    assert registered.json()["display_name"] == "王经理"
    assert listed.json() == [
        {
            "feature_id": registered.json()["feature_id"],
            "display_name": "王经理",
        }
    ]
    assert deleted.status_code == 204
    assert calls[0][0:1] == ("register",)
    assert calls[1][0:1] == ("delete",)
    assert asyncio.run(_request("GET", "/voiceprints")).json() == []


def test_transcription_job_publishes_sse_progress_and_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_transcribe(audio_path, progress_callback=None):
        assert audio_path.is_file()
        assert progress_callback is not None
        progress_callback(55, "正在进行语音识别与说话人分离")
        return [
            TranscriptSegment(
                start=0,
                end=1.25,
                speaker_id="Speaker 0",
                text="转录结果",
            )
        ]

    monkeypatch.setattr(main, "transcribe_audio", fake_transcribe)
    main._transcription_jobs.clear()

    async def run_job_flow() -> tuple[httpx.Response, httpx.Response]:
        submitted = await _request(
            "POST",
            "/jobs/transcription",
            files={"file": ("interview.wav", b"audio data", "audio/wav")},
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        status = await _request("GET", f"/jobs/{job_id}")
        for _ in range(100):
            if status.json()["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.01)
            status = await _request("GET", f"/jobs/{job_id}")
        events = await _request("GET", f"/jobs/{job_id}/events")
        return status, events

    status, events = asyncio.run(run_job_flow())

    assert status.status_code == 200
    assert status.json()["status"] == "completed"
    assert status.json()["progress"] == 100
    assert status.json()["segments"][0]["text"] == "转录结果"
    payloads = [
        json.loads(line.removeprefix("data: "))
        for line in events.text.splitlines()
        if line.startswith("data: ")
    ]
    assert payloads[0]["status"] == "queued"
    assert payloads[-1]["status"] == "completed"
    assert all(payload["status"] == "running" for payload in payloads[1:-1])
    assert any(payload["progress"] == 55 for payload in payloads)
    main._transcription_jobs.clear()


def test_transcription_job_exposes_failure_without_reporting_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_transcription(*args, **kwargs):
        raise RuntimeError("模型不可用")

    monkeypatch.setattr(main, "transcribe_audio", fail_transcription)
    main._transcription_jobs.clear()

    async def run_job_flow() -> httpx.Response:
        submitted = await _request(
            "POST",
            "/jobs/transcription",
            files={"file": ("interview.wav", b"audio data", "audio/wav")},
        )
        job_id = submitted.json()["job_id"]
        status = await _request("GET", f"/jobs/{job_id}")
        for _ in range(100):
            if status.json()["status"] == "failed":
                break
            await asyncio.sleep(0.01)
            status = await _request("GET", f"/jobs/{job_id}")
        return status

    status = asyncio.run(run_job_flow())

    assert status.json()["status"] == "failed"
    assert status.json()["error"] == "模型不可用"
    main._transcription_jobs.clear()


def test_transcription_job_rejects_unknown_id() -> None:
    response = asyncio.run(_request("GET", "/jobs/missing"))

    assert response.status_code == 404


def test_rcm_analysis_job_publishes_sse_progress_and_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_analyze(
        objectives,
        transcript,
        progress_callback=None,
        historical_rcm=None,
        warning_callback=None,
        batch_callback=None,
    ):
        assert transcript == "访谈逐字稿"
        assert historical_rcm is None
        assert progress_callback is not None
        progress_callback(35, "模型正在分析")
        assert warning_callback is not None
        warning_callback("测试警告：目标 1 缺少可播放证据")
        result = RCMRowAnalysis(
            objective_no=objectives[0].objective_no,
            current_control_activities="",
            control_frequency="",
            walkthrough_document="",
            control_gap="",
            deficiency="",
            is_deficiency=False,
            reference="",
        )
        assert batch_callback is not None
        batch_callback([result])
        return RCMRootAnalysis(results=[
            RCMRowAnalysis(
                objective_no=objectives[0].objective_no,
                current_control_activities="",
                control_frequency="",
                walkthrough_document="",
                control_gap="",
                deficiency="",
                is_deficiency=False,
                reference="",
            )
        ])

    monkeypatch.setattr(main, "analyze_rcm", fake_analyze)
    main._rcm_analysis_jobs.clear()

    async def run_job_flow() -> tuple[httpx.Response, httpx.Response]:
        submitted = await _request(
            "POST",
            "/jobs/rcm-analysis",
            files={"file": ("controls.xlsx", _workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"transcript": "访谈逐字稿"},
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        status = await _request("GET", f"/jobs/rcm-analysis/{job_id}")
        for _ in range(100):
            if status.json()["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.01)
            status = await _request("GET", f"/jobs/rcm-analysis/{job_id}")
        events = await _request("GET", f"/jobs/rcm-analysis/{job_id}/events")
        return status, events

    status, events = asyncio.run(run_job_flow())

    assert status.json()["status"] == "completed"
    assert status.json()["analysis"]["results"][0]["objective_no"] == "1"
    assert status.json()["warnings"] == ["测试警告：目标 1 缺少可播放证据"]
    assert status.json()["analysis"]["results"][0]["objective_no"] == "1"
    payloads = [
        json.loads(line.removeprefix("data: "))
        for line in events.text.splitlines()
        if line.startswith("data: ")
    ]
    assert payloads[0]["status"] == "queued"
    assert payloads[-1]["status"] == "completed"
    assert all(payload["status"] == "running" for payload in payloads[1:-1])
    assert any(payload["progress"] == 35 for payload in payloads)
    assert any(payload["stage"] == "model" for payload in payloads)
    assert any(payload.get("batch_results") for payload in payloads)
    main._rcm_analysis_jobs.clear()


def test_rcm_analysis_job_exposes_failure_and_unknown_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_analysis(*args, **kwargs):
        raise LLMAnalysisError("模型服务超时")

    monkeypatch.setattr(main, "analyze_rcm", fail_analysis)
    main._rcm_analysis_jobs.clear()

    async def run_job_flow() -> httpx.Response:
        submitted = await _request(
            "POST",
            "/jobs/rcm-analysis",
            files={"file": ("controls.xlsx", _workbook_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"transcript": "访谈逐字稿"},
        )
        job_id = submitted.json()["job_id"]
        status = await _request("GET", f"/jobs/rcm-analysis/{job_id}")
        for _ in range(100):
            if status.json()["status"] == "failed":
                break
            await asyncio.sleep(0.01)
            status = await _request("GET", f"/jobs/rcm-analysis/{job_id}")
        return status

    status = asyncio.run(run_job_flow())

    assert status.json()["status"] == "failed"
    assert status.json()["error"] == "模型服务超时"
    assert asyncio.run(_request("GET", "/jobs/rcm-analysis/missing")).status_code == 404
    assert asyncio.run(_request("GET", "/jobs/rcm-analysis/missing/events")).status_code == 404
    main._rcm_analysis_jobs.clear()


def test_rcm_analysis_job_accepts_historical_workpaper_without_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_analyze(
        objectives,
        transcript,
        progress_callback=None,
        historical_rcm=None,
        warning_callback=None,
        batch_callback=None,
    ):
        captured["transcript"] = transcript
        captured["historical_rcm"] = historical_rcm
        captured["objective_no"] = objectives[0].objective_no
        if progress_callback:
            progress_callback(50, "模型正在复核")
        return RCMRootAnalysis(results=[
            RCMRowAnalysis(
                objective_no=objectives[0].objective_no,
                current_control_activities="",
                control_frequency="",
                walkthrough_document="",
                control_gap="",
                deficiency="无",
                is_deficiency=False,
                reference="",
            )
        ])

    monkeypatch.setattr(main, "analyze_rcm", fake_analyze)
    main._rcm_analysis_jobs.clear()

    async def run_job_flow() -> httpx.Response:
        submitted = await _request(
            "POST",
            "/jobs/rcm-analysis",
            files={
                "historical_rcm_file": (
                    "history.xlsx",
                    _workbook_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        status = await _request("GET", f"/jobs/rcm-analysis/{job_id}")
        for _ in range(100):
            if status.json()["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.01)
            status = await _request("GET", f"/jobs/rcm-analysis/{job_id}")
        return status

    status = asyncio.run(run_job_flow())

    assert status.json()["status"] == "completed"
    assert captured["transcript"] == ""
    assert isinstance(captured["historical_rcm"], str)
    assert "history.xlsx" in captured["historical_rcm"]
    assert captured["objective_no"] == "1"
    main._rcm_analysis_jobs.clear()


def test_rcm_analysis_job_accepts_historical_csv_with_transcript(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_analyze(
        objectives,
        transcript,
        progress_callback=None,
        historical_rcm=None,
        warning_callback=None,
        batch_callback=None,
    ):
        captured["transcript"] = transcript
        captured["historical_rcm"] = historical_rcm
        return RCMRootAnalysis(results=[
            RCMRowAnalysis(
                objective_no=objectives[0].objective_no,
                current_control_activities="",
                control_frequency="",
                walkthrough_document="",
                control_gap="",
                deficiency="无",
                is_deficiency=False,
                reference="",
            )
        ])

    monkeypatch.setattr(main, "analyze_rcm", fake_analyze)
    main._rcm_analysis_jobs.clear()
    historical_csv = (
        "Control objective No.,Control objective,Key Procedure,Deficiency\n"
        "1,Bank reconciliation.,Monthly,无\n"
    ).encode("utf-8")

    async def run_job_flow() -> httpx.Response:
        submitted = await _request(
            "POST",
            "/jobs/rcm-analysis",
            files={
                "file": (
                    "controls.xlsx",
                    _workbook_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
                "historical_rcm_file": ("history.csv", historical_csv, "text/csv"),
            },
            data={"transcript": "新访谈逐字稿"},
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        status = await _request("GET", f"/jobs/rcm-analysis/{job_id}")
        for _ in range(100):
            if status.json()["status"] in {"completed", "failed"}:
                break
            await asyncio.sleep(0.01)
            status = await _request("GET", f"/jobs/rcm-analysis/{job_id}")
        return status

    status = asyncio.run(run_job_flow())

    assert status.json()["status"] == "completed"
    assert captured["transcript"] == "新访谈逐字稿"
    assert "history.csv" in captured["historical_rcm"]
    main._rcm_analysis_jobs.clear()



def test_transcript_correction_endpoint_returns_corrected_segments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        main,
        "correct_transcript",
        lambda segments: TranscriptCorrectionResponse(
            segments=[
                TranscriptSegment(
                    start=0,
                    end=1,
                    speaker_id="Speaker 0",
                    text="已校对文本",
                )
            ]
        ),
    )
    response = asyncio.run(
        _request(
            "POST",
            "/transcript/correct",
            json={
                "segments": [
                    {
                        "start": 0,
                        "end": 1,
                        "speaker_id": "Speaker 0",
                        "text": "原始文本",
                    }
                ]
            },
        )
    )

    assert response.status_code == 200
    assert response.json()["segments"][0]["text"] == "已校对文本"


def test_rcm_preview_endpoint() -> None:
    response = asyncio.run(
        _request(
            "POST",
            "/rcm/preview",
            files={
                "file": (
                    "sample.xlsx",
                    _workbook_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
    )

    assert response.status_code == 200
    assert response.json()["objectives"][0]["objective_no"] == "1"
    assert response.json()["objectives"][0]["key_procedure"] == "Manager review"


def test_rcm_preview_rejects_wrong_file_type() -> None:
    response = asyncio.run(
        _request(
            "POST",
            "/rcm/preview",
            files={"file": ("sample.csv", b"a,b", "text/csv")},
        )
    )

    assert response.status_code == 400


def test_audio_segment_endpoint_returns_wav(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    def fake_extract_audio_segment(audio_path: str, start: float, end: float) -> bytes:
        captured.update(start=start, end=end)
        return b"RIFF\x00\x00\x00\x00WAVE"

    monkeypatch.setattr(main, "extract_audio_segment", fake_extract_audio_segment)
    response = asyncio.run(
        _request(
            "POST",
            "/audio/segment",
            files={"file": ("interview.mp3", b"audio data", "audio/mpeg")},
            data={"start": "1.25", "end": "3.75"},
        )
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.content.startswith(b"RIFF")
    assert captured == {"start": 1.25, "end": 3.75}


@pytest.mark.parametrize(
    ("start", "end"),
    [("4", "4"), ("nan", "5"), ("0", "inf")],
)
def test_audio_segment_rejects_invalid_timestamps(
    monkeypatch: pytest.MonkeyPatch, start: str, end: str
) -> None:
    def fail_if_called(*args: object) -> bytes:
        pytest.fail("Audio extraction must not run for invalid timestamps.")

    monkeypatch.setattr(main, "extract_audio_segment", fail_if_called)
    response = asyncio.run(
        _request(
            "POST",
            "/audio/segment",
            files={"file": ("interview.wav", b"audio data", "audio/wav")},
            data={"start": start, "end": end},
        )
    )

    assert response.status_code == 422
