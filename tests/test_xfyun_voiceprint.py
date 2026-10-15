import base64
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from backend import xfyun_voiceprint
from backend.xfyun_voiceprint import (
    VoiceprintConfigurationError,
    VoiceprintError,
    XfyunVoiceprintClient,
    _decode_result,
)


def _client(monkeypatch: pytest.MonkeyPatch) -> XfyunVoiceprintClient:
    monkeypatch.setenv("XFYUN_APP_ID", "app-id")
    monkeypatch.setenv("XFYUN_VOICEPRINT_API_KEY", "voice-key")
    monkeypatch.setenv("XFYUN_VOICEPRINT_API_SECRET", "voice-secret")
    return XfyunVoiceprintClient()


def _encoded_response(result: object) -> dict[str, object]:
    encoded = base64.b64encode(json.dumps(result).encode()).decode()
    return {
        "header": {"code": 0},
        "payload": {"searchFeaRes": {"text": encoded}},
    }


def test_requires_voiceprint_api_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XFYUN_APP_ID", "app-id")
    monkeypatch.delenv("XFYUN_VOICEPRINT_API_KEY", raising=False)
    monkeypatch.delenv("XFYUN_VOICEPRINT_API_SECRET", raising=False)

    with pytest.raises(VoiceprintConfigurationError, match="XFYUN_VOICEPRINT_API_KEY"):
        XfyunVoiceprintClient()


def test_builds_authenticated_voiceprint_request_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _client(monkeypatch)
    query = parse_qs(urlparse(client._auth_url()).query)
    authorization = base64.b64decode(query["authorization"][0]).decode()

    assert query["host"] == ["api.xf-yun.com"]
    assert 'api_key="voice-key"' in authorization
    assert 'algorithm="hmac-sha256"' in authorization
    assert 'headers="host date request-line"' in authorization


def test_decodes_base64_json_voiceprint_business_result() -> None:
    payload = {
        "header": {"code": 0},
        "payload": {
            "createFeatureRes": {
                "text": base64.b64encode(b'{"featureId":"person_1"}').decode()
            }
        },
    }

    assert _decode_result(payload, "createFeatureRes") == {"featureId": "person_1"}


def test_reports_voiceprint_service_errors() -> None:
    with pytest.raises(VoiceprintError, match="23005"):
        _decode_result({"header": {"code": 23005, "message": "group missing"}}, "searchFeaRes")


def test_search_returns_registered_name_and_score(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _client(monkeypatch)
    sample = tmp_path / "speaker.wav"
    sample.write_bytes(b"wav")
    monkeypatch.setattr(xfyun_voiceprint, "_audio_as_mp3", lambda path: b"mp3-audio")
    monkeypatch.setattr(
        client,
        "_request",
        lambda params, result_key, audio: [
            {"featureId": "feature-1", "score": 0.82}
        ],
    )
    monkeypatch.setattr(
        xfyun_voiceprint.voiceprint_store,
        "profile_name",
        lambda feature_id: "王经理" if feature_id == "feature-1" else None,
    )

    result = client.search("group-1", sample)

    assert result == [
        {"feature_id": "feature-1", "display_name": "王经理", "score": 0.82}
    ]


def test_search_rejects_malformed_score_list(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    client = _client(monkeypatch)
    sample = tmp_path / "speaker.wav"
    sample.write_bytes(b"wav")
    monkeypatch.setattr(xfyun_voiceprint, "_audio_as_mp3", lambda path: b"mp3-audio")
    monkeypatch.setattr(client, "_request", lambda *args: {"unexpected": []})

    with pytest.raises(VoiceprintError, match="scoreList"):
        client.search("group-1", sample)


def test_posts_documented_voiceprint_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client = _client(monkeypatch)
    captured: dict[str, object] = {}

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, object]:
            return {
                "header": {"code": 0},
                "payload": {
                    "createFeatureRes": {
                        "text": base64.b64encode(
                            b'{"featureId":"feature-1"}'
                        ).decode()
                    }
                },
            }

    monkeypatch.setattr(client, "_auth_url", lambda: "https://voiceprint.example")
    monkeypatch.setattr(
        xfyun_voiceprint.requests,
        "post",
        lambda url, **kwargs: captured.update(url=url, **kwargs) or FakeResponse(),
    )

    result = client._request(
        {
            "func": "createFeature",
            "groupId": "group-1",
            "featureId": "feature-1",
            "featureInfo": "王经理",
        },
        "createFeatureRes",
        b"sample-mp3",
    )
    body = json.loads(captured["data"])

    assert result == {"featureId": "feature-1"}
    assert body["header"] == {"app_id": "app-id", "status": 3}
    assert body["parameter"]["s1aa729d0"]["func"] == "createFeature"
    assert body["payload"]["resource"]["encoding"] == "lame"
    assert body["payload"]["resource"]["audio"] == base64.b64encode(b"sample-mp3").decode()
