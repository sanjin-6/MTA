import base64
from types import SimpleNamespace

import pytest

from backend import qwen_asr


def test_sends_wav_clip_to_configured_qwen_asr_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            captured["client"] = kwargs
            self.chat = SimpleNamespace(completions=self)

        def create(self, **kwargs: object) -> object:
            captured["request"] = kwargs
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="识别文本"))]
            )

    monkeypatch.setattr(qwen_asr, "OpenAI", FakeClient)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("QWEN_ASR_MODEL", "qwen3-asr-flash")
    monkeypatch.delenv("DASHSCOPE_BASE_URL", raising=False)

    result = qwen_asr.transcribe_qwen_audio(b"wav-clip")

    assert result == "识别文本"
    assert captured["client"] == {
        "api_key": "test-key",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    }
    request = captured["request"]
    assert isinstance(request, dict)
    assert request["model"] == "qwen3-asr-flash"
    audio_input = request["messages"][0]["content"][0]
    assert audio_input["type"] == "input_audio"
    assert audio_input["input_audio"]["data"] == (
        "data:audio/wav;base64," + base64.b64encode(b"wav-clip").decode()
    )


def test_includes_dashscope_error_details(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeAPIError(qwen_asr.OpenAIError):
        status_code = 400
        body = {"error": {"code": "invalid_parameter", "message": "input audio format unsupported"}}

    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            self.chat = SimpleNamespace(completions=self)

        def create(self, **kwargs: object) -> object:
            raise FakeAPIError("bad request")

    monkeypatch.setattr(qwen_asr, "OpenAI", FakeClient)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")

    with pytest.raises(
        qwen_asr.QwenASRError,
        match="HTTP 400: input audio format unsupported",
    ):
        qwen_asr.transcribe_qwen_audio(b"wav")


def test_requires_dashscope_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)

    with pytest.raises(qwen_asr.QwenASRConfigurationError, match="DASHSCOPE_API_KEY"):
        qwen_asr.transcribe_qwen_audio(b"wav")


def test_rejects_empty_asr_clip(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")

    with pytest.raises(qwen_asr.QwenASRError, match="empty"):
        qwen_asr.transcribe_qwen_audio(b"")


def test_rejects_empty_qwen_transcription(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeClient:
        def __init__(self, **kwargs: object) -> None:
            self.chat = SimpleNamespace(completions=self)

        def create(self, **kwargs: object) -> object:
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content="  "))]
            )

    monkeypatch.setattr(qwen_asr, "OpenAI", FakeClient)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")

    with pytest.raises(qwen_asr.QwenASRError, match="empty transcription"):
        qwen_asr.transcribe_qwen_audio(b"wav")
