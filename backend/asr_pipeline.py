from functools import lru_cache
import os
from pathlib import Path
import re
from typing import Any, Callable

from backend.audio_utils import convert_audio_to_pcm_wav
from backend.schemas import TranscriptSegment

ProgressCallback = Callable[[int, str], None]


@lru_cache(maxsize=1)
def _load_model() -> Any:
    try:
        from funasr import AutoModel
    except ImportError as exc:
        raise RuntimeError(
            "FunASR is not installed. Install the optional dependencies with "
            "'pip install -r requirements-asr.txt' to enable audio transcription."
        ) from exc

    return AutoModel(
        model=os.getenv("AUDIT_ASR_MODEL", r"D:\models\SenseVoice"),
        vad_model=os.getenv("AUDIT_VAD_MODEL", r"D:\models\fsmn-vad"),
        spk_model=os.getenv("AUDIT_SPEAKER_MODEL", r"D:\models\campplus"),
        device="cpu",
        disable_update=True,
    )


def _seconds(value: Any) -> float:
    return float(value) / 1000


def _clean_transcript_text(value: Any) -> str:
    text = re.sub(r"<\|[^|]*\|>", "", str(value or ""))
    return re.sub(r"\s+", " ", text).strip()


def _segments_from_result(result: Any) -> list[TranscriptSegment]:
    entries = result if isinstance(result, list) else [result]
    segments: list[TranscriptSegment] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        sentence_info = entry.get("sentence_info")
        if not isinstance(sentence_info, list):
            continue
        for sentence in sentence_info:
            if not isinstance(sentence, dict):
                continue
            text = _clean_transcript_text(sentence.get("text"))
            start = sentence.get("start")
            end = sentence.get("end")
            speaker = sentence.get("spk", sentence.get("speaker"))
            if not text or start is None or end is None or speaker is None:
                continue
            segments.append(
                TranscriptSegment(
                    start=_seconds(start),
                    end=_seconds(end),
                    speaker_id=f"Speaker {speaker}",
                    text=text,
                )
            )
    if not segments:
        raise RuntimeError(
            "The ASR model returned no timestamped speaker segments. "
            "Check the audio and the installed FunASR model versions."
        )
    return segments


def transcribe_audio(
    audio_path: str | Path,
    progress_callback: ProgressCallback | None = None,
) -> list[TranscriptSegment]:
    if progress_callback:
        progress_callback(10, "正在使用 FFmpeg 预处理音频")
    preprocessed_path = convert_audio_to_pcm_wav(audio_path)
    try:
        if progress_callback:
            progress_callback(35, "音频已转换为 16 kHz 单声道 PCM，正在准备本地 CPU 模型")
        model = _load_model()
        if progress_callback:
            progress_callback(55, "正在进行语音识别与说话人分离")
        result = model.generate(input=str(preprocessed_path), return_spk_res=True)
        if progress_callback:
            progress_callback(90, "正在整理带时间戳的转录结果")
        return _segments_from_result(result)
    finally:
        preprocessed_path.unlink(missing_ok=True)
