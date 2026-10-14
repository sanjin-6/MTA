import pytest

from backend.llm_analyzer import LLMAnalysisError, _validate_analysis
from backend.schemas import RCMObjective, RCMRootAnalysis, RCMRowAnalysis


def _result(objective_no: str) -> RCMRowAnalysis:
    return RCMRowAnalysis(
        objective_no=objective_no,
        current_control_activities="未提及",
        control_frequency="未提及",
        walkthrough_document="未提供相关证据。",
        control_gap="无法根据访谈确认。",
        deficiency="无",
        is_deficiency=False,
        reference="无",
    )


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
