import shutil
import subprocess
import tempfile
from pathlib import Path


def convert_audio_to_pcm_wav(audio_path: str | Path) -> Path:
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path is None:
        raise RuntimeError("FFmpeg was not found on PATH. Restart the API after installing FFmpeg.")

    output_file = tempfile.NamedTemporaryFile(prefix="audit-audio-asr-", suffix=".wav", delete=False)
    output_path = Path(output_file.name)
    output_file.close()
    try:
        result = subprocess.run(
            [
                ffmpeg_path,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                str(audio_path),
                "-map",
                "0:a:0",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-c:a",
                "pcm_s16le",
                "-f",
                "wav",
                str(output_path),
            ],
            capture_output=True,
            text=True,
            timeout=600,
            check=False,
        )
        if result.returncode != 0:
            raise ValueError("FFmpeg could not decode the uploaded audio file.")
        if not output_path.is_file() or output_path.stat().st_size <= 44:
            raise ValueError("FFmpeg produced an empty or invalid WAV file.")
        return output_path
    except subprocess.TimeoutExpired as exc:
        output_path.unlink(missing_ok=True)
        raise RuntimeError("FFmpeg timed out while preprocessing the uploaded audio.") from exc
    except Exception:
        output_path.unlink(missing_ok=True)
        raise


def extract_audio_segment_to_file(audio_path: str | Path, start: float, end: float) -> Path:
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path is None:
        raise RuntimeError("FFmpeg was not found on PATH. Restart the API after installing FFmpeg.")

    output_file = tempfile.NamedTemporaryFile(
        prefix="audit-audio-clip-", suffix=".wav", delete=False
    )
    output_path = Path(output_file.name)
    output_file.close()
    try:
        result = subprocess.run(
            [
                ffmpeg_path,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                f"{start:.3f}",
                "-i",
                str(audio_path),
                "-t",
                f"{end - start:.3f}",
                "-vn",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-f",
                "wav",
                str(output_path),
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if result.returncode != 0:
            raise ValueError("FFmpeg could not decode the uploaded audio file.")
        if not output_path.is_file() or output_path.stat().st_size <= 44:
            raise ValueError("FFmpeg produced an empty audio segment.")
        return output_path
    except subprocess.TimeoutExpired as exc:
        output_path.unlink(missing_ok=True)
        raise RuntimeError("FFmpeg timed out while extracting the audio segment.") from exc
    except Exception:
        output_path.unlink(missing_ok=True)
        raise


def extract_audio_segment(audio_path: str | Path, start: float, end: float) -> bytes:
    output_path = extract_audio_segment_to_file(audio_path, start, end)
    try:
        return output_path.read_bytes()
    finally:
        output_path.unlink(missing_ok=True)
