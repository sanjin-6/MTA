from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from backend import voiceprint_store
from backend.audio_utils import convert_audio_to_pcm_wav, extract_audio_segment_to_file
from backend.schemas import SpeakerMatch, TranscriptSegment
from backend.xfyun_lfasr import transcribe_lfasr
from backend.xfyun_voiceprint import XfyunVoiceprintClient

ProgressCallback = Callable[[int, str], None]


@dataclass
class TranscriptionResult:
    segments: list[TranscriptSegment]
    speaker_matches: list[SpeakerMatch]


def _speaker_matches(
    audio_path: Path,
    segments: list[TranscriptSegment],
    progress_callback: ProgressCallback | None,
) -> list[SpeakerMatch]:
    if not voiceprint_store.profiles():
        return []
    client = XfyunVoiceprintClient()
    group_id = voiceprint_store.group_id()
    speakers = sorted({segment.speaker_id for segment in segments})
    matches: list[SpeakerMatch] = []
    for index, speaker_id in enumerate(speakers, start=1):
        utterances = [segment for segment in segments if segment.speaker_id == speaker_id]
        sample = max(utterances, key=lambda segment: segment.end - segment.start)
        if sample.end <= sample.start:
            continue
        sample_end = min(sample.end, sample.start + 12)
        clip_path = extract_audio_segment_to_file(audio_path, sample.start, sample_end)
        try:
            candidates = client.search(group_id, clip_path)
        finally:
            clip_path.unlink(missing_ok=True)
        if candidates:
            candidate = candidates[0]
            matches.append(
                SpeakerMatch(
                    speaker_id=speaker_id,
                    candidate_name=candidate["display_name"],
                    score=candidate["score"],
                )
            )
        if progress_callback:
            progress_callback(
                95 + int(4 * index / len(speakers)),
                f"已查询 {index}/{len(speakers)} 位说话人的登记声纹，请在校对时确认候选",
            )
    return matches


def transcribe_audio(
    audio_path: str | Path,
    progress_callback: ProgressCallback | None = None,
) -> TranscriptionResult:
    if progress_callback:
        progress_callback(10, "正在使用 FFmpeg 将音频标准化为讯飞支持的格式")
    normalized_path = convert_audio_to_pcm_wav(audio_path)
    try:
        segments = transcribe_lfasr(normalized_path, progress_callback)
        matches = _speaker_matches(normalized_path, segments, progress_callback)
        return TranscriptionResult(segments=segments, speaker_matches=matches)
    finally:
        normalized_path.unlink(missing_ok=True)
