import threading
from types import SimpleNamespace

import httpx
import pytest
from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError

from backend import llm_analyzer
from backend.llm_analyzer import (
    LLMAnalysisError,
    LLMConfigurationError,
    _build_analysis_prompt,
    _client_settings,
    _merge_change_type,
    _merge_analysis_rows,
    _validate_analysis,
    analyze_rcm,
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
        "timeout": 180,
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
    assert "只有相关原话确实过于含糊、无法形成合理判断时" in captured["messages"][1]["content"]
    assert "频率未提及本身不能决定有效或缺陷" in captured["messages"][1]["content"]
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

    assert calls == 2
    result = analysis.results[0]
    assert result.current_control_activities == ""
    assert result.control_frequency == ""
    assert result.walkthrough_document == ""
    assert result.control_gap == ""
    assert result.deficiency == ""
    assert result.is_deficiency is False
    assert result.updated_status == ""
    assert result.change_type == ""
    assert result.reference == ""
    assert result.evidence == []
    assert result.validation_warning == (
        "该目标结论未通过录音证据或状态校验，本轮未形成可用结论"
    )
    assert len(warnings) == 1
    assert "该目标结论未通过录音证据或状态校验，本轮未形成可用结论" in warnings[0]
    assert warnings[0].endswith("1")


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
    assert calls == 2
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
    assert "系统已自动拆分较长访谈" in str(exc_info.value)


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
            quote="第一段访谈证据",
        ),
        EvidenceReference(
            source_id="s2",
            source_name="b.wav",
            start=2,
            end=3,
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


def test_many_objectives_are_split_into_batches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("AUDIT_LLM_PROVIDER", "qwen")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-key")
    assert llm_analyzer.OBJECTIVES_PER_ANALYSIS_REQUEST == 4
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

    assert sorted(request_batches) == [["0", "1", "2", "3"], ["4"]]
    assert [result.objective_no for result in analysis.results] == [
        objective.objective_no for objective in objectives
    ]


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
    assert "source_quote_snippets=[]" in prompt
    assert "完全未提及" in prompt
    assert "摘要仅辅助理解，不是证据。" in prompt
    assert prompt.rstrip().endswith("以被审计人陈述的事实为准。")


def test_build_analysis_prompt_uses_incremental_mode_with_history_and_transcript() -> None:
    prompt = _build_analysis_prompt(
        [_objective("1")],
        "访谈逐字稿",
        '{"tables":[{"sheet":"RCM","rows":[]}]}',
    )

    assert "增量更新与重新归类" in prompt
    assert "不得把历史结论当作新访谈证据" in prompt
    assert "频率未提及本身不能决定有效或缺陷" in prompt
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
        assert result.is_insufficient_evidence is False
        assert result.source_quote_snippets == []
        assert result.evidence == []
        assert result.current_control_activities == ""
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
    assert evidence.quote == "市场监督部门会来检查相关记录"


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


def test_merge_change_type_prefers_new_deficiency() -> None:
    assert _merge_change_type(["无变动", "状态修正", "新增缺陷"]) == "新增缺陷"
    assert _merge_change_type(["无变动", "状态修正"]) == "状态修正"
    assert _merge_change_type(["无变动", ""]) == "无变动"
    assert _merge_change_type(["", ""]) == ""
