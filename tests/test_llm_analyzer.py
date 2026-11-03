import threading
from time import monotonic, sleep
from types import SimpleNamespace

import httpx
import pytest
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError

from backend import llm_analyzer
from backend.llm_analyzer import (
    LLMAnalysisError,
    LLMConfigurationError,
    _build_analysis_prompt,
    _canonicalize_analysis_evidence,
    _client_settings,
    _merge_change_type,
    _merge_analysis_rows,
    _repair_diagnosis_contract,
    _resolve_shared_evidence,
    _validate_analysis,
    analyze_rcm,
    sanitize_analysis_for_export,
)
from backend.schemas import (
    EvidenceReference,
    InterviewFact,
    InterviewSemanticSummary,
    RCMObjective,
    RCMRootAnalysis,
    RCMRowAnalysis,
)

_REAL_SUMMARIZER = llm_analyzer._summarize_transcript_chunk


@pytest.fixture(autouse=True)
def clear_analysis_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    llm_analyzer._clear_analysis_cache()
    monkeypatch.setattr(llm_analyzer, "SEMANTIC_SUMMARY_MIN_CHARS", 0)
    monkeypatch.setattr(
        llm_analyzer,
        "_summarize_transcript_chunk",
        lambda transcript: InterviewSemanticSummary(),
    )


def _result(objective_no: str) -> RCMRowAnalysis:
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


def test_shared_evidence_is_assigned_to_one_objective() -> None:
    evidence = EvidenceReference(
        source_id="audio-1",
        source_name="interview.wav",
        start=10,
        end=15,
        speaker="被访谈人",
        quote="每月由财务经理复核银行对账单",
    )
    objectives = [
        RCMObjective(
            objective_no="RCM-1",
            control_objective="每月复核银行对账单",
            key_procedure="银行对账",
            worksheet_row=2,
        ),
        RCMObjective(
            objective_no="RCM-2",
            control_objective="印章保管登记",
            key_procedure="印章管理",
            worksheet_row=3,
        ),
    ]
    first = _result("RCM-1").model_copy(
        update={"current_control_activities": "每月复核银行对账单"}
    )
    second = _result("RCM-2").model_copy(
        update={"current_control_activities": "每月复核银行对账单"}
    )
    first.evidence = [evidence.model_copy(deep=True)]
    second.evidence = [evidence.model_copy(deep=True)]

    result = _resolve_shared_evidence(
        RCMRootAnalysis(results=[first, second]), objectives, ""
    )

    assert result.results[0].evidence[0].shared_objectives == []
    assert result.results[0].evidence_review_warning == ""
    assert result.results[1].evidence == []
    assert "关联性更强" in result.results[1].evidence_review_warning


def test_identical_objective_text_ties_resolve_deterministically() -> None:
    objectives = [
        RCMObjective(
            objective_no="2",
            control_objective="内部控制",
            key_procedure="内部控制",
            worksheet_row=3,
        ),
        RCMObjective(
            objective_no="1",
            control_objective="内部控制",
            key_procedure="内部控制",
            worksheet_row=2,
        ),
    ]
    shared = EvidenceReference(
        source_id="audio-1", start=1, end=6, speaker="A", quote="相关内容"
    )
    first = _result("1").model_copy(
        update={"current_control_activities": "相关", "evidence": [shared.model_copy(deep=True)]}
    )
    second = _result("2").model_copy(
        update={"current_control_activities": "相关", "evidence": [shared.model_copy(deep=True)]}
    )

    resolved = _resolve_shared_evidence(
        RCMRootAnalysis(results=[first, second]), objectives, ""
    )

    kept = [row for row in resolved.results if row.evidence]
    assert [row.objective_no for row in kept] == ["1"]
    assert resolved.results[1].evidence == []
    assert "关联性更强" in resolved.results[1].evidence_review_warning


def test_distinct_evidence_is_left_untouched() -> None:
    objectives = [
        RCMObjective(
            objective_no="RCM-1",
            control_objective="每月复核银行对账单",
            key_procedure="银行对账",
            worksheet_row=2,
        ),
        RCMObjective(
            objective_no="RCM-2",
            control_objective="印章保管登记",
            key_procedure="印章管理",
            worksheet_row=3,
        ),
    ]
    first = _result("RCM-1")
    second = _result("RCM-2")
    first.evidence = [EvidenceReference(source_id="audio-1", start=1, end=2)]
    second.evidence = [EvidenceReference(source_id="audio-1", start=4, end=5)]

    result = _resolve_shared_evidence(
        RCMRootAnalysis(results=[first, second]), objectives, ""
    )

    assert len(result.results[0].evidence) == 1
    assert len(result.results[1].evidence) == 1
    assert not result.results[0].evidence_review_warning
    assert not result.results[1].evidence_review_warning


class _FakeCompletionStream:
    def __init__(self, content: str) -> None:
        self._chunks = [
            SimpleNamespace(
                choices=[
                    SimpleNamespace(delta=SimpleNamespace(content=content[index : index + 12]))
                ]
            )
            for index in range(0, len(content), 12)
        ]

    def __enter__(self) -> "_FakeCompletionStream":
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def __iter__(self):
        return iter(self._chunks)


def test_requires_exactly_one_analysis_for_each_objective() -> None:
    objectives = [
        RCMObjective(
            objective_no=identifier,
            control_objective=identifier,
            key_procedure="",
            worksheet_row=index,
        )
        for index, identifier in enumerate(("1", "2"), start=2)
    ]

    with pytest.raises(LLMAnalysisError, match="missing identifiers: 2"):
        _validate_analysis(RCMRootAnalysis(results=[_result("1")]), objectives)

    with pytest.raises(LLMAnalysisError, match="unknown identifiers: 3"):
        _validate_analysis(RCMRootAnalysis(results=[_result("1"), _result("3")]), objectives)


def test_accepts_complete_analysis() -> None:
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]
    analysis = RCMRootAnalysis(results=[_result("1")])

    assert _validate_analysis(analysis, objectives) == analysis


def test_rejects_evidence_from_an_unknown_recording() -> None:
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "evidence": [
                        EvidenceReference(source_id="unknown", start=1, end=2)
                    ]
                }
            )
        ]
    )

    with pytest.raises(LLMAnalysisError, match="could not be verified"):
        _validate_analysis(
            analysis,
            objectives,
            "[source_id=recording-1; file=interview.wav] [00:00:01-00:00:02]",
        )


def test_rejects_evidence_timestamps_outside_the_source_transcript() -> None:
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            source_name="interview.wav",
                            start=30,
                            end=40,
                        )
                    ]
                }
            )
        ]
    )

    with pytest.raises(LLMAnalysisError, match="could not be verified"):
        _validate_analysis(
            analysis,
            objectives,
            "[source_id=recording-1; file=interview.wav] [00:00:01-00:00:05]",
        )


def test_binds_evidence_filename_to_its_source_identifier() -> None:
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            source_name="model-invented.wav",
                            start=2,
                            end=4,
                            quote="每月完成对账",
                        )
                    ]
                }
            )
        ]
    )

    validated = _validate_analysis(
        analysis,
        objectives,
        "[source_id=recording-1; file=actual.wav] "
        "[00:00:01-00:00:05] A: 每月完成对账",
    )

    assert validated.results[0].evidence[0].source_name == "actual.wav"


def test_traditional_quote_matches_simplified_transcript() -> None:
    objective = RCMObjective(
        objective_no="1",
        control_objective="每月完成对账",
        key_procedure="",
        worksheet_row=2,
    )
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "conclusion_status": "effective",
                    "current_control_activities": "每月完成对账",
                    "control_frequency": "每月",
                    "source_quote_snippets": ["每月完成对账"],
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=2,
                            end=4,
                            speaker="A",
                            quote="每月完成對賬",
                        )
                    ],
                }
            )
        ]
    )

    validated = _validate_analysis(
        analysis,
        [objective],
        "[source_id=recording-1; file=actual.wav] "
        "[00:00:01-00:00:05] A: 每月完成对账",
    )

    assert validated.results[0].evidence[0].quote == "每月完成對賬"


def test_insufficient_row_without_evidence_keeps_extracted_facts() -> None:
    objective = RCMObjective(
        objective_no="1",
        control_objective="每月完成对账",
        key_procedure="",
        worksheet_row=2,
    )
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "is_insufficient_evidence": True,
                    "current_control_activities": "受访者仅提及由财务复核",
                    "control_frequency": "",
                    "source_quote_snippets": [],
                    "evidence": [],
                }
            )
        ]
    )

    validated = _validate_analysis(analysis, [objective], "短逐字稿")

    row = validated.results[0]
    assert row.is_insufficient_evidence is True
    assert row.current_control_activities == "受访者仅提及由财务复核"
    assert row.conclusion_status is None


def test_insufficient_row_drops_unverifiable_evidence_and_keeps_facts() -> None:
    objective = RCMObjective(
        objective_no="1",
        control_objective="每月完成对账",
        key_procedure="",
        worksheet_row=2,
    )
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "is_insufficient_evidence": True,
                    "current_control_activities": "受访者仅提及由财务复核",
                    "source_quote_snippets": ["仅提及由财务复核"],
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=2,
                            end=4,
                            speaker="A",
                            quote="这段引文在逐字稿里根本不存在",
                        )
                    ],
                }
            )
        ]
    )

    validated = _validate_analysis(
        analysis,
        [objective],
        "[source_id=recording-1; file=actual.wav] "
        "[00:00:01-00:00:05] A: 仅提及由财务复核",
    )

    row = validated.results[0]
    assert row.is_insufficient_evidence is True
    assert row.current_control_activities == "受访者仅提及由财务复核"
    assert row.evidence == []


def test_rejects_quote_not_found_in_the_referenced_transcript_interval() -> None:
    objective = _objective("1")
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "每月完成对账",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=4,
                            quote="模型编造的说法",
                        )
                    ],
                }
            )
        ]
    )

    with pytest.raises(LLMAnalysisError, match="could not be verified"):
        _validate_analysis(
            analysis,
            [objective],
            "[source_id=recording-1; file=interview.wav] "
            "[00:00:01-00:00:05] A: 每月完成对账",
        )


def _two_line_transcript() -> str:
    return (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:06] 张三（被访谈人）: 我们每个月都会核对银行余额。\n"
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:06-00:00:12] 张三（被访谈人）: 核对完之后由财务经理签字确认。\n"
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:40-00:00:45] 张三（被访谈人）: 印章放在财务室的保险柜里。"
    )


def test_accepts_quote_that_spans_consecutive_transcript_lines() -> None:
    objective = _objective("1")
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "每月完成对账",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=12,
                            quote="我们每个月都会核对银行余额。核对完之后由财务经理签字确认",
                        )
                    ],
                }
            )
        ]
    )

    validated = _validate_analysis(analysis, [objective], _two_line_transcript())

    assert validated.results[0].evidence[0].quote


def test_accepts_quote_prefixed_with_speaker_label() -> None:
    objective = _objective("1")
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "每月完成对账",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=6,
                            quote="张三（被访谈人）: 我们每个月都会核对银行余额",
                        )
                    ],
                }
            )
        ]
    )

    validated = _validate_analysis(analysis, [objective], _two_line_transcript())

    assert validated.results[0].evidence[0].quote


def test_rejects_quote_taken_from_an_unrelated_time_range() -> None:
    objective = _objective("1")
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "每月完成对账",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=6,
                            quote="印章放在财务室的保险柜里",
                        )
                    ],
                }
            )
        ]
    )

    with pytest.raises(LLMAnalysisError, match="outside the evidence time range"):
        _validate_analysis(analysis, [objective], _two_line_transcript())


def test_semantic_summary_keeps_a_quote_spanning_several_lines() -> None:
    summary = InterviewSemanticSummary(
        facts=[
            InterviewFact(
                summary="每月核对银行余额并由财务经理签字",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        start=1,
                        end=12,
                        quote="我们每个月都会核对银行余额。核对完之后由财务经理签字确认",
                    )
                ],
            )
        ]
    )

    canonical = llm_analyzer._canonicalize_semantic_evidence(
        summary, _two_line_transcript()
    )

    assert len(canonical.facts) == 1
    evidence = canonical.facts[0].evidence[0]
    assert "我们每个月都会核对银行余额" in evidence.quote
    assert "核对完之后由财务经理签字确认" in evidence.quote
    assert evidence.start == 1
    assert evidence.end == 12


def test_shared_evidence_is_assigned_to_the_most_relevant_objective() -> None:
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:06] 张三（被访谈人）: 我们每个月都会核对银行余额。\n"
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:20-00:00:25] 张三（被访谈人）: 印章平时锁在财务室的柜子里。"
    )
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="每月核对银行账户余额",
            key_procedure="银行账户管理",
            worksheet_row=2,
            category="资金管理",
        ),
        RCMObjective(
            objective_no="2",
            control_objective="印章保管与使用登记",
            key_procedure="印章管理",
            worksheet_row=3,
            category="资金管理",
        ),
    ]
    shared = EvidenceReference(
        source_id="recording-1",
        source_name="interview.wav",
        start=1,
        end=6,
        speaker="张三",
        quote="我们每个月都会核对银行余额",
    )
    bank = _result("1").model_copy(
        update={
            "current_control_activities": "每月核对银行余额",
            "evidence": [shared.model_copy(deep=True)],
        }
    )
    seal = _result("2").model_copy(
        update={
            "current_control_activities": "每月核对银行余额",
            "evidence": [shared.model_copy(deep=True)],
        }
    )

    resolved = _resolve_shared_evidence(
        RCMRootAnalysis(results=[bank, seal]), objectives, transcript
    )

    bank_row, seal_row = resolved.results
    assert len(bank_row.evidence) == 1
    assert bank_row.evidence[0].shared_objectives == []
    assert bank_row.evidence_review_warning == ""
    assert seal_row.evidence == []
    assert seal_row.validation_warning == ""
    assert "关联性更强" in seal_row.evidence_review_warning
    assert seal_row.current_control_activities == ""


def test_paraphrased_evidence_quote_is_realigned_to_the_transcript() -> None:
    objective = _objective("1")
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "每月完成对账",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=6,
                            quote="每个月财务都会核对一次银行账户余额",
                        )
                    ],
                }
            )
        ]
    )

    realigned = _canonicalize_analysis_evidence(analysis, _two_line_transcript())
    evidence = realigned.results[0].evidence[0]

    assert evidence.quote == "我们每个月都会核对银行余额。"
    assert evidence.speaker == "张三（被访谈人）"
    _validate_analysis(realigned, [objective], _two_line_transcript())


def test_quote_with_wrong_timestamps_is_realigned_from_full_transcript() -> None:
    objective = _objective("1")
    filler = "".join(
        "[source_id=recording-1; file=interview.wav] "
        f"[00:00:{10 + index:02d}-00:00:{11 + index:02d}] 张三（被访谈人）: 第{index}句闲聊内容。\n"
        for index in range(1, 7)
    )
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:06] 张三（被访谈人）: 我们每个月都会核对银行余额。\n"
        + filler
        + "[source_id=recording-1; file=interview.wav] "
        "[00:01:40-00:01:45] 李四（被访谈人）: 采购申请由部门经理审批后交财务复核。"
    )
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "采购申请由部门经理审批后交财务复核",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=6,
                            quote="采购申请需要先由部门经理审批，然后才交给财务复核",
                        )
                    ],
                }
            )
        ]
    )

    realigned = _canonicalize_analysis_evidence(analysis, transcript)
    evidence = realigned.results[0].evidence[0]

    assert evidence.quote == "采购申请由部门经理审批后交财务复核。"
    assert evidence.start == 100
    assert evidence.end == 105
    _validate_analysis(realigned, [objective], transcript)


def test_repair_hints_quote_candidate_transcript_lines() -> None:
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=6,
                            quote="每个月财务都核对一次账户",
                        )
                    ],
                }
            )
        ]
    )

    hints = llm_analyzer._repair_hints(
        analysis,
        {"1": ["quoted text does not match the transcript"]},
        _two_line_transcript(),
    )

    assert "目标 1" in hints
    assert "我们每个月都会核对银行余额" in hints


def test_diagnosis_contract_is_repaired_instead_of_discarding_the_finding() -> None:
    objective = _objective("1")
    evidence = EvidenceReference(
        source_id="recording-1",
        start=1,
        end=6,
        speaker="张三",
        quote="我们每个月都会核对银行余额",
    )
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "conclusion_status": "deficient",
                    "is_deficiency": False,
                    "is_insufficient_evidence": True,
                    "control_gap": "未见财务经理签字确认",
                    "source_quote_snippets": ["每个月财务都会核对一次银行账户余额"],
                    "evidence": [evidence],
                }
            )
        ]
    )

    repaired = _repair_diagnosis_contract(analysis)
    validated = _validate_analysis(repaired, [objective], _two_line_transcript())

    row = validated.results[0]
    assert row.conclusion_status == "deficient"
    assert row.is_deficiency is True
    assert row.is_insufficient_evidence is False
    assert row.defects_identified == "未见财务经理签字确认"
    assert row.source_quote_snippets == ["我们每个月都会核对银行余额"]
    assert not row.validation_warning


def test_analyze_rcm_assigns_shared_evidence_to_the_best_objective(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:06] 张三（被访谈人）: 我们每个月都会核对银行余额。"
    )
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="每月核对银行账户余额",
            key_procedure="银行账户管理",
            worksheet_row=2,
            category="资金管理",
        ),
        RCMObjective(
            objective_no="2",
            control_objective="印章保管与使用登记",
            key_procedure="印章管理",
            worksheet_row=3,
            category="资金管理",
        ),
    ]
    shared_evidence = {
        "source_id": "recording-1",
        "source_name": "interview.wav",
        "start": 1,
        "end": 6,
        "speaker": "张三",
        "quote": "我们每个月都会核对银行余额",
    }
    response = {
        "results": [
            {
                **_result("1").model_dump(mode="json"),
                "control_objective": "每月核对银行账户余额",
                "current_control_activities": "每月核对银行余额",
                "evidence": [dict(shared_evidence)],
            },
            {
                **_result("2").model_dump(mode="json"),
                "control_objective": "印章保管与使用登记",
                "current_control_activities": "每月核对银行余额",
                "evidence": [dict(shared_evidence)],
            },
        ]
    }
    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **request: _FakeCompletionStream(
                        llm_analyzer.json.dumps(response, ensure_ascii=False)
                    )
                )
            )
        ),
    )

    analysis = analyze_rcm(objectives, transcript)

    bank_row, seal_row = analysis.results
    assert len(bank_row.evidence) == 1
    assert bank_row.evidence_review_warning == ""
    assert seal_row.evidence == []
    assert seal_row.current_control_activities == ""
    assert seal_row.validation_warning == ""
    assert "关联性更强" in seal_row.evidence_review_warning


def test_rejects_classified_findings_without_playable_evidence() -> None:
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={"current_control_activities": "每月完成对账"}
            )
        ]
    )

    with pytest.raises(LLMAnalysisError, match="without playable evidence: 1"):
        _validate_analysis(
            analysis,
            objectives,
            "[source_id=recording-1; file=interview.wav] [00:00:01-00:00:05]",
        )


def test_allows_one_relevant_evidence_item_to_support_multiple_finding_fields() -> None:
    objective = _objective("1")
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "每月完成对账",
                    "control_frequency": "每月",
                    "control_gap": "对账后未说明复核处理",
                    "walkthrough_document": "访谈说明每月对账流程",
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=4,
                            quote="每月完成对账",
                        )
                    ],
                }
            )
        ]
    )

    validated = _validate_analysis(
        analysis,
        [objective],
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成对账",
    )

    assert validated.results[0].control_gap == "对账后未说明复核处理"


def test_merge_does_not_judge_deficiency_when_interview_frequency_is_unknown() -> None:
    result = _result("1").model_copy(
        update={
            "current_control_activities": "按实际需要处理付款",
            "control_frequency": "访谈未提及控制频率",
            "control_gap": "访谈未说明审批步骤",
            "deficiency": "未执行审批",
            "is_deficiency": True,
            "updated_status": "缺陷",
            "change_type": "新增缺陷",
            "evidence": [
                EvidenceReference(
                    source_id="recording-1",
                    start=1,
                    end=4,
                    quote="按实际需要处理付款",
                )
            ],
        }
    )

    merged = _merge_analysis_rows(_objective("1"), [result])

    assert merged.current_control_activities == "按实际需要处理付款"
    assert merged.control_gap == "访谈未说明审批步骤"
    assert merged.control_frequency == ""
    assert merged.deficiency == ""
    assert merged.is_deficiency is False
    assert merged.updated_status == ""
    assert merged.change_type == ""
    assert len(merged.evidence) == 1


def test_cleared_chunk_does_not_warn_when_another_chunk_concluded() -> None:
    cleared = RCMRowAnalysis(
        objective_no="1",
        current_control_activities="",
        control_frequency="",
        walkthrough_document="",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
        validation_warning="该目标结论未通过录音证据或状态校验，本轮未形成可用结论",
    )
    conclusion = _evidence_row(_objective("1"), 1, "采购申请由经理审批。")

    merged = _merge_analysis_rows(_objective("1"), [cleared, conclusion])

    assert merged.current_control_activities == "采购申请由经理审批。"
    assert merged.validation_warning == ""
    assert merged.evidence


def test_cleared_chunk_keeps_its_warning_when_nothing_else_concluded() -> None:
    cleared = RCMRowAnalysis(
        objective_no="1",
        current_control_activities="",
        control_frequency="",
        walkthrough_document="",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
        validation_warning="该目标结论未通过录音证据或状态校验，本轮未形成可用结论",
    )

    merged = _merge_analysis_rows(_objective("1"), [cleared])

    assert merged.current_control_activities == ""
    assert merged.validation_warning == (
        "该目标结论未通过录音证据或状态校验，本轮未形成可用结论"
    )


def test_rejects_classified_findings_without_a_transcript() -> None:
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="",
        worksheet_row=2,
    )
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={"updated_status": "合规"}
            )
        ]
    )

    with pytest.raises(LLMAnalysisError, match="without playable evidence: 1"):
        _validate_analysis(analysis, [objective])


def test_rejects_duplicate_objective_results() -> None:
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]

    with pytest.raises(LLMAnalysisError, match="duplicate identifiers: 1"):
        _validate_analysis(RCMRootAnalysis(results=[_result("1"), _result("1")]), objectives)


def test_rejects_results_not_in_rcm_order() -> None:
    objectives = [
        RCMObjective(
            objective_no=identifier,
            control_objective=identifier,
            key_procedure="",
            worksheet_row=index,
        )
        for index, identifier in enumerate(("1", "2"), start=2)
    ]

    with pytest.raises(LLMAnalysisError, match="not in the original RCM order"):
        _validate_analysis(
            RCMRootAnalysis(results=[_result("2"), _result("1")]),
            objectives,
        )


def test_qwen_settings_use_dashscope_key_and_openai_compatible_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.delenv("DASHSCOPE_BASE_URL", raising=False)
    monkeypatch.delenv("QWEN_MODEL", raising=False)

    assert _client_settings() == (
        "qwen",
        "test-key",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "qwen3.5-plus",
    )


def test_qwen_analysis_uses_json_object_and_validates_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("QWEN_MODEL", "qwen3.5-plus")
    captured: dict[str, object] = {}
    response_body = RCMRootAnalysis(results=[_result("1")]).model_dump_json()

    def create_completion(**kwargs: object) -> object:
        captured.update(kwargs)
        return _FakeCompletionStream(response_body)

    def fake_openai(**kwargs: str) -> object:
        captured["client"] = kwargs
        return SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        )

    monkeypatch.setattr(llm_analyzer, "OpenAI", fake_openai)
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]

    progress: list[tuple[int, str]] = []
    analysis = analyze_rcm(
        objectives,
        "访谈逐字稿",
        lambda percent, message: progress.append((percent, message)),
    )

    assert analysis.results[0].objective_no == "1"
    assert captured["client"] == {
        "api_key": "test-key",
        "base_url": "https://example.test/v1",
        "timeout": 300,
        "max_retries": 0,
    }
    assert [percent for percent, _ in progress] == [10, 20, 35, 85]
    assert captured["model"] == "qwen3.5-plus"
    assert captured["response_format"] == {"type": "json_object"}
    assert captured["stream"] is True
    assert "JSON" in captured["messages"][1]["content"]
    assert '"results"' in captured["messages"][1]["content"]
    assert '"current_control_activities"' in captured["messages"][1]["content"]
    assert '"is_deficiency":false' in captured["messages"][1]["content"]
    assert '"source_name":"file name from transcript"' in captured["messages"][1]["content"]
    assert "访谈逐字稿" in captured["messages"][1]["content"]
    assert "三态判定" in captured["messages"][1]["content"]
    assert "只涉及其中一个" in captured["messages"][1]["content"]
    assert "不要求每个字段各自对应专属" in captured["messages"][1]["content"]
    assert "没有适用内容时使用空字串" in captured["messages"][1]["content"]
    assert "恰好输出 1 条结果" in captured["messages"][1]["content"]
    assert "繁体中文" in captured["messages"][1]["content"]
    assert "每个有状态结论或证据不足的目标必须附" in captured["messages"][1]["content"]
    assert "原始逐字稿是唯一审计证据" in captured["messages"][0]["content"]
    assert "is_ai_inferred=true" in captured["messages"][0]["content"]
    assert "conclusion_status 字段绝对不允许输出数字" in captured["messages"][0]["content"]


def test_qwen_stream_api_error_is_retried_and_diagnostics_are_logged(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer.time, "sleep", lambda _: None)
    calls = 0
    response = RCMRootAnalysis(results=[_result("1")]).model_dump_json()
    stream_error = APIError(
        "temporary server failure",
        httpx.Request("POST", "https://example.test/v1/chat/completions"),
        body={"code": "InternalError", "type": "server_error", "request_id": "req-123"},
    )

    class ErrorStream(_FakeCompletionStream):
        def __iter__(self):
            raise stream_error

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            return ErrorStream("")
        return _FakeCompletionStream(response)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm([_objective("1")], "访谈逐字稿")

    assert calls == 2
    assert analysis.results[0].objective_no == "1"
    assert "retrying" in caplog.text
    assert "InternalError" in caplog.text


def test_qwen_stream_api_error_exposes_safe_provider_details_after_retries(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer.time, "sleep", lambda _: None)
    calls = 0
    stream_error = APIError(
        "Authorization: Bearer sk-very-secret-token",
        httpx.Request("POST", "https://example.test/v1/chat/completions"),
        body={"code": "InternalError", "type": "server_error", "request_id": "req-456"},
    )

    class ErrorStream(_FakeCompletionStream):
        def __iter__(self):
            raise stream_error

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return ErrorStream("")

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    with pytest.raises(LLMAnalysisError, match="code=InternalError") as exc_info:
        analyze_rcm([_objective("1")], "访谈逐字稿")

    assert calls == llm_analyzer.LLM_STREAM_RETRY_ATTEMPTS + 1
    assert "req-456" in str(exc_info.value)
    assert "Authorization=[REDACTED]" in str(exc_info.value)
    assert "sk-very-secret-token" not in str(exc_info.value)
    assert "sk-very-secret-token" not in caplog.text


def test_cached_analysis_skips_repeat_model_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    calls = 0

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return _FakeCompletionStream(
            RCMRootAnalysis(results=[_result("1")]).model_dump_json()
        )

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )
    objective = _objective("1")

    first = analyze_rcm([objective], "相同访谈内容")
    second = analyze_rcm([objective], "相同访谈内容")

    assert first == second
    assert calls == 1


def test_retries_once_when_classified_findings_have_no_playable_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="检查审批记录",
        worksheet_row=2,
    )
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批"
    )
    requests: list[list[dict[str, str]]] = []
    responses = [
        RCMRootAnalysis(
            results=[
                _result("1").model_copy(
                    update={"current_control_activities": "每月完成审批"}
                )
            ]
        ),
        RCMRootAnalysis(
            results=[
                _result("1").model_copy(
                    update={
                        "current_control_activities": "每月完成审批",
                        "evidence": [
                            EvidenceReference(
                                source_id="recording-1",
                                start=1,
                                end=3,
                                speaker="A",
                                quote="每月完成审批",
                            )
                        ],
                    }
                )
            ]
        ),
    ]

    def create_completion(**kwargs: object) -> object:
        messages = kwargs["messages"]
        requests.append(messages)
        return _FakeCompletionStream(
            responses[len(requests) - 1].model_dump_json()
        )

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm([objective], transcript)

    assert len(requests) == 2
    assert "上一版结果未通过证据校验" in requests[1][-1]["content"]
    assert "不得推测或编造" in requests[1][-1]["content"]
    assert analysis.results[0].evidence[0].source_name == "interview.wav"


def test_clears_unsupported_findings_after_evidence_repair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="检查审批记录",
        worksheet_row=2,
    )
    response = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "每月完成审批",
                    "control_frequency": "每月",
                    "walkthrough_document": "已完成审批",
                    "control_gap": "审批未完整",
                    "deficiency": "审批未完整",
                    "is_deficiency": True,
                    "updated_status": "缺陷",
                    "change_type": "新增缺陷",
                    "reference": "00:00:01-00:00:05",
                }
            )
        ]
    ).model_dump_json()
    calls = 0
    warnings: list[str] = []

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return _FakeCompletionStream(response)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm(
        [objective],
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批",
        warning_callback=warnings.append,
    )

    assert calls == 3
    result = analysis.results[0]
    assert result.current_control_activities == "每月完成审批"
    assert result.control_frequency == "每月"
    assert result.walkthrough_document == "已完成审批"
    assert result.control_gap == ""
    assert result.deficiency == ""
    assert result.is_deficiency is False
    assert result.updated_status == ""
    assert result.change_type == ""
    assert result.reference == "00:00:01-00:00:05"
    assert result.evidence == []
    assert result.is_insufficient_evidence is True
    assert result.validation_warning.startswith(
        "该目标结论未通过录音证据或状态校验，本轮未形成可用结论"
    )
    assert "已保留已抽取的事实与证据" in result.validation_warning
    assert len(warnings) == 1
    assert "该目标结论未通过录音证据或状态校验，本轮未形成可用结论" in warnings[0]
    assert warnings[0].endswith("1")


def test_conclusion_without_frequency_is_downgraded_to_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="检查审批记录",
        worksheet_row=2,
    )
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] 张三（被访谈人）: 每月完成审批。"
    )
    response = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "conclusion_status": "effective",
                    "current_control_activities": "每月完成审批",
                    "walkthrough_document": "访谈确认已执行审批",
                    "updated_status": "合规",
                    "source_quote_snippets": ["每月完成审批。"],
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=5,
                            speaker="张三（被访谈人）",
                            quote="每月完成审批。",
                        )
                    ],
                }
            )
        ]
    ).model_dump_json()
    calls = 0
    warnings: list[str] = []

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return _FakeCompletionStream(response)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm([objective], transcript, warning_callback=warnings.append)

    assert calls == 3
    result = analysis.results[0]
    assert result.conclusion_status is None
    assert result.is_insufficient_evidence is True
    assert result.current_control_activities == "每月完成审批"
    assert result.control_frequency == ""
    assert result.updated_status == ""
    assert result.is_deficiency is False
    assert result.validation_warning == ""
    assert len(result.evidence) == 1
    assert result.source_quote_snippets == ["每月完成审批。"]
    assert len(warnings) == 1
    assert "已降级为待判断" in warnings[0]
    assert warnings[0].endswith("1")


def test_undecided_objective_with_complete_facts_stays_pending_after_repair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="检查审批记录",
        worksheet_row=2,
    )
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] 张三（被访谈人）: 每周抽检一次，检查表留档。"
    )
    response = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "current_control_activities": "每周抽检并留档检查表",
                    "control_frequency": "每周",
                    "is_insufficient_evidence": True,
                    "source_quote_snippets": ["每周抽检一次，检查表留档。"],
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=5,
                            speaker="张三（被访谈人）",
                            quote="每周抽检一次，检查表留档。",
                        )
                    ],
                }
            )
        ]
    ).model_dump_json()
    calls = 0
    warnings: list[str] = []

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return _FakeCompletionStream(response)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm([objective], transcript, warning_callback=warnings.append)

    assert calls == 3
    result = analysis.results[0]
    assert result.conclusion_status is None
    assert result.is_insufficient_evidence is True
    assert result.current_control_activities == "每周抽检并留档检查表"
    assert result.control_frequency == "每周"
    assert result.validation_warning == ""
    assert len(result.evidence) == 1
    assert any("待定性" in message for message in warnings)


def test_history_only_analysis_does_not_create_classification_without_recording(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="检查审批记录",
        worksheet_row=2,
    )
    response = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "historical_status": "合规",
                    "updated_status": "缺陷",
                    "change_type": "新增缺陷",
                    "current_control_activities": "每月完成审批",
                    "is_deficiency": True,
                }
            )
        ]
    ).model_dump_json()
    calls = 0
    warnings: list[str] = []

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return _FakeCompletionStream(response)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm(
        [objective],
        "",
        historical_rcm="历史底稿内容",
        warning_callback=warnings.append,
    )

    result = analysis.results[0]
    assert calls == 3
    assert result.historical_status == "合规"
    assert result.updated_status == ""
    assert result.change_type == ""
    assert result.current_control_activities == ""
    assert result.is_deficiency is False
    assert result.evidence == []
    assert warnings


def test_openai_analysis_keeps_structured_outputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-test")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    captured: dict[str, object] = {}
    expected = RCMRootAnalysis(
        results=[_result("1").model_copy(update={"control_objective": "1"})]
    )

    def parse_completion(**kwargs: object) -> object:
        captured.update(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(parsed=expected))]
        )

    def fake_openai(**kwargs: str) -> object:
        captured["client"] = kwargs
        return SimpleNamespace(
            beta=SimpleNamespace(
                chat=SimpleNamespace(
                    completions=SimpleNamespace(parse=parse_completion)
                )
            )
        )

    monkeypatch.setattr(llm_analyzer, "OpenAI", fake_openai)
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]

    analysis = analyze_rcm(objectives, "访谈逐字稿")

    assert analysis == expected
    assert captured["client"] == {
        "api_key": "test-openai-key",
        "timeout": 300,
        "max_retries": 0,
    }
    assert captured["model"] == "gpt-4o-test"
    assert captured["response_format"] is RCMRootAnalysis


def test_qwen_requires_dashscope_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)

    with pytest.raises(LLMConfigurationError, match="DASHSCOPE_API_KEY is not set"):
        analyze_rcm([], "访谈逐字稿")


def test_qwen_analysis_timeout_returns_actionable_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.delenv("LLM_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("LLM_TIMEOUT_ESCALATION", raising=False)
    monkeypatch.delenv("LLM_TIMEOUT_RETRY_ATTEMPTS", raising=False)
    client_timeouts: list[object] = []

    def fail_request(**kwargs: object) -> object:
        raise APITimeoutError(request=httpx.Request("POST", "https://example.test"))

    def fake_openai(**kwargs: object) -> object:
        client_timeouts.append(kwargs.get("timeout"))
        return SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=fail_request)
            )
        )

    monkeypatch.setattr(llm_analyzer, "OpenAI", fake_openai)
    objective = RCMObjective(
        objective_no="1",
        control_objective="1",
        key_procedure="",
        worksheet_row=2,
    )

    with pytest.raises(LLMAnalysisError, match="450 秒") as exc_info:
        analyze_rcm([objective], "访谈逐字稿")

    assert client_timeouts == [300, 450]
    assert "已无法继续拆分" in str(exc_info.value)
    assert "复用缓存" in str(exc_info.value)


def test_qwen_analysis_disables_thinking_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.delenv("QWEN_ENABLE_THINKING", raising=False)
    captured: dict[str, object] = {}
    response_body = RCMRootAnalysis(results=[_result("1")]).model_dump_json()

    def create_completion(**kwargs: object) -> object:
        captured.update(kwargs)
        return _FakeCompletionStream(response_body)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analyze_rcm([_objective("1")], "一段短访谈")

    assert captured["extra_body"] == {"enable_thinking": False}


def test_qwen_thinking_can_be_enabled_by_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("QWEN_ENABLE_THINKING", "1")
    captured: dict[str, object] = {}
    response_body = RCMRootAnalysis(results=[_result("1")]).model_dump_json()

    def create_completion(**kwargs: object) -> object:
        captured.update(kwargs)
        return _FakeCompletionStream(response_body)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analyze_rcm([_objective("1")], "一段短访谈")

    assert captured["extra_body"] == {"enable_thinking": True}


def test_qwen_analysis_retries_transient_connection_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    calls = 0
    delays: list[int] = []
    response_body = RCMRootAnalysis(results=[_result("1")]).model_dump_json()
    request = httpx.Request("POST", "https://example.test")

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise APIConnectionError(request=request)
        return _FakeCompletionStream(response_body)

    monkeypatch.setattr(llm_analyzer, "time", SimpleNamespace(sleep=delays.append))
    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )
    objective = RCMObjective(
        objective_no="1",
        control_objective="1",
        key_procedure="",
        worksheet_row=2,
    )

    analysis = analyze_rcm([objective], "访谈逐字稿")

    assert analysis.results[0].objective_no == "1"
    assert calls == 2
    assert delays == [1]


def test_qwen_connection_failure_stops_after_bounded_retries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    calls = 0
    delays: list[int] = []
    request = httpx.Request("POST", "https://example.test")

    def fail_request(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        raise APIConnectionError(request=request)

    monkeypatch.setattr(llm_analyzer, "time", SimpleNamespace(sleep=delays.append))
    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=fail_request)
            )
        ),
    )
    objective = RCMObjective(
        objective_no="1",
        control_objective="1",
        key_procedure="",
        worksheet_row=2,
    )

    with pytest.raises(LLMAnalysisError, match="could not connect after 3 attempts"):
        analyze_rcm([objective], "访谈逐字稿")

    assert calls == 3
    assert delays == [1, 2]


def test_long_transcript_is_split_and_partial_findings_are_merged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "TRANSCRIPT_CHUNK_MAX_CHARS", 70)
    monkeypatch.setattr(llm_analyzer, "TRANSCRIPT_CHUNK_OVERLAP_LINES", 0)
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="检查审批记录",
        worksheet_row=2,
    )
    transcript = (
        "[source_id=s1; file=a.wav] [00:00:00-00:00:01] A: 第一段访谈证据"
        "\n[source_id=s2; file=b.wav] [00:00:02-00:00:03] B: 第二段访谈证据"
    )
    calls: list[str] = []
    responses = [
        RCMRootAnalysis(
            results=[
                _result("1").model_copy(
                    update={
                        "current_control_activities": "第一段描述的审批流程",
                        "control_frequency": "每月",
                        "walkthrough_document": "第一段流程摘要",
                        "deficiency": "无",
                        "evidence": [
                            EvidenceReference(
                                source_id="s1",
                                source_name="a.wav",
                                start=0,
                                end=1,
                                quote="第一段访谈证据",
                            )
                        ],
                    }
                )
            ]
        ),
        RCMRootAnalysis(
            results=[
                _result("1").model_copy(
                    update={
                        "current_control_activities": "第二段描述的审批流程",
                        "walkthrough_document": "第二段流程摘要",
                        "control_gap": "第二段显示审批未完整执行",
                        "deficiency": "审批未完整执行",
                        "is_deficiency": True,
                        "reference": "00:00:02-00:00:03",
                        "evidence": [
                            EvidenceReference(
                                source_id="s2",
                                source_name="b.wav",
                                start=2,
                                end=3,
                                quote="第二段访谈证据",
                            )
                        ],
                    }
                )
            ]
        ),
    ]

    def create_completion(**kwargs: object) -> object:
        content = kwargs["messages"][1]["content"]
        calls.append(content)
        response = responses[0] if "s1" in content else responses[1]
        return _FakeCompletionStream(response.model_dump_json())

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm([objective], transcript)

    assert len(calls) == 2
    assert {(("s1" in call), ("s2" in call)) for call in calls} == {
        (True, False),
        (False, True),
    }
    assert analysis.results[0].current_control_activities == (
        "第一段描述的审批流程\n第二段描述的审批流程"
    )
    assert analysis.results[0].walkthrough_document == "第一段流程摘要\n第二段流程摘要"
    assert analysis.results[0].is_deficiency is True
    assert analysis.results[0].deficiency == "审批未完整执行"
    assert analysis.results[0].evidence == [
        EvidenceReference(
            source_id="s1",
            source_name="a.wav",
            start=0,
            end=1,
            speaker="A",
            quote="第一段访谈证据",
        ),
        EvidenceReference(
            source_id="s2",
            source_name="b.wav",
            start=2,
            end=3,
            speaker="B",
            quote="第二段访谈证据",
        ),
    ]


def test_single_oversized_transcript_line_is_split_without_losing_source_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_analyzer, "TRANSCRIPT_CHUNK_MAX_CHARS", 100)
    line = (
        "[source_id=s1; file=a.wav] [00:00:00-00:00:05] A: "
        + ("访谈内容" * 40)
    )

    chunks = llm_analyzer._split_transcript(line)

    assert len(chunks) > 1
    assert all(len(chunk) <= 100 for chunk in chunks)
    assert all("[source_id=s1; file=a.wav]" in chunk for chunk in chunks)
    assert "".join(
        chunk.removeprefix("[source_id=s1; file=a.wav] [00:00:00-00:00:05] A: ")
        for chunk in chunks
    ) == "访谈内容" * 40


def test_short_interview_is_analyzed_as_a_single_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RCM_CHUNK_MAX_CHARS", raising=False)
    lines = [
        f"[source_id=s1; file=a.wav] "
        f"[00:{start // 60:02d}:{start % 60:02d}-00:{(start + 5) // 60:02d}:"
        f"{(start + 5) % 60:02d}] 张三（被访谈人）: "
        "采购申请由部门经理提交，财务审核预算后交采购部执行，相关单据在系统中留存，"
        "每月由内控抽查并记录在检查表里。"
        for start in range(0, 420, 5)
    ]
    transcript = "\n".join(lines)
    assert len(transcript) > 7000

    chunks = llm_analyzer._split_transcript(transcript)

    assert len(chunks) == 1


def test_chunk_size_can_be_overridden_by_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RCM_CHUNK_MAX_CHARS", "400")
    lines = [
        f"[source_id=s1; file=a.wav] [00:00:{index:02d}-00:00:{index + 1:02d}] "
        "张三（被访谈人）: 采购申请由部门经理提交，财务审核预算后执行。"
        for index in range(30)
    ]

    chunks = llm_analyzer._split_transcript("\n".join(lines))

    assert len(chunks) > 1
    assert all(len(chunk) <= 400 for chunk in chunks)


def test_many_objectives_are_split_into_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("RCM_OBJECTIVES_PER_REQUEST", "2")
    objectives = [
        RCMObjective(
            objective_no=str(index),
            control_objective=f"目标 {index}",
            key_procedure="",
            worksheet_row=index + 1,
        )
        for index in range(5)
    ]
    request_batches: list[list[str]] = []

    def create_completion(**kwargs: object) -> object:
        content = kwargs["messages"][1]["content"]
        identifiers = [
            objective.objective_no
            for objective in objectives
            if f'"objective_no": "{objective.objective_no}"' in content
        ]
        request_batches.append(identifiers)
        response_body = RCMRootAnalysis(
            results=[_result(identifier) for identifier in identifiers]
        ).model_dump_json()
        return _FakeCompletionStream(response_body)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm(objectives, "一段短访谈")

    assert sorted(request_batches) == [["0", "1"], ["2", "3"], ["4"]]
    assert [result.objective_no for result in analysis.results] == [
        objective.objective_no for objective in objectives
    ]


def test_objectives_are_diagnosed_one_category_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="外包商准入审查",
            key_procedure="外包商选择及评估",
            worksheet_row=2,
            category="外包商选择及评估",
        ),
        RCMObjective(
            objective_no="2",
            control_objective="外包商选择须经审批",
            key_procedure="外包商选择及评估",
            worksheet_row=3,
            category="外包商选择及评估",
        ),
        RCMObjective(
            objective_no="3",
            control_objective="定期复核外包商表现",
            key_procedure="外包商定期表现评估",
            worksheet_row=4,
            category="外包商定期表现评估",
        ),
    ]
    request_batches: list[list[str]] = []

    def create_completion(**kwargs: object) -> object:
        content = kwargs["messages"][1]["content"]
        identifiers = [
            objective.objective_no
            for objective in objectives
            if f'"objective_no": "{objective.objective_no}"' in content
        ]
        request_batches.append(identifiers)
        return _FakeCompletionStream(
            RCMRootAnalysis(
                results=[_result(identifier) for identifier in identifiers]
            ).model_dump_json()
        )

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    progress: list[tuple[int, str]] = []
    analysis = analyze_rcm(
        objectives,
        "一段短访谈",
        lambda percent, message: progress.append((percent, message)),
    )

    assert request_batches == [["1", "2"], ["3"]]
    assert [result.objective_no for result in analysis.results] == ["1", "2", "3"]
    assert any("1/2" in message and "外包商选择及评估" in message for _, message in progress)
    assert any("2/2" in message and "外包商定期表现评估" in message for _, message in progress)


def test_category_diagnosis_logs_elapsed_time_per_group(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="外包商准入审查",
            key_procedure="外包商选择及评估",
            worksheet_row=2,
            category="外包商选择及评估",
        ),
        RCMObjective(
            objective_no="2",
            control_objective="定期复核外包商表现",
            key_procedure="外包商定期表现评估",
            worksheet_row=3,
            category="外包商定期表现评估",
        ),
    ]

    def create_completion(**kwargs: object) -> object:
        content = kwargs["messages"][1]["content"]
        identifiers = [
            objective.objective_no
            for objective in objectives
            if f'"objective_no": "{objective.objective_no}"' in content
        ]
        return _FakeCompletionStream(
            RCMRootAnalysis(
                results=[_result(identifier) for identifier in identifiers]
            ).model_dump_json()
        )

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    with caplog.at_level("INFO", logger="backend.llm_analyzer"):
        analyze_rcm(objectives, "一段短访谈")

    messages = [record.getMessage() for record in caplog.records]
    finished = [message for message in messages if "category diagnosis finished" in message]
    assert len(finished) == 2
    assert all("elapsed=" in message for message in finished)
    assert any("category diagnosis completed" in message for message in messages)


def test_streaming_response_is_aborted_at_the_total_time_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "_llm_timeout_seconds", lambda: 0.1)
    monkeypatch.setattr(llm_analyzer, "time", SimpleNamespace(sleep=lambda _: None))
    calls = 0

    class SlowStream:
        def __init__(self) -> None:
            self.closed = False

        def __enter__(self) -> "SlowStream":
            return self

        def __exit__(self, *args: object) -> bool:
            self.closed = True
            return False

        def close(self) -> None:
            self.closed = True

        def __iter__(self):
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content='{"results": ['))]
            )
            stall_until = monotonic() + 0.4
            while monotonic() < stall_until:
                sleep(0.01)
            yield SimpleNamespace(
                choices=[SimpleNamespace(delta=SimpleNamespace(content="]}"))]
            )

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        return SlowStream()

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    with pytest.raises(LLMAnalysisError, match="总时长上限"):
        analyze_rcm([_objective("1")], "一段短访谈")

    # An unsplittable batch is tried once at the base timeout and once more at the
    # escalated timeout before the objective is marked as failed.
    assert calls == 2


def _timed_out_transcript() -> str:
    return "\n".join(
        f"[source_id=rec-1; file=interview.wav] "
        f"[00:00:0{index}-00:00:0{index + 1}] 张三（被访谈人）: {text}"
        for index, text in enumerate(
            [
                "采购申请由经理审批。",
                "供应商准入由财务复核。",
                "发货前复核客户信用。",
                "应收账款每月对账。",
            ],
            start=1,
        )
    )


def _evidence_row(objective: RCMObjective, start: int, quote: str) -> RCMRowAnalysis:
    return RCMRowAnalysis(
        objective_no=objective.objective_no,
        control_objective=objective.control_objective,
        conclusion_status="effective",
        is_ai_inferred=True,
        current_control_activities=quote,
        control_frequency="每月",
        walkthrough_document="访谈描述相关控制",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
        source_quote_snippets=[quote],
        evidence=[
            EvidenceReference(
                source_id="rec-1",
                source_name="interview.wav",
                start=start,
                end=start + 1,
                speaker="张三",
                quote=quote,
            )
        ],
    )


def test_timed_out_batch_is_split_and_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setenv("RCM_OBJECTIVES_PER_REQUEST", "4")
    objectives = [
        RCMObjective(
            objective_no=str(index),
            control_objective=f"目标 {index}",
            key_procedure="",
            worksheet_row=index + 1,
        )
        for index in range(1, 5)
    ]
    quotes = [
        "采购申请由经理审批。",
        "供应商准入由财务复核。",
        "发货前复核客户信用。",
        "应收账款每月对账。",
    ]
    batches: list[list[str]] = []

    def fake_batch(
        batch: list[RCMObjective],
        transcript: str,
        historical_rcm: str | None = None,
        progress_callback: object = None,
        warning_callback: object = None,
        semantic_summary: object = None,
        **kwargs: object,
    ) -> RCMRootAnalysis:
        identifiers = [objective.objective_no for objective in batch]
        batches.append(identifiers)
        if len(batch) > 2:
            raise llm_analyzer._BatchTimeoutError(
                "qwen 分析响应超过 180 秒总时长上限。"
            )
        return RCMRootAnalysis(
            results=[
                _evidence_row(
                    objective,
                    int(objective.objective_no),
                    quotes[int(objective.objective_no) - 1],
                )
                for objective in batch
            ]
        )

    monkeypatch.setattr(llm_analyzer, "_analyze_rcm_batch", fake_batch)

    analysis = analyze_rcm(objectives, _timed_out_transcript())

    assert batches == [["1", "2", "3", "4"], ["1", "2"], ["3", "4"]]
    assert [result.objective_no for result in analysis.results] == [
        "1",
        "2",
        "3",
        "4",
    ]
    assert all(result.current_control_activities for result in analysis.results)


def test_single_failed_batch_does_not_abort_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "TRANSCRIPT_CHUNK_MAX_CHARS", 80)
    objectives = [
        RCMObjective(
            objective_no=str(index),
            control_objective=f"目标 {index}",
            key_procedure="",
            worksheet_row=index + 1,
        )
        for index in range(1, 3)
    ]
    transcript = _timed_out_transcript()
    warnings: list[str] = []

    def fake_batch(
        batch: list[RCMObjective],
        chunk: str,
        historical_rcm: str | None = None,
        progress_callback: object = None,
        warning_callback: object = None,
        semantic_summary: object = None,
        **kwargs: object,
    ) -> RCMRootAnalysis:
        if "应收账款每月对账" in chunk:
            raise llm_analyzer.LLMAnalysisError("qwen 服务暂时不可用。")
        return RCMRootAnalysis(
            results=[
                _evidence_row(
                    objective,
                    int(objective.objective_no),
                    "采购申请由经理审批。",
                )
                for objective in batch
            ]
        )

    monkeypatch.setattr(llm_analyzer, "_analyze_rcm_batch", fake_batch)

    analysis = analyze_rcm(objectives, transcript, warning_callback=warnings.append)

    # At least one chunk succeeded, so the run completes and explicitly reports
    # the chunks it could not finish instead of failing wholesale.
    assert len(analysis.results) == 2
    assert any("个分析批次未完成" in warning for warning in warnings)


def test_failed_category_group_keeps_results_from_other_groups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="采购审批",
            key_procedure="采购",
            worksheet_row=2,
            category="采购",
        ),
        RCMObjective(
            objective_no="2",
            control_objective="发货复核",
            key_procedure="销售",
            worksheet_row=3,
            category="销售",
        ),
    ]
    transcript = _timed_out_transcript()
    warnings: list[str] = []

    def fake_batch(
        batch: list[RCMObjective],
        chunk: str,
        historical_rcm: str | None = None,
        progress_callback: object = None,
        warning_callback: object = None,
        semantic_summary: object = None,
        **kwargs: object,
    ) -> RCMRootAnalysis:
        if batch[0].category == "采购":
            raise llm_analyzer.LLMAnalysisError("采购大类分析失败。")
        return RCMRootAnalysis(
            results=[
                _evidence_row(
                    objective, 3, "发货前复核客户信用。"
                )
                for objective in batch
            ]
        )

    monkeypatch.setattr(llm_analyzer, "_analyze_rcm_batch", fake_batch)

    analysis = analyze_rcm(objectives, transcript, warning_callback=warnings.append)

    by_id = {result.objective_no: result for result in analysis.results}
    assert by_id["2"].current_control_activities == "发货前复核客户信用。"
    assert by_id["1"].current_control_activities == ""
    assert "采购" in by_id["1"].validation_warning
    assert any("个大类未完成诊断" in warning for warning in warnings)


def test_failed_batch_marks_its_objectives_with_a_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objectives = [
        RCMObjective(
            objective_no=str(index),
            control_objective=f"目标 {index}",
            key_procedure="",
            worksheet_row=index + 1,
        )
        for index in range(1, 9)
    ]
    warnings: list[str] = []
    quotes = {
        "1": "采购申请由经理审批。",
        "2": "供应商准入由财务复核。",
        "3": "发货前复核客户信用。",
        "4": "应收账款每月对账。",
    }

    def fake_batch(
        batch: list[RCMObjective],
        chunk: str,
        historical_rcm: str | None = None,
        progress_callback: object = None,
        warning_callback: object = None,
        semantic_summary: object = None,
        **kwargs: object,
    ) -> RCMRootAnalysis:
        if int(batch[0].objective_no) > 4:
            raise llm_analyzer.LLMAnalysisError("qwen 响应超过 180 秒总时长上限。")
        return RCMRootAnalysis(
            results=[
                _evidence_row(
                    objective,
                    int(objective.objective_no),
                    quotes[objective.objective_no],
                )
                for objective in batch
            ]
        )

    monkeypatch.setattr(llm_analyzer, "_analyze_rcm_batch", fake_batch)

    analysis = analyze_rcm(objectives, _timed_out_transcript(), warning_callback=warnings.append)

    by_id = {result.objective_no: result for result in analysis.results}
    assert by_id["1"].current_control_activities == "采购申请由经理审批。"
    assert by_id["5"].current_control_activities == ""
    assert "未完成" in by_id["5"].validation_warning
    assert "复用缓存" in by_id["5"].validation_warning
    assert any("个分析批次未完成" in warning for warning in warnings)


def test_rcm_batches_run_concurrently(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.delenv("RCM_ANALYSIS_CONCURRENCY", raising=False)
    monkeypatch.setattr(llm_analyzer, "RCM_ANALYSIS_CONCURRENCY", 2)
    objectives = [
        RCMObjective(
            objective_no=str(index),
            control_objective=f"目标 {index}",
            key_procedure="",
            worksheet_row=index + 1,
        )
        for index in range(
            llm_analyzer.OBJECTIVES_PER_ANALYSIS_REQUEST * 2
        )
    ]
    barrier = threading.Barrier(2)

    def create_completion(**kwargs: object) -> object:
        content = kwargs["messages"][1]["content"]
        identifiers = [
            objective.objective_no
            for objective in objectives
            if f'"objective_no": "{objective.objective_no}"' in content
        ]
        try:
            barrier.wait(timeout=5)
        except threading.BrokenBarrierError as exc:
            raise AssertionError("RCM analysis batches did not run concurrently") from exc
        response_body = RCMRootAnalysis(
            results=[_result(identifier) for identifier in identifiers]
        ).model_dump_json()
        return _FakeCompletionStream(response_body)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm(objectives, "一段短访谈")

    assert [result.objective_no for result in analysis.results] == [
        objective.objective_no for objective in objectives
    ]


def test_analysis_concurrency_reads_env_and_falls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RCM_ANALYSIS_CONCURRENCY", raising=False)
    assert llm_analyzer._analysis_concurrency() == llm_analyzer.RCM_ANALYSIS_CONCURRENCY

    monkeypatch.setenv("RCM_ANALYSIS_CONCURRENCY", "7")
    assert llm_analyzer._analysis_concurrency() == 7

    monkeypatch.setenv("RCM_ANALYSIS_CONCURRENCY", "0")
    assert llm_analyzer._analysis_concurrency() == llm_analyzer.RCM_ANALYSIS_CONCURRENCY

    monkeypatch.setenv("RCM_ANALYSIS_CONCURRENCY", "abc")
    assert llm_analyzer._analysis_concurrency() == llm_analyzer.RCM_ANALYSIS_CONCURRENCY


def test_summary_concurrency_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RCM_SEMANTIC_SUMMARY_CONCURRENCY", raising=False)
    assert (
        llm_analyzer._summary_concurrency()
        == llm_analyzer.RCM_SEMANTIC_SUMMARY_CONCURRENCY
    )

    monkeypatch.setenv("RCM_SEMANTIC_SUMMARY_CONCURRENCY", "9")
    assert llm_analyzer._summary_concurrency() == 9

    monkeypatch.setenv("RCM_SEMANTIC_SUMMARY_CONCURRENCY", "0")
    assert (
        llm_analyzer._summary_concurrency()
        == llm_analyzer.RCM_SEMANTIC_SUMMARY_CONCURRENCY
    )


def test_qwen_rejects_invalid_json_analysis(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: _FakeCompletionStream('{"bad":true}')
                )
            )
        ),
    )
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]

    with pytest.raises(LLMAnalysisError, match="does not match the required analysis schema"):
        analyze_rcm(objectives, "访谈逐字稿")


def test_qwen_retries_once_when_analysis_json_is_malformed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    valid = RCMRootAnalysis(results=[_result("1")]).model_dump_json()
    calls = {"count": 0}

    def create(**kwargs: object) -> object:
        calls["count"] += 1
        return _FakeCompletionStream('{"bad":true}' if calls["count"] == 1 else valid)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create)
            )
        ),
    )
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]

    analysis = analyze_rcm(objectives, "访谈逐字稿")

    # The first malformed response is retried rather than failing the whole batch.
    assert calls["count"] == 2
    assert [result.objective_no for result in analysis.results] == ["1"]


@pytest.mark.parametrize(
    ("status_code", "expected_message"),
    [
        (401, "rejected the API key"),
        (403, "denied access"),
        (404, "endpoint or model"),
        (429, "quota"),
        (503, "temporarily unavailable"),
    ],
)
def test_qwen_http_errors_return_safe_actionable_messages(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
    expected_message: str,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer.time, "sleep", lambda _: None)
    response = httpx.Response(
        status_code,
        request=httpx.Request("POST", "https://dashscope.example/v1/chat/completions"),
        json={"error": {"message": "sensitive upstream response"}},
    )

    def fail_request(**kwargs: object) -> object:
        raise APIStatusError(
            "upstream error",
            response=response,
            body={"error": {"message": "sensitive upstream response"}},
        )

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=fail_request)
            )
        ),
    )
    objectives = [
        RCMObjective(
            objective_no="1",
            control_objective="1",
            key_procedure="",
            worksheet_row=2,
        )
    ]

    with pytest.raises(LLMAnalysisError, match=expected_message) as exc_info:
        analyze_rcm(objectives, "访谈逐字稿")

    assert "sensitive upstream response" not in str(exc_info.value)


def test_qwen_retries_temporary_http_unavailability(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer.time, "sleep", lambda _: None)
    calls = 0
    response_body = RCMRootAnalysis(results=[_result("1")]).model_dump_json()
    unavailable = APIStatusError(
        "temporarily unavailable",
        response=httpx.Response(
            503,
            request=httpx.Request(
                "POST",
                "https://dashscope.example/v1/chat/completions",
            ),
        ),
        body={"error": {"message": "temporarily unavailable"}},
    )

    def create_completion(**kwargs: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise unavailable
        return _FakeCompletionStream(response_body)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm([_objective("1")], "访谈逐字稿")

    assert calls == 2
    assert analysis.results[0].objective_no == "1"
    assert "retryable HTTP 503" in caplog.text


def test_rejects_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "unknown")

    with pytest.raises(LLMConfigurationError, match="AUDIT_LLM_PROVIDER"):
        _client_settings()


def _objective(identifier: str) -> RCMObjective:
    return RCMObjective(
        objective_no=identifier,
        control_objective=f"控制目标 {identifier}",
        key_procedure="",
        worksheet_row=2,
    )


def test_build_analysis_prompt_uses_first_pass_mode_without_history() -> None:
    prompt = _build_analysis_prompt([_objective("1")], "访谈逐字稿", None)

    assert "常规首次归类" in prompt
    assert "<rcm_objectives>" in prompt
    assert "<interview_transcript>" in prompt
    assert "<historical_rcm>" not in prompt
    assert "【诊断与自主推断规则】" in prompt
    assert "is_ai_inferred 必须为 true" in prompt
    assert "is_insufficient_evidence=true" in prompt
    assert "只涉及其中一个" in prompt
    assert "source_quote_snippets=[]" in prompt
    assert "完全未提及" in prompt
    assert "摘要仅辅助理解，不是证据。" in prompt
    assert "未指定角色不得仅凭发言次数或说话人编号猜测身份" in prompt


def test_build_analysis_prompt_respects_user_assigned_speaker_roles() -> None:
    transcript = (
        "[source_id=r1; file=interview.wav] [00:00:01-00:00:02] 李审计（访谈人）: 请说明复核流程。\n"
        "[source_id=r1; file=interview.wav] [00:00:03-00:00:04] 王经理（被访谈人）: 我每月复核对账单。"
    )

    prompt = _build_analysis_prompt([_objective("1")], transcript, None)

    assert "李审计（访谈人）" in prompt
    assert "王经理（被访谈人）" in prompt
    assert "该角色由审计人员指定，必须遵循" in prompt
    assert "evidence.speaker 请使用逐字稿中的完整原始说话人标签" in prompt


def test_build_analysis_prompt_uses_incremental_mode_with_history_and_transcript() -> None:
    prompt = _build_analysis_prompt(
        [_objective("1")],
        "访谈逐字稿",
        '{"tables":[{"sheet":"RCM","rows":[]}]}',
    )

    assert "增量更新与重新归类" in prompt
    assert "不得把历史结论当作新访谈证据" in prompt
    assert "控制活动与控制频率都涉及才判定有效或缺陷" in prompt
    assert "不要求受访者直接承认失败" in prompt
    assert "<historical_rcm>" in prompt
    assert "<interview_transcript>" in prompt


def test_build_analysis_prompt_uses_review_mode_with_history_only() -> None:
    prompt = _build_analysis_prompt(
        [_objective("1")],
        "",
        '{"tables":[{"sheet":"RCM","rows":[]}]}',
    )

    assert "不得对任何 RCM 控制目标作出风险归类或复核结论" in prompt
    assert "不得把历史记录当作本轮录音证据" in prompt
    assert "<historical_rcm>" in prompt


def test_merge_preserves_evidence_based_autonomous_diagnosis_without_frequency() -> None:
    objective = _objective("1")
    transcript_evidence = EvidenceReference(
        source_id="recording-1",
        start=1,
        end=5,
        speaker="A",
        quote="付款未經主管審批",
    )
    partial = _result("1").model_copy(
        update={
            "control_objective": objective.control_objective,
            "conclusion_status": "deficient",
            "is_ai_inferred": True,
            "source_quote_snippets": ["付款未經主管審批"],
            "defects_identified": "付款未經主管審批，存在授權控制漏洞。",
            "is_deficiency": True,
            "deficiency": "付款未經主管審批，存在授權控制漏洞。",
            "evidence": [transcript_evidence],
        }
    )

    merged = _merge_analysis_rows(objective, [partial])

    assert merged.control_frequency == ""
    assert merged.conclusion_status == "deficient"
    assert merged.is_ai_inferred is True
    assert merged.is_deficiency is True
    assert merged.defects_identified == "付款未經主管審批，存在授權控制漏洞。"


def test_analysis_prompt_uses_summary_as_context_but_keeps_original_transcript() -> None:
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批"
    )
    summary = InterviewSemanticSummary(
        facts=[
            InterviewFact(
                summary="受访者表示每月完成审批。",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        source_name="interview.wav",
                        start=1,
                        end=5,
                        speaker="A",
                        quote="每月完成审批",
                    )
                ],
            )
        ]
    )

    prompt = _build_analysis_prompt(
        [_objective("1")],
        transcript,
        None,
        summary,
    )

    assert "<interview_semantic_summary>" in prompt
    assert "受访者表示每月完成审批" in prompt
    assert "不得把整理摘要当作审计证据" in prompt
    assert transcript in prompt


def test_validates_diagnosis_branches_and_quote_snippets() -> None:
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="检查审批记录",
        worksheet_row=2,
    )
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每笔付款均由主管事前审批"
    )
    evidence = EvidenceReference(
        source_id="recording-1",
        source_name="interview.wav",
        start=1,
        end=5,
        speaker="A",
        quote="每笔付款均由主管事前审批",
    )

    effective = RCMRowAnalysis(
        objective_no="1",
        rcm_id="1",
        control_objective="审批控制",
        conclusion_status="effective",
        is_ai_inferred=False,
        source_quote_snippets=["每笔付款均由主管事前审批"],
        current_control_activities="主管事前审批每笔付款",
        control_frequency="每笔",
        walkthrough_document="付款前由主管审批",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="00:00:01-00:00:05",
        evidence=[evidence],
    )
    deficient = RCMRowAnalysis(
        objective_no="1",
        rcm_id="1",
        control_objective="审批控制",
        conclusion_status="deficient",
        is_ai_inferred=True,
        source_quote_snippets=["每笔付款均由主管事前审批"],
        defects_identified="付款执行存在未经事前审批的情形。",
        current_control_activities="访谈事实被用于推断控制执行存在漏洞",
        control_frequency="每笔",
        walkthrough_document="结合访谈事实进行逻辑判断",
        control_gap="实际执行未能确保每笔付款事前审批",
        deficiency="付款执行存在未经事前审批的情形。",
        is_deficiency=True,
        reference="00:00:01-00:00:05",
        evidence=[evidence],
    )
    insufficient = RCMRowAnalysis(
        objective_no="1",
        rcm_id="1",
        control_objective="审批控制",
        is_insufficient_evidence=True,
        source_quote_snippets=["每笔付款均由主管事前审批"],
        current_control_activities="受访者仅概括提及审批",
        control_frequency="",
        walkthrough_document="",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="00:00:01-00:00:05",
        evidence=[evidence],
    )
    unmentioned = RCMRowAnalysis(
        objective_no="1",
        rcm_id="1",
        control_objective="审批控制",
        current_control_activities="",
        control_frequency="",
        walkthrough_document="",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
        evidence=[],
    )

    assert _validate_analysis(RCMRootAnalysis(results=[effective]), [objective], transcript).results[0].conclusion_status == "effective"
    validated_deficient = _validate_analysis(
        RCMRootAnalysis(results=[deficient]), [objective], transcript
    ).results[0]
    assert validated_deficient.is_deficiency is True
    assert validated_deficient.defects_identified == deficient.deficiency
    assert _validate_analysis(
        RCMRootAnalysis(results=[insufficient]), [objective], transcript
    ).results[0].conclusion_status is None
    assert _validate_analysis(
        RCMRootAnalysis(results=[unmentioned]), [objective], transcript
    ).results[0].source_quote_snippets == []


@pytest.mark.parametrize(
    ("raw_status", "expected_status"),
    [
        (0, "deficient"),
        (1, "effective"),
        (2, None),
        ("0", "deficient"),
        ("1", "effective"),
        ("2", None),
    ],
)
def test_rcm_response_parses_legacy_numeric_conclusion_status(
    raw_status: int | str,
    expected_status: str | None,
) -> None:
    payload = _result("1").model_dump(mode="json")
    payload.update(
        {
            "conclusion_status": raw_status,
            "source_quote_snippets": ["审批已完成"],
            "evidence": [
                {
                    "source_id": "recording-1",
                    "source_name": "interview.wav",
                    "start": 1,
                    "end": 5,
                    "speaker": "A",
                    "quote": "审批已完成",
                }
            ],
        }
    )
    if expected_status == "deficient":
        payload.update(
            {
                "defects_identified": "审批控制未执行。",
                "deficiency": "审批控制未执行。",
            }
        )

    parsed = RCMRootAnalysis.model_validate_json(
        llm_analyzer.json.dumps({"results": [payload]}, ensure_ascii=False)
    )
    result = parsed.results[0]

    assert result.conclusion_status == expected_status
    if raw_status in (2, "2"):
        # Legacy "2" means "cannot conclude"; with verified quotes it becomes
        # a pending assessment instead of silently discarding the evidence.
        assert result.is_insufficient_evidence is True
        assert result.source_quote_snippets == ["审批已完成"]
        assert result.evidence
    elif expected_status == "deficient":
        assert result.is_deficiency is True


def test_rcm_response_treats_unknown_status_as_insufficient_with_verified_quotes() -> None:
    payload = _result("1").model_dump(mode="json")
    payload.update(
        {
            "conclusion_status": "unknown",
            "is_ai_inferred": True,
            "is_deficiency": True,
            "defects_identified": "未经证实的缺陷",
            "source_quote_snippets": [],
            "evidence": [
                {
                    "source_id": "recording-1",
                    "source_name": "interview.wav",
                    "start": 1,
                    "end": 5,
                    "speaker": "A",
                    "quote": "审批情况不清楚",
                }
            ],
        }
    )

    parsed = RCMRootAnalysis.model_validate_json(
        llm_analyzer.json.dumps({"results": [payload]}, ensure_ascii=False)
    )
    result = _validate_analysis(
        parsed,
        [_objective("1")],
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 审批情况不清楚",
    ).results[0]

    assert result.conclusion_status is None
    assert result.is_insufficient_evidence is True
    assert result.is_ai_inferred is False
    assert result.is_deficiency is False
    assert result.defects_identified is None
    assert result.source_quote_snippets == ["审批情况不清楚"]


def test_insufficient_evidence_keeps_transcribed_facts_without_conclusion() -> None:
    payload = _result("1").model_dump(mode="json")
    payload.update(
        {
            "conclusion_status": None,
            "is_insufficient_evidence": True,
            "is_ai_inferred": False,
            "current_control_activities": "每半年对外包商进行一次抽检，结果在部门内部留存。",
            "control_frequency": "每半年",
            "source_quote_snippets": ["我们基本上是每半年抽几家看看"],
            "evidence": [
                {
                    "source_id": "recording-1",
                    "source_name": "interview.wav",
                    "start": 1,
                    "end": 5,
                    "speaker": "B",
                    "quote": "我们基本上是每半年抽几家看看",
                }
            ],
        }
    )

    parsed = RCMRootAnalysis.model_validate_json(
        llm_analyzer.json.dumps({"results": [payload]}, ensure_ascii=False)
    )
    result = _validate_analysis(
        parsed,
        [_objective("1")],
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] B: 我们基本上是每半年抽几家看看",
    ).results[0]

    assert result.is_insufficient_evidence is True
    assert result.conclusion_status is None
    assert result.current_control_activities == "每半年对外包商进行一次抽检，结果在部门内部留存。"
    assert result.control_frequency == "每半年"


def test_numeric_status_two_becomes_pending_without_dropping_extracted_facts() -> None:
    payload = _result("1").model_dump(mode="json")
    payload.update(
        {
            "conclusion_status": "2",
            "is_insufficient_evidence": False,
            "current_control_activities": "每半年对外包商进行抽检。",
            "control_frequency": "",
            "source_quote_snippets": ["我们每半年抽几家看看"],
            "evidence": [
                {
                    "source_id": "recording-1",
                    "source_name": "interview.wav",
                    "start": 1,
                    "end": 5,
                    "speaker": "B",
                    "quote": "我们每半年抽几家看看",
                }
            ],
        }
    )

    row = RCMRootAnalysis.model_validate_json(
        llm_analyzer.json.dumps({"results": [payload]}, ensure_ascii=False)
    ).results[0]

    assert row.conclusion_status is None
    assert row.is_insufficient_evidence is True
    assert row.current_control_activities == "每半年对外包商进行抽检。"


def test_pending_row_without_activity_or_frequency_falls_back_to_not_mentioned() -> None:
    analysis = RCMRootAnalysis(
        results=[
            _result("1").model_copy(
                update={
                    "is_insufficient_evidence": True,
                    "current_control_activities": "",
                    "control_frequency": "",
                    "source_quote_snippets": ["相關但含糊的訪談原話"],
                    "evidence": [
                        EvidenceReference(
                            source_id="recording-1",
                            start=1,
                            end=5,
                            quote="相關但含糊的訪談原話",
                        )
                    ],
                }
            )
        ]
    )

    row = _repair_diagnosis_contract(analysis).results[0]

    assert row.is_insufficient_evidence is False
    assert row.source_quote_snippets == []
    assert row.evidence == []


def test_qwen_analysis_continues_when_response_uses_legacy_numeric_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    objective = _objective("1")
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每笔付款均由主管事前审批"
    )
    result = _result("1").model_dump(mode="json")
    result.update(
        {
            "control_objective": objective.control_objective,
            "conclusion_status": 1,
            "source_quote_snippets": ["每笔付款均由主管事前审批"],
            "current_control_activities": "主管事前审批每笔付款",
            "control_frequency": "每笔",
            "walkthrough_document": "付款前由主管审批",
            "reference": "00:00:01-00:00:05",
            "evidence": [
                {
                    "source_id": "recording-1",
                    "source_name": "interview.wav",
                    "start": 1,
                    "end": 5,
                    "speaker": "A",
                    "quote": "每笔付款均由主管事前审批",
                }
            ],
        }
    )
    response = llm_analyzer.json.dumps({"results": [result]}, ensure_ascii=False)
    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **request: _FakeCompletionStream(response)
                )
            )
        ),
    )

    analysis = analyze_rcm([objective], transcript)

    assert analysis.results[0].conclusion_status == "effective"
    assert analysis.results[0].control_objective == objective.control_objective
    assert analysis.results[0].evidence[0].quote == "每笔付款均由主管事前审批"


def test_validation_uses_rcm_control_objective_instead_of_model_rewording() -> None:
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        key_procedure="检查审批记录",
        worksheet_row=2,
    )
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每笔付款均由主管事前审批"
    )
    result = RCMRowAnalysis(
        objective_no="1",
        control_objective="主管需要审批每笔付款",
        conclusion_status="effective",
        source_quote_snippets=["每笔付款均由主管事前审批"],
        current_control_activities="主管事前审批每笔付款",
        control_frequency="每笔",
        walkthrough_document="付款前由主管审批",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="00:00:01-00:00:05",
        evidence=[
            EvidenceReference(
                source_id="recording-1",
                source_name="interview.wav",
                start=1,
                end=5,
                speaker="A",
                quote="每笔付款均由主管事前审批",
            )
        ],
    )

    validated = _validate_analysis(
        RCMRootAnalysis(results=[result]),
        [objective],
        transcript,
    )

    assert validated.results[0].control_objective == objective.control_objective
    assert validated.results[0].conclusion_status == "effective"


def test_rejects_inconsistent_or_unverifiable_diagnosis_states() -> None:
    objective = RCMObjective(
        objective_no="1",
        control_objective="审批控制",
        worksheet_row=2,
    )
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每笔付款均由主管事前审批"
    )
    inconsistent_unmentioned = RCMRowAnalysis(
        objective_no="1",
        rcm_id="1",
        control_objective="审批控制",
        current_control_activities="主管审批付款",
        control_frequency="每笔",
        walkthrough_document="访谈描述了审批",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
        evidence=[],
    )

    with pytest.raises(LLMAnalysisError, match="without playable evidence"):
        _validate_analysis(
            RCMRootAnalysis(results=[inconsistent_unmentioned]),
            [objective],
            transcript,
        )

    invalid_snippet = RCMRowAnalysis(
        objective_no="1",
        rcm_id="1",
        control_objective="审批控制",
        conclusion_status="effective",
        source_quote_snippets=["每周均由主管审批"],
        current_control_activities="主管审批付款",
        control_frequency="每笔",
        walkthrough_document="访谈描述了审批",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
        evidence=[
            EvidenceReference(
                source_id="recording-1",
                start=1,
                end=5,
                speaker="A",
                quote="每笔付款均由主管事前审批",
            )
        ],
    )
    with pytest.raises(LLMAnalysisError, match="invalid RCM diagnosis state"):
        _validate_analysis(
            RCMRootAnalysis(results=[invalid_snippet]),
            [objective],
            transcript,
        )


def test_semantic_summary_discards_unverifiable_quote_without_failing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", _REAL_SUMMARIZER)
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批"
    )
    response = [
        {
            "fact": "受访者表示每月完成审批。",
            "evidence": {
                "source_id": "recording-1",
                "file_name": "interview.wav",
                "speaker": "A",
                "quote": "每周完成审批",
                "start_seconds": 1,
                "end_seconds": 5,
            },
        }
    ]
    calls = 0

    def create_completion(**request: object) -> object:
        nonlocal calls
        calls += 1
        return _FakeCompletionStream(
            llm_analyzer.json.dumps(response, ensure_ascii=False)
        )

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=create_completion
                )
            )
        ),
    )

    summary = llm_analyzer._summarize_transcript_chunk(transcript)

    assert calls == 1
    assert summary.facts == []


def test_semantic_summary_keeps_verified_facts_and_discards_invalid_quotes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", _REAL_SUMMARIZER)
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批"
    )
    response = [
        {
            "fact": "不可靠的整理内容。",
            "evidence": {
                "source_id": "recording-1",
                "file_name": "interview.wav",
                "speaker": "A",
                "quote": "每周完成审批",
                "start_seconds": 1,
                "end_seconds": 5,
            },
        },
        {
            "fact": "忠实整理：每月完成审批。",
            "evidence": {
                "source_id": "recording-1",
                "file_name": "interview.wav",
                "speaker": "A",
                "quote": "每月完成审批",
                "start_seconds": 1,
                "end_seconds": 5,
            },
        },
    ]
    requests: list[list[dict[str, str]]] = []

    def create_completion(**kwargs: object) -> object:
        requests.append(kwargs["messages"])
        return _FakeCompletionStream(
            llm_analyzer.json.dumps(response, ensure_ascii=False)
        )

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    summary = llm_analyzer._summarize_transcript_chunk(transcript)

    assert len(requests) == 1
    assert "source_id、时间范围、说话人标签都是只读原始数据" in requests[0][0]["content"]
    assert "逐字稿中的每个 source_id、时间范围和说话人标签" in requests[0][1]["content"]
    assert "不得改变否定、数字、责任主体、执行状态或事实关系" in requests[0][0]["content"]
    assert len(summary.facts) == 1
    assert summary.facts[0].summary == "忠实整理：每月完成审批。"
    assert summary.facts[0].evidence[0].quote == "每月完成审批"


def test_rcm_analysis_continues_with_original_transcript_when_summary_quotes_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", _REAL_SUMMARIZER)
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批"
    )
    invalid_summary = [
        {
            "fact": "每周完成审批。",
            "evidence": {
                "source_id": "recording-1",
                "file_name": "interview.wav",
                "speaker": "A",
                "quote": "每周完成审批",
                "start_seconds": 1,
                "end_seconds": 5,
            },
        }
    ]
    response_messages: list[list[dict[str, str]]] = []

    def create_completion(**kwargs: object) -> object:
        messages = kwargs["messages"]
        response_messages.append(messages)
        if len(response_messages) == 1:
            response = llm_analyzer.json.dumps(invalid_summary, ensure_ascii=False)
        else:
            response = RCMRootAnalysis(results=[_result("1")]).model_dump_json()
        return _FakeCompletionStream(response)

    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(create=create_completion)
            )
        ),
    )

    analysis = analyze_rcm([_objective("1")], transcript)

    assert len(response_messages) == 2
    analysis_prompt = response_messages[1][1]["content"]
    assert transcript in analysis_prompt
    assert "<interview_semantic_summary>" not in analysis_prompt
    assert analysis.results[0].objective_no == "1"


def test_semantic_summary_accepts_qwen_fact_list_and_timestamp_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", _REAL_SUMMARIZER)
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:01:29-00:01:31] A: 市场监督部门会来检查相关记录"
    )
    response = [
        {
            "fact": "受访者表示市场监督部门会检查相关记录。",
            "evidence": [
                {
                    "source_id": "recording-1",
                    "file_name": "interview.wav",
                    "speaker": "A",
                    "quote": "市场监督部门会来检查相关记录",
                    "start_time": "00:01:29",
                    "end_time": "00:01:31",
                }
            ],
        }
    ]
    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **request: _FakeCompletionStream(
                        llm_analyzer.json.dumps(response, ensure_ascii=False)
                    )
                )
            )
        ),
    )

    summary = llm_analyzer._summarize_transcript_chunk(transcript)

    assert len(summary.facts) == 1
    assert summary.facts[0].summary == "受访者表示市场监督部门会检查相关记录。"
    assert summary.facts[0].evidence[0].start == 89
    assert summary.facts[0].evidence[0].end == 91
    assert summary.facts[0].evidence[0].source_name == "interview.wav"


def test_semantic_summary_accepts_single_evidence_object_with_seconds_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", _REAL_SUMMARIZER)
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:11-00:00:20] A: 公司会保存每月对账记录"
    )
    response = [
        {
            "fact": "公司会保存每月对账记录。",
            "evidence": {
                "source_id": "recording-1",
                "file_name": "interview.wav",
                "speaker": "A",
                "quote": "公司会保存每月对账记录",
                "start_seconds": 11,
                "end_seconds": 20,
            },
        }
    ]
    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **request: _FakeCompletionStream(
                        llm_analyzer.json.dumps(response, ensure_ascii=False)
                    )
                )
            )
        ),
    )

    summary = llm_analyzer._summarize_transcript_chunk(transcript)

    assert len(summary.facts) == 1
    assert len(summary.facts[0].evidence) == 1
    assert summary.facts[0].evidence[0].start == 11
    assert summary.facts[0].evidence[0].end == 20


def test_semantic_summary_realigns_verified_quote_to_original_transcript_timing() -> None:
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:01:28-00:01:31] A: 市场监督部门会来检查相关记录。"
    )
    summary = InterviewSemanticSummary(
        facts=[
            InterviewFact(
                summary="市场监督部门会检查相关记录。",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        source_name="incorrect-name.wav",
                        start=85,
                        end=91,
                        speaker="Unknown",
                        quote="“市场监督部门会来检查相关记录”",
                    )
                ],
            )
        ]
    )

    canonical = llm_analyzer._canonicalize_semantic_evidence(summary, transcript)
    validated = llm_analyzer._validate_semantic_summary(canonical, transcript)
    evidence = validated.facts[0].evidence[0]

    assert evidence.source_name == "interview.wav"
    assert evidence.speaker == "A"
    assert evidence.start == 88
    assert evidence.end == 91
    assert evidence.quote == "市场监督部门会来检查相关记录。"


def test_semantic_summary_discards_quote_that_cannot_be_found_in_source() -> None:
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批"
    )
    summary = InterviewSemanticSummary(
        facts=[
            InterviewFact(
                summary="每月完成审批。",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        start=1,
                        end=5,
                        quote="每周完成审批",
                    )
                ],
            )
        ]
    )

    canonical_summary = llm_analyzer._canonicalize_semantic_evidence(
        summary,
        transcript,
    )

    assert canonical_summary.facts == []


def test_openai_compatible_summary_uses_normalizer_not_sdk_schema_parser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", _REAL_SUMMARIZER)
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:11-00:00:20] A: 公司会保存每月对账记录"
    )
    response_content = llm_analyzer.json.dumps(
        [
            {
                "fact": "公司会保存每月对账记录。",
                "evidence": {
                    "source_id": "recording-1",
                    "file_name": "interview.wav",
                    "speaker": "A",
                    "quote": "公司会保存每月对账记录",
                    "start_seconds": 11,
                    "end_seconds": 20,
                },
            }
        ],
        ensure_ascii=False,
    )
    monkeypatch.setattr(
        llm_analyzer,
        "OpenAI",
        lambda **kwargs: SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **request: SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                message=SimpleNamespace(content=response_content)
                            )
                        ]
                    )
                )
            )
        ),
    )

    summary = llm_analyzer._summarize_transcript_chunk(transcript)

    assert summary.facts[0].summary == "公司会保存每月对账记录。"
    assert summary.facts[0].evidence[0].start == 11


def test_semantic_summary_rejects_invalid_root_and_discards_invalid_timestamps() -> None:
    with pytest.raises(ValueError, match="JSON object with a facts array"):
        llm_analyzer._parse_semantic_summary('{"summary":"not a facts array"}')

    summary = llm_analyzer._parse_semantic_summary(
        llm_analyzer.json.dumps(
            [
                {
                    "fact": "事实",
                    "evidence": [
                        {
                            "source_id": "recording-1",
                            "quote": "原文",
                            "start_time": "not-a-time",
                            "end_time": "00:00:05",
                        }
                    ],
                }
            ]
        )
    )

    assert summary.facts == []


def test_each_transcript_chunk_is_summarized_once_and_reused_across_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_analyzer, "OBJECTIVES_PER_ANALYSIS_REQUEST", 2)
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] A: 每月完成审批"
    )
    summary = InterviewSemanticSummary(
        facts=[
            InterviewFact(
                summary="受访者表示每月完成审批。",
                evidence=[
                    EvidenceReference(
                        source_id="recording-1",
                        source_name="interview.wav",
                        start=1,
                        end=5,
                        speaker="A",
                        quote="每月完成审批",
                    )
                ],
            )
        ]
    )
    summarized_chunks: list[str] = []
    forwarded_summaries: list[InterviewSemanticSummary | None] = []

    def summarize(chunk: str) -> InterviewSemanticSummary:
        summarized_chunks.append(chunk)
        return summary

    def run_request(
        transcript_index: int,
        objective_index: int,
        transcript_chunk: str,
        objective_batch: list[RCMObjective],
        transcript_chunk_count: int,
        objective_batch_count: int,
        progress_callback: object,
        historical_rcm: str | None = None,
        warning_callback: object = None,
        semantic_summary: InterviewSemanticSummary | None = None,
    ) -> RCMRootAnalysis:
        forwarded_summaries.append(semantic_summary)
        return RCMRootAnalysis(
            results=[_result(objective.objective_no) for objective in objective_batch]
        )

    monkeypatch.setattr(llm_analyzer, "_summarize_transcript_chunk", summarize)
    monkeypatch.setattr(llm_analyzer, "_run_analysis_request", run_request)

    result = analyze_rcm([_objective("1"), _objective("2"), _objective("3")], transcript)

    assert [row.objective_no for row in result.results] == ["1", "2", "3"]
    assert summarized_chunks == [transcript]
    assert forwarded_summaries == [summary, summary]


def test_export_sanitizer_reports_problems_without_stripping_conclusion() -> None:
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] 张三（被访谈人）: 每周抽检一次，检查表留档。"
    )
    row = RCMRowAnalysis(
        objective_no="1",
        conclusion_status="deficient",
        is_deficiency=True,
        defects_identified="检查表未留档",
        deficiency="检查表未留档",
        updated_status="缺陷",
        change_type="新增缺陷",
        current_control_activities="每周抽检并留档",
        control_frequency="每周",
        walkthrough_document="",
        control_gap="未留档",
        reference="",
        source_quote_snippets=["检查表未留档（推断）"],
        evidence=[
            EvidenceReference(
                source_id="recording-1",
                start=1,
                end=5,
                speaker="张三（被访谈人）",
                quote="每周抽检一次，检查表留档。",
            )
        ],
    )

    analysis, pending = sanitize_analysis_for_export(
        RCMRootAnalysis(results=[row]), transcript
    )

    # Export no longer re-strips conclusions; the row data is preserved as-is.
    exported = analysis.results[0]
    assert exported.conclusion_status == "deficient"
    assert exported.is_deficiency is True
    assert exported.deficiency == "检查表未留档"
    assert exported.control_gap == "未留档"
    assert exported.updated_status == "缺陷"
    assert exported.current_control_activities == "每周抽检并留档"
    assert exported.control_frequency == "每周"
    assert exported.evidence
    assert "导出校验未通过" not in exported.validation_warning
    # The problem is still surfaced for the pending-review sheet.
    assert pending[0]["objective_no"] == "1"
    assert "原话片段与引文不一致" in pending[0]["problems"]


def test_export_sanitizer_keeps_manual_review_overrides_untouched() -> None:
    transcript = (
        "[source_id=recording-1; file=interview.wav] "
        "[00:00:01-00:00:05] 张三（被访谈人）: 每周抽检一次，检查表留档。"
    )
    row = RCMRowAnalysis(
        objective_no="1",
        conclusion_status="deficient",
        is_deficiency=True,
        defects_identified="检查表未留档",
        deficiency="检查表未留档",
        updated_status="缺陷",
        current_control_activities="每周抽检并留档",
        control_frequency="每周",
        walkthrough_document="",
        control_gap="未留档",
        reference="",
        source_quote_snippets=["检查表未留档（推断）"],
        evidence=[
            EvidenceReference(
                source_id="recording-1",
                start=1,
                end=5,
                speaker="张三（被访谈人）",
                quote="每周抽检一次，检查表留档。",
            )
        ],
        validation_warning="该目标结论未通过录音证据或状态校验",
        manual_review_override=True,
        manual_review_note="已回听录音确认证据充分",
    )

    analysis, pending = sanitize_analysis_for_export(
        RCMRootAnalysis(results=[row]), transcript
    )

    assert analysis.results[0] == row
    assert pending == []


def _row_for(objective: RCMObjective) -> RCMRowAnalysis:
    return RCMRowAnalysis(
        objective_no=objective.objective_no,
        control_objective=objective.control_objective,
        current_control_activities="",
        control_frequency="",
        walkthrough_document="",
        control_gap="",
        deficiency="",
        is_deficiency=False,
        reference="",
    )


def test_run_category_groups_parallel_merges_all_groups(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RCM_GLOBAL_POOL", "on")
    objectives = [
        RCMObjective(objective_no="1", control_objective="a", worksheet_row=2),
        RCMObjective(objective_no="2", control_objective="b", worksheet_row=3),
        RCMObjective(objective_no="3", control_objective="c", worksheet_row=4),
    ]
    groups = [("A", objectives[:2]), ("B", objectives[2:])]

    active = 0
    peak = 0
    lock = threading.Lock()

    def fake_group(group_objectives, *args, **kwargs):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        sleep(0.05)
        with lock:
            active -= 1
        return [
            _row_for(objective)
            for objective in group_objectives
        ]

    monkeypatch.setattr(llm_analyzer, "_analyze_objective_group", fake_group)

    results, failures = llm_analyzer._run_category_groups(
        groups, "transcript", ["chunk"], [None], None, None, None, None
    )

    assert failures == []
    assert set(results) == {"1", "2", "3"}
    # Groups were processed concurrently rather than one after another.
    assert peak >= 2


def test_run_category_groups_parallel_isolates_group_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("RCM_GLOBAL_POOL", "on")
    ok = RCMObjective(objective_no="1", control_objective="a", worksheet_row=2)
    boom = RCMObjective(objective_no="9", control_objective="z", worksheet_row=5)
    groups = [("A", [ok]), ("B", [boom])]

    def fake_group(group_objectives, *args, **kwargs):
        if group_objectives[0].objective_no == "9":
            raise RuntimeError("boom")
        return [
            _row_for(objective)
            for objective in group_objectives
        ]

    monkeypatch.setattr(llm_analyzer, "_analyze_objective_group", fake_group)

    results, failures = llm_analyzer._run_category_groups(
        groups, "transcript", ["chunk"], [None], None, None, None, None
    )

    assert "1" in results
    assert len(failures) == 1
    assert failures[0][0] == "B"


def test_run_category_groups_sequential_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RCM_GLOBAL_POOL", raising=False)
    objectives = [
        RCMObjective(objective_no="1", control_objective="a", worksheet_row=2),
        RCMObjective(objective_no="2", control_objective="b", worksheet_row=3),
    ]
    groups = [("A", objectives[:1]), ("B", objectives[1:])]

    order: list[str] = []

    def fake_group(group_objectives, *args, **kwargs):
        order.append(group_objectives[0].objective_no)
        return [_row_for(objective) for objective in group_objectives]

    monkeypatch.setattr(llm_analyzer, "_analyze_objective_group", fake_group)

    results, failures = llm_analyzer._run_category_groups(
        groups, "transcript", ["chunk"], [None], None, None, None, None
    )

    assert failures == []
    assert set(results) == {"1", "2"}
    assert order == ["1", "2"]


def test_merge_change_type_prefers_new_deficiency() -> None:
    assert _merge_change_type(["无变动", "状态修正", "新增缺陷"]) == "新增缺陷"
    assert _merge_change_type(["无变动", "状态修正"]) == "状态修正"
    assert _merge_change_type(["无变动", ""]) == "无变动"
    assert _merge_change_type(["", ""]) == ""
