import sys
from types import SimpleNamespace

import pytest

from backend.asr_pipeline import _load_model, _segments_from_result
from backend.schemas import TranscriptSegment


def test_loads_local_models_on_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_auto_model(**kwargs: object) -> object:
        captured.update(kwargs)
        return object()

    monkeypatch.setitem(sys.modules, "funasr", SimpleNamespace(AutoModel=fake_auto_model))
    monkeypatch.delenv("AUDIT_ASR_MODEL", raising=False)
    monkeypatch.delenv("AUDIT_VAD_MODEL", raising=False)
    monkeypatch.delenv("AUDIT_SPEAKER_MODEL", raising=False)
    _load_model.cache_clear()
    try:
        _load_model()
    finally:
        _load_model.cache_clear()

    assert captured == {
        "model": r"D:\models\SenseVoice",
        "vad_model": r"D:\models\fsmn-vad",
        "spk_model": r"D:\models\campplus",
        "device": "cpu",
        "disable_update": True,
    }


def test_converts_funasr_timestamps_to_seconds_and_preserves_speaker() -> None:
    segments = _segments_from_result(
        [
            {
                "sentence_info": [
                    {"start": 1500, "end": 4200, "spk": 1, "text": "每月进行复核。"}
                ]
            }
        ]
    )

    assert segments[0].start == 1.5
    assert segments[0].end == 4.2
    assert segments[0].speaker_id == "Speaker 1"


def test_removes_sensevoice_tags_from_recognized_text() -> None:
    segments = _segments_from_result(
        {
            "sentence_info": [
                {
                    "start": 420,
                    "end": 5600,
                    "spk": 0,
                    "text": "<|zh|><|NEUTRAL|><|Speech|><|woitn|>开饭时间早上九点至下午五点",
                }
            ]
        }
    )

    assert segments[0].text == "开饭时间早上九点至下午五点"


def test_rejects_transcript_segments_with_reversed_timestamps() -> None:
    with pytest.raises(ValueError, match="must not precede"):
        TranscriptSegment(start=5, end=4, speaker_id="Speaker 0", text="发言")
