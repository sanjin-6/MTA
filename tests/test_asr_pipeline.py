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

    assert actual.segments == expected
    assert actual.speaker_matches == []
    assert captured["path"] == normalized
    assert captured["callback"] is not None
    assert callback_events[0][0] == 10
    assert callback_events[-1] == (90, "讯飞转写中")
    assert not normalized.exists()


def test_matches_each_lfasr_speaker_against_registered_voiceprints(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    normalized = tmp_path / "normalized.wav"
    normalized.write_bytes(b"wav")
    segments = [
        TranscriptSegment(start=0.5, end=4, speaker_id="Speaker 1", text="发言一"),
        TranscriptSegment(start=5, end=8, speaker_id="Speaker 1", text="发言二"),
        TranscriptSegment(start=9, end=12, speaker_id="Speaker 2", text="发言三"),
    ]
    clips: list[tuple[Path, float, float]] = []

    class FakeVoiceprintClient:
        def search(self, group_id: str, audio_path: Path) -> list[dict[str, object]]:
            assert group_id == "group-id"
            assert audio_path.is_file()
            return [
                {
                    "feature_id": "feature-id",
                    "display_name": "已登记人员",
                    "score": 0.87,
                }
            ]

    def extract_clip(path: Path, start: float, end: float) -> Path:
        clip = tmp_path / f"clip-{len(clips)}.wav"
        clip.write_bytes(b"clip")
        clips.append((path, start, end))
        return clip

    monkeypatch.setattr(asr_pipeline, "convert_audio_to_pcm_wav", lambda path: normalized)
    monkeypatch.setattr(asr_pipeline, "transcribe_lfasr", lambda *args: segments)
    monkeypatch.setattr(asr_pipeline.voiceprint_store, "profiles", lambda: [{"feature_id": "id"}])
    monkeypatch.setattr(asr_pipeline.voiceprint_store, "group_id", lambda: "group-id")
    monkeypatch.setattr(asr_pipeline, "XfyunVoiceprintClient", FakeVoiceprintClient)
    monkeypatch.setattr(asr_pipeline, "extract_audio_segment_to_file", extract_clip)

    result = asr_pipeline.transcribe_audio(tmp_path / "input.wav")

    assert [clip[1:] for clip in clips] == [(0.5, 4), (9, 12)]
    assert [(match.speaker_id, match.candidate_name, match.score) for match in result.speaker_matches] == [
        ("Speaker 1", "已登记人员", 0.87),
        ("Speaker 2", "已登记人员", 0.87),
    ]
    assert all(not (tmp_path / f"clip-{index}.wav").exists() for index in range(2))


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
