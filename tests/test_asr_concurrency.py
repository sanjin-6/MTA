import importlib

import pytest

from backend import main


def _reload_with_env(monkeypatch: pytest.MonkeyPatch, value: str | None) -> int:
    if value is None:
        monkeypatch.delenv("ASR_CONCURRENCY", raising=False)
    else:
        monkeypatch.setenv("ASR_CONCURRENCY", value)
    reloaded = importlib.reload(main)
    return reloaded._asr_semaphore._value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, 3),
        ("5", 5),
        ("1", 1),
        ("0", 3),
        ("abc", 3),
    ],
)
def test_asr_concurrency_reads_environment(
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
    expected: int,
) -> None:
    assert _reload_with_env(monkeypatch, value) == expected
