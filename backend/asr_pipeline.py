from dataclasses import dataclass
from functools import lru_cache
import math
import os
from pathlib import Path
from typing import Any, Callable

from backend.audio_utils import convert_audio_to_pcm_wav, extract_audio_segment_to_file
from backend.qwen_asr import transcribe_qwen_audio
from backend.schemas import TranscriptSegment

ProgressCallback = Callable[[int, str], None]
DEFAULT_SPEAKER_SIMILARITY_THRESHOLD = 0.7


@dataclass(frozen=True)
class _SpeechRegion:
    start: float
    end: float


@lru_cache(maxsize=1)
def _load_vad_model() -> Any:
    try:
        from funasr import AutoModel
    except ImportError as exc:
        raise RuntimeError(
            "FunASR is not installed. Install the optional dependencies with "
            "'pip install -r requirements-asr.txt' to enable audio transcription."
        ) from exc

    return AutoModel(
        model=os.getenv("AUDIT_VAD_MODEL", r"D:\models\fsmn-vad"),
        device="cpu",
        disable_update=True,
    )


@lru_cache(maxsize=1)
def _load_speaker_model() -> Any:
    try:
        from funasr import AutoModel
    except ImportError as exc:
        raise RuntimeError(
            "FunASR is not installed. Install the optional dependencies with "
            "'pip install -r requirements-asr.txt' to enable speaker recognition."
        ) from exc

    return AutoModel(
        model=os.getenv("AUDIT_SPEAKER_MODEL", r"D:\models\campplus"),
        device="cpu",
        disable_update=True,
        vad_model=None,
        punc_model=None,
        spk_model=None,
    )


def _speech_regions_from_vad_result(result: Any) -> list[_SpeechRegion]:
    entries = result if isinstance(result, list) else [result]
    regions: list[_SpeechRegion] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        values = entry.get("value")
        if values is None:
            continue
        if not isinstance(values, list):
            raise RuntimeError("FSMN-VAD returned an invalid speech-region list.")
        for value in values:
            if not isinstance(value, (list, tuple)) or len(value) < 2:
                raise RuntimeError("FSMN-VAD returned an invalid speech interval.")
            try:
                start, end = float(value[0]) / 1000, float(value[1]) / 1000
            except (TypeError, ValueError, OverflowError) as exc:
                raise RuntimeError("FSMN-VAD returned an invalid speech interval.") from exc
            if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
                raise RuntimeError("FSMN-VAD returned an invalid speech interval.")
            regions.append(_SpeechRegion(start=start, end=end))
    if not regions:
        raise RuntimeError(
            "FSMN-VAD returned no timestamped speech regions. Check the audio and VAD model."
        )
    return regions


def _embedding_from_result(result: Any) -> list[float]:
    entries = result if isinstance(result, list) else [result]
    vectors: list[list[float]] = []
    for entry in entries:
        if not isinstance(entry, dict) or "spk_embedding" not in entry:
            continue
        vector = entry["spk_embedding"]
        if hasattr(vector, "detach"):
            vector = vector.detach().cpu()
        if hasattr(vector, "reshape"):
            vector = vector.reshape(-1)
        if hasattr(vector, "tolist"):
            vector = vector.tolist()
        while isinstance(vector, list) and vector and isinstance(vector[0], list):
            vector = [component for row in vector for component in row]
        if not isinstance(vector, list):
            continue
        try:
            parsed = [float(component) for component in vector]
        except (TypeError, ValueError):
            continue
        if parsed and all(math.isfinite(component) for component in parsed):
            vectors.append(parsed)
    if len(vectors) != 1:
        raise RuntimeError(
            "CAM++ did not return exactly one speaker embedding for a VAD speech region."
        )
    vector = vectors[0]
    if math.sqrt(sum(component * component for component in vector)) == 0:
        raise RuntimeError("CAM++ returned an empty speaker embedding.")
    return vector


def _speaker_labels(
    embeddings: list[list[float]],
    similarity_threshold: float,
    speaker_count: int | None = None,
) -> list[int]:
    if not embeddings:
        return []
    dimensions = {len(embedding) for embedding in embeddings}
    if len(dimensions) != 1:
        raise RuntimeError("CAM++ returned speaker embeddings with inconsistent dimensions.")
    try:
        from scipy.cluster.hierarchy import fcluster, linkage
        from scipy.spatial.distance import pdist
    except ImportError as exc:
        raise RuntimeError(
            "SciPy is required for CAM++ speaker clustering. Reinstall requirements-asr.txt."
        ) from exc

    if len(embeddings) == 1:
        return [0]
    distances = pdist(embeddings, metric="cosine")
    if not all(math.isfinite(float(distance)) for distance in distances):
        raise RuntimeError("CAM++ produced invalid distances between speaker embeddings.")
    tree = linkage(distances, method="average")
    if speaker_count is None:
        clusters = fcluster(
            tree,
            t=1 - similarity_threshold,
            criterion="distance",
        )
    else:
        clusters = fcluster(
            tree,
            t=min(speaker_count, len(embeddings)),
            criterion="maxclust",
        )
    labels: dict[int, int] = {}
    return [labels.setdefault(int(cluster), len(labels)) for cluster in clusters]


def _speaker_similarity_threshold() -> float:
    raw_value = os.getenv(
        "AUDIT_SPEAKER_SIMILARITY_THRESHOLD",
        str(DEFAULT_SPEAKER_SIMILARITY_THRESHOLD),
    )
    try:
        threshold = float(raw_value)
    except ValueError as exc:
        raise RuntimeError(
            "AUDIT_SPEAKER_SIMILARITY_THRESHOLD must be a number between 0 and 1."
        ) from exc
    if not math.isfinite(threshold) or not 0 < threshold < 1:
        raise RuntimeError(
            "AUDIT_SPEAKER_SIMILARITY_THRESHOLD must be a number between 0 and 1."
        )
    return threshold


def _configured_speaker_count() -> int | None:
    raw_value = os.getenv("AUDIT_SPEAKER_COUNT", "").strip()
    if not raw_value:
        return None
    try:
        speaker_count = int(raw_value)
    except ValueError as exc:
        raise RuntimeError("AUDIT_SPEAKER_COUNT must be a positive integer.") from exc
    if speaker_count < 1:
        raise RuntimeError("AUDIT_SPEAKER_COUNT must be a positive integer.")
    return speaker_count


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
        vad_model = _load_vad_model()
        speaker_model = _load_speaker_model()
        if progress_callback:
            progress_callback(45, "正在使用 FSMN-VAD 提取语音时间片")
        regions = _speech_regions_from_vad_result(
            vad_model.generate(input=str(preprocessed_path))
        )

        embeddings: list[list[float]] = []
        clip_paths: list[Path] = []
        try:
            for region in regions:
                clip_path = extract_audio_segment_to_file(
                    preprocessed_path, region.start, region.end
                )
                clip_paths.append(clip_path)
                embedding_result = speaker_model.generate(
                    input=str(clip_path),
                    fs=16000,
                    batch_size=1,
                )
                embeddings.append(_embedding_from_result(embedding_result))
            labels = _speaker_labels(
                embeddings,
                _speaker_similarity_threshold(),
                _configured_speaker_count(),
            )
            if progress_callback:
                progress_callback(
                    60,
                    f"本地已提取 {len(regions)} 个语音片段及说话人，开始逐段云端识别",
                )

            segments: list[TranscriptSegment] = []
            for index, (region, clip_path, label) in enumerate(
                zip(regions, clip_paths, labels, strict=True)
            ):
                text = transcribe_qwen_audio(clip_path.read_bytes())
                segments.append(
                    TranscriptSegment(
                        start=region.start,
                        end=region.end,
                        speaker_id=f"Speaker {label}",
                        text=text,
                    )
                )
                if progress_callback:
                    progress_callback(
                        60 + int(35 * (index + 1) / len(regions)),
                        f"云端识别完成 {index + 1}/{len(regions)} 个片段",
                    )
            return segments
        finally:
            for clip_path in clip_paths:
                clip_path.unlink(missing_ok=True)
    finally:
        preprocessed_path.unlink(missing_ok=True)
