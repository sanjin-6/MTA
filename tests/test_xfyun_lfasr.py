import base64
import hashlib
import hmac
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import xfyun_lfasr
from backend.schemas import TranscriptSegment
from backend.xfyun_lfasr import (
    LFASRConfigurationError,
    LFASRError,
    XfyunLFASRClient,
    _response_segments,
    _signature,
    _slice_id,
)


def _configured_client(monkeypatch: pytest.MonkeyPatch) -> XfyunLFASRClient:
    monkeypatch.setenv("XFYUN_APP_ID", "test-app")
    monkeypatch.setenv("XFYUN_API_SECRET", "test-secret")
    monkeypatch.delenv("XFYUN_LFASR_BASE_URL", raising=False)
    monkeypatch.delenv("XFYUN_SPEAKER_NUMBER", raising=False)
    return XfyunLFASRClient()


def test_signs_app_id_and_timestamp_with_md5_then_hmac_sha1() -> None:
    digest = hashlib.md5(b"app123").hexdigest().encode()
    expected = base64.b64encode(
        hmac.new(b"secret", digest, hashlib.sha1).digest()
    ).decode()

    assert _signature("app", "secret", "123") == expected


def test_generates_ordered_ten_character_slice_ids() -> None:
    assert [_slice_id(index) for index in range(3)] == [
        "aaaaaaaaaa",
        "aaaaaaaaab",
        "aaaaaaaaac",
    ]
    assert _slice_id(26) == "aaaaaaaaba"


def test_requires_credentials_and_valid_speaker_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XFYUN_APP_ID", raising=False)
    monkeypatch.setenv("XFYUN_API_SECRET", "secret")
    with pytest.raises(LFASRConfigurationError, match="XFYUN_APP_ID"):
        XfyunLFASRClient()

    monkeypatch.setenv("XFYUN_APP_ID", "app")
    monkeypatch.setenv("XFYUN_SPEAKER_NUMBER", "11")
    with pytest.raises(LFASRConfigurationError, match="0 to 10"):
        XfyunLFASRClient()


def test_parses_lfasr_segments_in_milliseconds_with_speaker_ids() -> None:
    segments = _response_segments(
        json.dumps(
            [
                {"bg": "1250", "ed": "2500", "onebest": "第一句", "speaker": 1},
                {"bg": "2600", "ed": "3900", "onebest": "第二句", "speaker": 2},
            ]
        )
    )

    assert segments == [
        TranscriptSegment(start=1.25, end=2.5, speaker_id="Speaker 1", text="第一句"),
        TranscriptSegment(start=2.6, end=3.9, speaker_id="Speaker 2", text="第二句"),
    ]


def test_parses_legacy_lattice_json_1best() -> None:
    lattice = [
        {
            "bg": "500",
            "ed": "1600",
            "speaker": 2,
            "json_1best": json.dumps(
                {"st": {"rt": [{"ws": [{"cw": [{"w": "旧格式"}]}, {"cw": [{"w": "结果"}]}]}]}}
            ),
        }
    ]

    assert _response_segments({"lattice": lattice}) == [
        TranscriptSegment(start=0.5, end=1.6, speaker_id="Speaker 2", text="旧格式结果")
    ]


def test_rejects_result_without_required_timestamps() -> None:
    with pytest.raises(LFASRError, match="缺少有效的毫秒时间戳"):
        _response_segments([{"onebest": "有文本但没有时间", "speaker": 1}])


def test_uploads_audio_polls_and_maps_cloud_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _configured_client(monkeypatch)
    audio_path = tmp_path / "interview.wav"
    audio_path.write_bytes(b"x" * 100)
    calls: list[dict[str, object]] = []

    class FakeResponse:
        status_code = 200

        def __init__(self, body: dict[str, object]) -> None:
            self.body = body

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return self.body

    bodies = {
        "prepare": {"ok": 0, "err_no": 0, "data": "task-id"},
        "upload": {"ok": 0, "err_no": 0, "data": None},
        "merge": {"ok": 0, "err_no": 0, "data": None},
        "getProgress": {"ok": 0, "err_no": 0, "data": '{"status":9}'},
        "getResult": {
            "ok": 0,
            "err_no": 0,
            "data": '[{"bg":"0","ed":"1200","onebest":"完成","speaker":1}]',
        },
    }

    def fake_post(url: str, **kwargs: object) -> FakeResponse:
        endpoint = url.rsplit("/", 1)[-1]
        calls.append({"endpoint": endpoint, **kwargs})
        return FakeResponse(bodies[endpoint])

    monkeypatch.setattr(xfyun_lfasr.requests, "post", fake_post)
    monkeypatch.setattr(xfyun_lfasr.time, "sleep", lambda seconds: None)
    progress: list[tuple[int, str]] = []

    segments = client.transcribe(
        audio_path,
        lambda percentage, message: progress.append((percentage, message)),
    )

    assert [call["endpoint"] for call in calls] == [
        "prepare",
        "upload",
        "merge",
        "getProgress",
        "getResult",
    ]
    prepare_data = calls[0]["data"]
    assert prepare_data["has_seperate"] == "true"
    assert prepare_data["speaker_number"] == "2"
    assert prepare_data["role_type"] == "1"
    upload_call = calls[1]
    assert upload_call["data"]["slice_id"] == "aaaaaaaaaa"
    assert upload_call["files"]["content"] == ("content", b"x" * 100, "application/octet-stream")
    assert segments == [
        TranscriptSegment(start=0, end=1.2, speaker_id="Speaker 1", text="完成")
    ]
    assert progress[-1][0] == 95


def test_waits_when_lfasr_reports_processing_error_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _configured_client(monkeypatch)
    responses = iter(
        [
            {"ok": -1, "err_no": 26605, "data": '{"status":3}'},
            {"ok": 0, "err_no": 0, "data": '{"status":9}'},
        ]
    )
    monkeypatch.setattr(client, "_post", lambda *args, **kwargs: next(responses))
    monkeypatch.setattr(xfyun_lfasr.time, "sleep", lambda seconds: None)

    client._wait_until_complete("task-id", None)


def test_surfaces_lfasr_service_errors_without_silent_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _configured_client(monkeypatch)
    response = SimpleNamespace(
        status_code=200,
        raise_for_status=lambda: None,
        json=lambda: {"ok": -1, "err_no": 26601, "failed": "invalid app"},
    )
    monkeypatch.setattr(xfyun_lfasr.requests, "post", lambda *args, **kwargs: response)

    with pytest.raises(LFASRError, match="26601"):
        client._post("prepare", {})
