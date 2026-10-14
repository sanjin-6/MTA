import pytest

from backend.asr_pipeline import _segments_from_result
from backend.schemas import TranscriptSegment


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


def test_rejects_transcript_segments_with_reversed_timestamps() -> None:
    with pytest.raises(ValueError, match="must not precede"):
        TranscriptSegment(start=5, end=4, speaker_id="Speaker 0", text="发言")
