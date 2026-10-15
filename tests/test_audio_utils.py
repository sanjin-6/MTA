import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import audio_utils


def test_converts_audio_to_16khz_mono_pcm_wav(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    source = tmp_path / "interview.mp3"
    source.write_bytes(b"mp3")
    captured: dict[str, object] = {}

    def fake_run(command: list[str], **kwargs: object) -> SimpleNamespace:
        captured["command"] = command
        captured["kwargs"] = kwargs
        Path(command[-1]).write_bytes(b"RIFF" + b"\x00" * 41)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(audio_utils.shutil, "which", lambda name: "ffmpeg.exe")
    monkeypatch.setattr(audio_utils.subprocess, "run", fake_run)
    output_path = audio_utils.convert_audio_to_pcm_wav(source)

    try:
        command = captured["command"]
        assert isinstance(command, list)
        assert command[0] == "ffmpeg.exe"
        assert command[command.index("-ac") + 1] == "1"
        assert command[command.index("-ar") + 1] == "16000"
        assert command[command.index("-c:a") + 1] == "pcm_s16le"
        assert output_path.suffix == ".wav"
        assert output_path.read_bytes().startswith(b"RIFF")
    finally:
        output_path.unlink(missing_ok=True)


def test_rejects_invalid_audio_and_removes_temporary_wav(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    temporary_paths: list[Path] = []
    original_named_temporary_file = audio_utils.tempfile.NamedTemporaryFile

    def record_temporary_file(*args: object, **kwargs: object):
        file = original_named_temporary_file(*args, **kwargs)
        temporary_paths.append(Path(file.name))
        return file

    monkeypatch.setattr(audio_utils.shutil, "which", lambda name: "ffmpeg.exe")
    monkeypatch.setattr(audio_utils.tempfile, "NamedTemporaryFile", record_temporary_file)
    monkeypatch.setattr(
        audio_utils.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1),
    )

    with pytest.raises(ValueError, match="could not decode"):
        audio_utils.convert_audio_to_pcm_wav(tmp_path / "invalid.mp3")

    assert len(temporary_paths) == 1
    assert not temporary_paths[0].exists()


def test_reports_missing_ffmpeg(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(audio_utils.shutil, "which", lambda name: None)

    with pytest.raises(RuntimeError, match="FFmpeg was not found"):
        audio_utils.convert_audio_to_pcm_wav(tmp_path / "interview.mp3")


def test_extracts_wav_clip_to_temporary_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    captured: dict[str, object] = {}

    def fake_run(command: list[str], **kwargs: object) -> SimpleNamespace:
        captured["command"] = command
        Path(command[-1]).write_bytes(b"RIFF" + b"\x00" * 41)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(audio_utils.shutil, "which", lambda name: "ffmpeg.exe")
    monkeypatch.setattr(audio_utils.subprocess, "run", fake_run)
    output_path = audio_utils.extract_audio_segment_to_file(
        tmp_path / "interview.wav", 1.25, 2.5
    )

    try:
        command = captured["command"]
        assert isinstance(command, list)
        assert command[command.index("-ss") + 1] == "1.250"
        assert command[command.index("-t") + 1] == "1.250"
        assert output_path.is_file()
    finally:
        output_path.unlink(missing_ok=True)
