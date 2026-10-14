import shutil
import subprocess
import tempfile
from pathlib import Path


def extract_audio_segment(audio_path: str | Path, start: float, end: float) -> bytes:
    ffmpeg_path = shutil.which("ffmpeg")
    if ffmpeg_path is None:
        raise RuntimeError("FFmpeg was not found on PATH. Restart the API after installing FFmpeg.")

    output_file = tempfile.NamedTemporaryFile(prefix="audit-audio-clip-", suffix=".wav", delete=False)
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
        audio_segment = output_path.read_bytes()
        if not audio_segment:
            raise ValueError("FFmpeg produced an empty audio segment.")
        return audio_segment
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("FFmpeg timed out while extracting the audio segment.") from exc
    finally:
        output_path.unlink(missing_ok=True)
