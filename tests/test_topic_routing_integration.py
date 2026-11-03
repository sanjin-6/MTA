import pytest

from backend import llm_analyzer
from backend.schemas import RCMObjective
from backend.topic_router import route_objectives


def _objective(identifier: str, text: str) -> RCMObjective:
    return RCMObjective(
        objective_no=identifier,
        control_objective=text,
        key_procedure="",
        worksheet_row=1,
    )


def _chunk(source_id: str, text: str) -> str:
    return (
        f"[source_id={source_id}; file={source_id}.wav] "
        f"[00:00:01-00:00:05] A: {text}"
    )


def test_routed_requests_only_include_selected_objectives_and_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(llm_analyzer, "OBJECTIVES_PER_ANALYSIS_REQUEST", 1)
    objectives = [
        _objective("bank", "银行对账每月完成"),
        _objective("access", "系统访问权限每季度复核"),
        _objective("payroll", "薪酬计算每月复核"),
        _objective("inventory", "存货盘点每年进行"),
        _objective("procurement", "采购订单授权审批"),
    ]
    chunks = [
        _chunk("s0", "每月完成银行对账"),
        _chunk("s1", "每季度复核系统访问权限"),
        _chunk("s2", "人事部门每月复核薪酬计算"),
        _chunk("s3", "财务部门每年进行存货盘点"),
        _chunk("s4", "采购订单授权审批后才能下单"),
    ]
    routing = route_objectives(objectives, chunks, min_keep_chunks=1)

    requests = llm_analyzer._build_routed_requests(chunks, objectives, routing)

    routed_pairs = {
        (request.transcript_index, request.objective_batch[0].objective_no)
        for request in requests
    }
    assert (0, "bank") in routed_pairs
    assert (1, "access") in routed_pairs
    assert (2, "payroll") in routed_pairs
    assert (3, "inventory") in routed_pairs
    assert (4, "procurement") in routed_pairs
    assert len(requests) < len(chunks) * len(objectives)


def test_topic_routing_mode_defaults_off_and_supports_shadow_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("RCM_TOPIC_ROUTING", raising=False)
    assert llm_analyzer._topic_routing_mode() == "off"

    monkeypatch.setenv("RCM_TOPIC_ROUTING", "shadow")
    assert llm_analyzer._topic_routing_mode() == "shadow"

    monkeypatch.setenv("RCM_TOPIC_ROUTING", "on")
    assert llm_analyzer._topic_routing_mode() == "on"

    monkeypatch.setenv("RCM_TOPIC_ROUTING", "invalid")
    assert llm_analyzer._topic_routing_mode() == "off"


def test_routing_failure_falls_back_to_full_scan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RCM_TOPIC_ROUTING", "on")
    monkeypatch.setattr(
        llm_analyzer,
        "route_objectives",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("router failed")),
    )

    result = llm_analyzer._compute_routing(
        [_objective("1", "银行对账")],
        [_chunk("s0", "银行对账")],
        [None],
    )

    assert result is None


def test_routing_engages_for_a_small_category_group() -> None:
    # 真实工作簿常按大类拆开分析，每个大类只有 3-4 个目标。
    # 路由必须对这种小分组依然生效，否则每个大类都会退化成全量扫描。
    objectives = [
        _objective("7", "合同签订前应经法务审批"),
        _objective("8", "合同归口管理"),
        _objective("9", "合同用印审批"),
    ]
    chunks = [
        _chunk("s0", "合同签订前由法务审批用印"),
        _chunk("s1", "我们开会讨论了下周安排"),
        _chunk("s2", "采购订单需要授权审批"),
        _chunk("s3", "今天天气不错"),
        _chunk("s4", "谢谢大家"),
    ]

    result = route_objectives(objectives, chunks, min_keep_chunks=1)

    assert result.aborted is False
    # 合同类目标应被收窄到包含合同/审批内容的块，而不是全部 5 个块。
    for objective in objectives:
        assert len(result.routes[objective.objective_no].included_chunk_indices) < len(chunks)

