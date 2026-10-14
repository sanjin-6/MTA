import asyncio
from io import BytesIO

import httpx
import pytest
from openpyxl import Workbook

from backend import main
from backend.main import app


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
