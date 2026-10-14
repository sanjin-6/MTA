import sys
from types import SimpleNamespace

import pytest

from backend import asr_pipeline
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


def test_transcribes_preprocessed_wav_and_removes_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    wav_path = tmp_path / "preprocessed.wav"
    wav_path.write_bytes(b"wav")

    class FakeModel:
        def generate(self, *, input: str, return_spk_res: bool) -> list[dict[str, object]]:
            assert input == str(wav_path)
            assert return_spk_res is True
            return [
                {
                    "sentence_info": [
                        {"start": 0, "end": 1000, "spk": 0, "text": "已预处理"}
                    ]
                }
            ]

    monkeypatch.setattr(asr_pipeline, "convert_audio_to_pcm_wav", lambda path: wav_path)
    monkeypatch.setattr(asr_pipeline, "_load_model", lambda: FakeModel())

    progress: list[tuple[int, str]] = []
    segments = asr_pipeline.transcribe_audio(
        tmp_path / "interview.mp3",
        lambda percentage, message: progress.append((percentage, message)),
    )

    assert segments[0].text == "已预处理"
    assert not wav_path.exists()
    assert [percentage for percentage, _ in progress] == [10, 35, 55, 90]
