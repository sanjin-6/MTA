import sys
from types import SimpleNamespace

import pytest

from backend import asr_pipeline
from backend.asr_pipeline import (
    _embedding_from_result,
    _load_speaker_model,
    _load_vad_model,
    _speaker_labels,
    _configured_speaker_count,
    _speech_regions_from_vad_result,
)
from backend.schemas import TranscriptSegment


def test_loads_vad_and_campplus_as_separate_cpu_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: list[dict[str, object]] = []

    def fake_auto_model(**kwargs: object) -> object:
        captured.append(kwargs)
        return object()

    monkeypatch.setitem(sys.modules, "funasr", SimpleNamespace(AutoModel=fake_auto_model))
    monkeypatch.delenv("AUDIT_VAD_MODEL", raising=False)
    monkeypatch.delenv("AUDIT_SPEAKER_MODEL", raising=False)
    _load_vad_model.cache_clear()
    _load_speaker_model.cache_clear()
    try:
        _load_vad_model()
        _load_speaker_model()
    finally:
        _load_vad_model.cache_clear()
        _load_speaker_model.cache_clear()

    assert captured == [
        {
            "model": r"D:\models\fsmn-vad",
            "device": "cpu",
            "disable_update": True,
        },
        {
            "model": r"D:\models\campplus",
            "device": "cpu",
            "disable_update": True,
            "vad_model": None,
            "punc_model": None,
            "spk_model": None,
        },
    ]


def test_parses_fun_asr_vad_millisecond_intervals() -> None:
    regions = _speech_regions_from_vad_result(
        [{"key": "interview", "value": [[1500, 4200], [4300, 5100]]}]
    )

    assert [(region.start, region.end) for region in regions] == [
        (1.5, 4.2),
        (4.3, 5.1),
    ]


def test_rejects_invalid_or_empty_vad_output() -> None:
    with pytest.raises(RuntimeError, match="invalid speech interval"):
        _speech_regions_from_vad_result({"value": [[1000]]})
    with pytest.raises(RuntimeError, match="no timestamped speech regions"):
        _speech_regions_from_vad_result({"value": []})


def test_extracts_one_camplus_embedding() -> None:
    class FakeTensor:
        def detach(self):
            return self

        def cpu(self):
            return self

        def reshape(self, *shape: int):
            assert shape == (-1,)
            return self

        def tolist(self):
            return [[0.25, 0.75]]

    assert _embedding_from_result([{"spk_embedding": FakeTensor()}]) == [0.25, 0.75]


def test_clusters_similar_embeddings_into_anonymous_speaker_ids() -> None:
    labels = _speaker_labels(
        [[1.0, 0.0], [0.99, 0.01], [0.0, 1.0], [0.01, 0.99]],
        similarity_threshold=0.7,
    )

    assert labels[0] == labels[1]
    assert labels[2] == labels[3]
    assert labels[0] != labels[2]


def test_clusters_to_configured_number_of_speakers() -> None:
    embeddings = [
        [1.0, 0.0],
        [0.99, 0.01],
        [0.0, 1.0],
        [0.01, 0.99],
        [0.7, 0.7],
        [0.69, 0.71],
    ]

    labels = _speaker_labels(
        embeddings,
        similarity_threshold=0.99,
        speaker_count=2,
    )

    assert len(set(labels)) == 2
    assert labels[0] == labels[1]
    assert labels[2] == labels[3]


def test_reads_optional_known_speaker_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUDIT_SPEAKER_COUNT", "2")
    assert _configured_speaker_count() == 2

    monkeypatch.setenv("AUDIT_SPEAKER_COUNT", "")
    assert _configured_speaker_count() is None

    monkeypatch.setenv("AUDIT_SPEAKER_COUNT", "many")
    with pytest.raises(RuntimeError, match="positive integer"):
        _configured_speaker_count()


def test_rejects_transcript_segments_with_reversed_timestamps() -> None:
    with pytest.raises(ValueError, match="must not precede"):
        TranscriptSegment(start=5, end=4, speaker_id="Speaker 0", text="发言")


def test_transcribes_each_vad_clip_and_keeps_speaker_and_timing_binding(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    wav_path = tmp_path / "preprocessed.wav"
    wav_path.write_bytes(b"wav")
    clip_paths: list = []

    class FakeVAD:
        def generate(self, *, input: str) -> list[dict[str, object]]:
            assert input == str(wav_path)
            return [{"value": [[0, 1000], [1000, 2500]]}]

    class FakeSpeaker:
        def generate(self, **kwargs: object) -> list[dict[str, object]]:
            assert kwargs["fs"] == 16000
            assert kwargs["batch_size"] == 1
            return [
                {
                    "spk_embedding": (
                        [[1.0, 0.0]] if len(clip_paths) == 1 else [[0.0, 1.0]]
                    )
                }
            ]

    def extract_clip(path, start: float, end: float):
        assert path == wav_path
        clip_path = tmp_path / f"clip-{len(clip_paths) + 1}.wav"
        clip_path.write_bytes(f"clip-{start}-{end}".encode())
        clip_paths.append(clip_path)
        return clip_path

    recognized: list[bytes] = []

    def fake_qwen(clip: bytes) -> str:
        recognized.append(clip)
        return f"云端文本{len(recognized)}"

    monkeypatch.setattr(asr_pipeline, "convert_audio_to_pcm_wav", lambda path: wav_path)
    monkeypatch.setattr(asr_pipeline, "_load_vad_model", lambda: FakeVAD())
    monkeypatch.setattr(asr_pipeline, "_load_speaker_model", lambda: FakeSpeaker())
    monkeypatch.setattr(asr_pipeline, "extract_audio_segment_to_file", extract_clip)
    monkeypatch.setattr(asr_pipeline, "transcribe_qwen_audio", fake_qwen)
    monkeypatch.setattr(
        asr_pipeline, "_speaker_labels", lambda vectors, threshold, count: [0, 1]
    )

    progress: list[tuple[int, str]] = []
    segments = asr_pipeline.transcribe_audio(
        tmp_path / "interview.mp3",
        lambda percentage, message: progress.append((percentage, message)),
    )

    assert recognized == [
        b"clip-0.0-1.0",
        b"clip-1.0-2.5",
    ]
    assert [
        (segment.start, segment.end, segment.speaker_id, segment.text)
        for segment in segments
    ] == [
        (0.0, 1.0, "Speaker 0", "云端文本1"),
        (1.0, 2.5, "Speaker 1", "云端文本2"),
    ]
    assert not wav_path.exists()
    assert all(not clip_path.exists() for clip_path in clip_paths)
    assert progress[-1][0] == 95


def test_removes_audio_files_when_qwen_asr_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    wav_path = tmp_path / "preprocessed.wav"
    wav_path.write_bytes(b"wav")
    clip_path = tmp_path / "clip.wav"
    clip_path.write_bytes(b"clip")

    class FakeVAD:
        def generate(self, **kwargs: object) -> list[dict[str, object]]:
            return [{"value": [[0, 1000]]}]

    class FakeSpeaker:
        def generate(self, **kwargs: object) -> list[dict[str, object]]:
            return [{"spk_embedding": [[1.0, 0.0]]}]

    monkeypatch.setattr(asr_pipeline, "convert_audio_to_pcm_wav", lambda path: wav_path)
    monkeypatch.setattr(asr_pipeline, "_load_vad_model", lambda: FakeVAD())
    monkeypatch.setattr(asr_pipeline, "_load_speaker_model", lambda: FakeSpeaker())
    monkeypatch.setattr(
        asr_pipeline, "extract_audio_segment_to_file", lambda *args: clip_path
    )

    def fail_asr(clip: bytes) -> str:
        raise RuntimeError("云端不可用")

    monkeypatch.setattr(asr_pipeline, "transcribe_qwen_audio", fail_asr)

    with pytest.raises(RuntimeError, match="云端不可用"):
        asr_pipeline.transcribe_audio(tmp_path / "interview.wav")
    assert not wav_path.exists()
    assert not clip_path.exists()
