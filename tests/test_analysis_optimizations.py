import threading

import pytest

from backend import llm_analyzer
from backend.llm_analyzer import LLMAnalysisError, _build_analysis_prompt, _validate_analysis, analyze_rcm
from backend.schemas import (
    EvidenceReference,
    InterviewSemanticSummary,
    RCMObjective,
    RCMRootAnalysis,
    RCMRowAnalysis,
)

_REAL_SUMMARIZER = llm_analyzer._summarize_transcript_chunk


@pytest.fixture(autouse=True)
def reset_analysis_state(monkeypatch: pytest.MonkeyPatch) -> None:
    llm_analyzer._clear_analysis_cache()
    monkeypatch.setattr(llm_analyzer, "SEMANTIC_SUMMARY_MIN_CHARS", 0)
    monkeypatch.setattr(
        llm_analyzer,
        "_summarize_transcript_chunk",
        lambda transcript: InterviewSemanticSummary(),
    )


def _objective(identifier: str = "1") -> RCMObjective:
    return RCMObjective(
        objective_no=identifier,
        control_objective=f"控制目标 {identifier}",
        key_procedure="",
        worksheet_row=2,
    )


def _result(objective_no: str = "1") -> RCMRowAnalysis:
    return RCMRowAnalysis(
        objective_no=objective_no,
        current_control_activities="",
        control_frequency="",
        walkthrough_document="",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
    )


def test_fuzzy_quote_match_accepts_minor_asr_noise() -> None:
    analysis = RCMRootAnalysis(
        results=[
            _result().model_copy(
                update={
                    "current_control_activities": "每月完成对账",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=5,
                            quote="每个月都会完成银行对账工作",
                        )
                    ],
                }
            )
        ]
    )

    validated = _validate_analysis(
        analysis,
        [_objective()],
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每个月都会完成银行对账的工作",
    )

    assert validated.results[0].current_control_activities == "每月完成对账"


def test_fuzzy_quote_match_still_rejects_fabricated_quotes() -> None:
    analysis = RCMRootAnalysis(
        results=[
            _result().model_copy(
                update={
                    "current_control_activities": "每月完成对账",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=5,
                            quote="每周由董事会复核全部凭证",
                        )
                    ],
                }
            )
        ]
    )

    with pytest.raises(LLMAnalysisError, match="could not be verified"):
        _validate_analysis(
            analysis,
            [_objective()],
            "[source_id=recording-1; file=interview.wav] "
            "[00:00:01-00:00:05] A: 每个月都会完成银行对账的工作",
        )


def test_speaker_roster_is_added_for_multi_speaker_transcripts() -> None:
    transcript = (
        "[source_id=recording-1; file=interview.wav] [00:00:01-00:00:05] 审计师: 你们每月对账吗？"
        "\n[source_id=recording-1; file=interview.wav] [00:00:06-00:00:10] 财务经理: 是的，每月对账。"
    )

    prompt = _build_analysis_prompt([_objective()], transcript, None)

    assert "<speaker_roster>" in prompt
    assert "审计师: 1 条发言" in prompt
    assert "财务经理: 1 条发言" in prompt
    assert "提问方的问题、假设或引导语不得作为控制执行证据" in prompt


def test_speaker_roster_is_omitted_for_single_speaker_transcripts() -> None:
    transcript = (
        "[source_id=recording-1; file=interview.wav] [00:00:01-00:00:05] A: 每月对账"
        "\n[source_id=recording-1; file=interview.wav] [00:00:06-00:00:10] A: 每月复核"
    )

    prompt = _build_analysis_prompt([_objective()], transcript, None)

    assert "<speaker_roster>" not in prompt


def test_deficient_diagnosis_backfills_missing_control_gap() -> None:
    objective = _objective()
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 付款没有主管审批"
    )
    analysis = RCMRootAnalysis(
        results=[
            _result().model_copy(
                update={
                    "control_objective": objective.control_objective,
                    "conclusion_status": "deficient",
                    "is_ai_inferred": True,
                    "source_quote_snippets": ["付款没有主管审批"],
                    "defects_identified": "付款未经主管审批，授权控制失效。",
                    "control_gap": "",
                    "is_deficiency": True,
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=5,
                            quote="付款没有主管审批",
                        )
                    ],
                }
            )
        ]
    )

    validated = _validate_analysis(analysis, [objective], transcript).results[0]

    assert validated.control_gap == "付款未经主管审批，授权控制失效。"


def test_llm_timeout_reads_environment_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    assert (
        llm_analyzer._llm_timeout_seconds()
        == llm_analyzer.LLM_ANALYSIS_TIMEOUT_SECONDS
    )

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "45")
    assert llm_analyzer._llm_timeout_seconds() == 45

    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "0")
    assert (
        llm_analyzer._llm_timeout_seconds()
        == llm_analyzer.LLM_ANALYSIS_TIMEOUT_SECONDS
    )


def test_retry_attempts_read_environment_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("LLM_CONNECTION_RETRY_ATTEMPTS", raising=False)
    monkeypatch.delenv("LLM_STREAM_RETRY_ATTEMPTS", raising=False)
    assert (
        llm_analyzer._connection_retry_attempts()
        == llm_analyzer.LLM_CONNECTION_RETRY_ATTEMPTS
    )
    assert (
        llm_analyzer._stream_retry_attempts()
        == llm_analyzer.LLM_STREAM_RETRY_ATTEMPTS
    )

    monkeypatch.setenv("LLM_CONNECTION_RETRY_ATTEMPTS", "0")
    monkeypatch.setenv("LLM_STREAM_RETRY_ATTEMPTS", "4")
    assert llm_analyzer._connection_retry_attempts() == 0
    assert llm_analyzer._stream_retry_attempts() == 4


def test_semantic_summary_skips_short_chunks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_analyzer, "SEMANTIC_SUMMARY_MIN_CHARS", 500)
    called: list[str] = []

    def summarize(chunk: str) -> InterviewSemanticSummary:
        called.append(chunk)
        return InterviewSemanticSummary()

    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", summarize)
    monkeypatch.setattr(
        llm_analyzer,
        "_run_analysis_request",
        lambda *args, **kwargs: RCMRootAnalysis(results=[_result()]),
    )

    analyze_rcm(
        [_objective()],
        "[source_id=recording-1; file=interview.wav] [00:00:01-00:00:05] A: 每月审批",
    )

    assert called == []


def test_semantic_summaries_run_concurrently(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm_analyzer, "TRANSCRIPT_CHUNK_MAX_CHARS", 80)
    monkeypatch.setattr(llm_analyzer, "TRANSCRIPT_CHUNK_OVERLAP_LINES", 0)
    monkeypatch.setattr(llm_analyzer, "RCM_ANALYSIS_CONCURRENCY", 2)
    barrier = threading.Barrier(2, timeout=5)

    def summarize(chunk: str) -> InterviewSemanticSummary:
        barrier.wait()
        return InterviewSemanticSummary()

    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", summarize)
    monkeypatch.setattr(
        llm_analyzer,
        "_run_analysis_request",
        lambda *args, **kwargs: RCMRootAnalysis(results=[_result()]),
    )
    transcript = (
        "[source_id=s1; file=a.wav] [00:00:00-00:00:01] A: 第一段访谈证据内容"
        "\n[source_id=s2; file=b.wav] [00:00:02-00:00:03] B: 第二段访谈证据内容"
    )

    analyze_rcm([_objective()], transcript)


def test_analysis_fingerprint_changes_with_pipeline_version() -> None:
    objective = _objective()
    first = llm_analyzer._analysis_fingerprint(objective, "访谈", None)

    assert isinstance(first, str)
    assert first == llm_analyzer._analysis_fingerprint(objective, "访谈", None)
    assert first != llm_analyzer._analysis_fingerprint(objective, "访谈二", None)
