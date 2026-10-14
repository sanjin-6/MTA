from backend.workflow import analysis_fingerprint


def test_fingerprint_is_stable_for_same_workflow_inputs() -> None:
    rows = [{"start": 0.1, "end": 0.8, "speaker": "审计师", "text": "你好"}]

    assert analysis_fingerprint(("rcm.xlsx", 1024), rows) == analysis_fingerprint(
        ("rcm.xlsx", 1024), rows
    )


def test_fingerprint_changes_when_rcm_or_transcript_changes() -> None:
    rows = [{"start": 0.1, "end": 0.8, "speaker": "审计师", "text": "你好"}]
    original = analysis_fingerprint(("rcm.xlsx", 1024), rows)

    assert analysis_fingerprint(("other.xlsx", 1024), rows) != original
    assert analysis_fingerprint(
        ("rcm.xlsx", 1024),
        [{"start": 0.1, "end": 0.8, "speaker": "审计师", "text": "您好"}],
    ) != original
