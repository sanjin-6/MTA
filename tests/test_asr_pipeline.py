from pathlib import Path

import pytest

from backend import asr_pipeline
from backend.schemas import TranscriptSegment


def test_normalizes_audio_then_delegates_to_lfasr_and_cleans_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "interview.mp3"
    source.write_bytes(b"audio")
    normalized = tmp_path / "normalized.wav"
    normalized.write_bytes(b"wav data")
    callback_events: list[tuple[int, str]] = []
    captured: dict[str, object] = {}
    expected = [
        TranscriptSegment(
            start=1.25,
            end=2.5,
            speaker_id="Speaker 1",
            text="采访文本",
        )
    ]

    def fake_transcribe(path: Path, progress_callback) -> list[TranscriptSegment]:
        captured["path"] = path
        captured["callback"] = progress_callback
        progress_callback(90, "讯飞转写中")
        return expected

    monkeypatch.setattr(asr_pipeline, "convert_audio_to_pcm_wav", lambda path: normalized)
    monkeypatch.setattr(asr_pipeline, "transcribe_lfasr", fake_transcribe)

    actual = asr_pipeline.transcribe_audio(
        source,
        lambda percentage, message: callback_events.append((percentage, message)),
    )

    assert actual == expected
    assert captured["path"] == normalized
    assert captured["callback"] is not None
    assert callback_events[0][0] == 10
    assert callback_events[-1] == (90, "讯飞转写中")
    assert not normalized.exists()


def test_normalized_audio_is_cleaned_up_if_lfasr_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    normalized = tmp_path / "normalized.wav"
    normalized.write_bytes(b"wav data")

    def fail_transcribe(*args: object, **kwargs: object) -> None:
        raise RuntimeError("LFASR 不可用")

    monkeypatch.setattr(asr_pipeline, "convert_audio_to_pcm_wav", lambda path: normalized)
    monkeypatch.setattr(asr_pipeline, "transcribe_lfasr", fail_transcribe)

    with pytest.raises(RuntimeError, match="LFASR 不可用"):
        asr_pipeline.transcribe_audio(tmp_path / "interview.mp3")
    assert not normalized.exists()
