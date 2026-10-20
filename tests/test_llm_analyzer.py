from types import SimpleNamespace

import httpx
import pytest
from openai import APIStatusError, APITimeoutError

from backend import llm_analyzer
from backend.llm_analyzer import (
    LLMAnalysisError,
    LLMConfigurationError,
    _client_settings,
    _validate_analysis,
    analyze_rcm,
)
from backend.schemas import EvidenceReference, RCMObjective, RCMRootAnalysis, RCMRowAnalysis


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

    with pytest.raises(LLMAnalysisError, match="unknown recordings: unknown"):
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

    with pytest.raises(LLMAnalysisError, match="timestamps outside the transcript"):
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
                        )
                    ]
                }
            )
        ]
    )

    validated = _validate_analysis(
        analysis,
        objectives,
        "[source_id=recording-1; file=actual.wav] [00:00:01-00:00:05]",
    )

    assert validated.results[0].evidence[0].source_name == "actual.wav"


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
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=response_body))]
        )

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
        "timeout": 180,
        "max_retries": 0,
    }
    assert [percent for percent, _ in progress] == [10, 20, 35, 85]
    assert captured["model"] == "qwen3.5-plus"
    assert captured["response_format"] == {"type": "json_object"}
    assert "JSON" in captured["messages"][1]["content"]
    assert '"results"' in captured["messages"][1]["content"]
    assert '"current_control_activities"' in captured["messages"][1]["content"]
    assert '"is_deficiency":false' in captured["messages"][1]["content"]
    assert '"source_name":"file name from transcript"' in captured["messages"][1]["content"]
    assert "访谈逐字稿" in captured["messages"][1]["content"]
    assert "未提及、证据不足或无法核实本身判为缺陷" in captured["messages"][1]["content"]
    assert "全部填空字串" in captured["messages"][1]["content"]
    assert "恰好输出 1 条结果" in captured["messages"][1]["content"]
    assert "繁体中文" in captured["messages"][1]["content"]


def test_openai_analysis_keeps_structured_outputs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "test-openai-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-test")
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    captured: dict[str, object] = {}
    expected = RCMRootAnalysis(results=[_result("1")])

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
        "timeout": 180,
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
    captured: dict[str, object] = {}

    def fail_request(**kwargs: object) -> object:
        raise APITimeoutError(request=httpx.Request("POST", "https://example.test"))

    def fake_openai(**kwargs: object) -> object:
        captured.update(kwargs)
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

    with pytest.raises(LLMAnalysisError, match="180 秒") as exc_info:
        analyze_rcm([objective], "访谈逐字稿")

    assert captured["timeout"] == 180
    assert captured["max_retries"] == 0
    assert "缩短访谈文本后重试" in str(exc_info.value)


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
                    create=lambda **kwargs: SimpleNamespace(
                        choices=[SimpleNamespace(message=SimpleNamespace(content='{"bad":true}'))]
                    )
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


def test_rejects_unknown_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "unknown")

    with pytest.raises(LLMConfigurationError, match="AUDIT_LLM_PROVIDER"):
        _client_settings()
