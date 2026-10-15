from pathlib import Path
from typing import Callable

from backend.audio_utils import convert_audio_to_pcm_wav
from backend.schemas import TranscriptSegment
from backend.xfyun_lfasr import transcribe_lfasr

ProgressCallback = Callable[[int, str], None]


def transcribe_audio(
    audio_path: str | Path,
    progress_callback: ProgressCallback | None = None,
) -> list[TranscriptSegment]:
    if progress_callback:
        progress_callback(10, "正在使用 FFmpeg 将音频标准化为讯飞支持的格式")
    normalized_path = convert_audio_to_pcm_wav(audio_path)
    try:
        return transcribe_lfasr(normalized_path, progress_callback)
    finally:
        normalized_path.unlink(missing_ok=True)
