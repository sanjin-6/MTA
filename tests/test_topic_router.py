from backend.schemas import RCMObjective
from backend.topic_router import (
    INCLUDE_SCORE,
    MIN_CHUNKS_FOR_ROUTING,
    MIN_KEEP_CHUNKS,
    MIN_OBJECTIVES_FOR_ROUTING,
    STRONG_SCORE,
    _tokenize,
    route_objectives,
)


def _objective(identifier: str, text: str, procedure: str = "") -> RCMObjective:
    return RCMObjective(
        objective_no=identifier,
        control_objective=text,
        key_procedure=procedure,
        worksheet_row=1,
    )


def _chunk(source_id: str, speaker: str, text: str) -> str:
    return (
        f"[source_id={source_id}; file={source_id}.wav] "
        f"[00:00:01-00:00:05] {speaker}: {text}"
    )


def test_tokenize_maps_synonyms_to_a_shared_canonical_token() -> None:
    assert _tokenize("审批") == _tokenize("批准")
    assert _tokenize("对账") == _tokenize("核对")


def test_tokenize_drops_stopwords_and_single_characters() -> None:
    tokens = _tokenize("公司应当建立审批流程")
    assert "审批" in tokens
    assert "公司" not in tokens
    assert "建立" not in tokens
    assert all(len(token) >= 2 for token in tokens)


def test_routing_aborts_with_too_few_chunks() -> None:
    objectives = [_objective(str(i), "银行对账") for i in range(MIN_OBJECTIVES_FOR_ROUTING + 2)]
    chunks = [_chunk(f"s{i}", "A", "银行对账") for i in range(MIN_CHUNKS_FOR_ROUTING - 1)]

    result = route_objectives(objectives, chunks)

    assert result.aborted is True
    assert "chunk" in result.reason


def test_routing_aborts_with_too_few_objectives() -> None:
    objectives = [_objective("1", "银行对账")]
    chunks = [_chunk(f"s{i}", "A", "银行对账") for i in range(MIN_CHUNKS_FOR_ROUTING + 2)]

    result = route_objectives(objectives, chunks)

    assert result.aborted is True
    assert "objective" in result.reason


def test_routing_selects_relevant_chunks_by_keyword_overlap() -> None:
    objectives = [
        _objective("bank", "银行对账每月完成并由主管复核"),
        _objective("access", "系统访问权限每季度审阅一次"),
        _objective("payroll", "薪酬计算由人事部门复核"),
        _objective("inventory", "存货盘点每年进行一次"),
        _objective("procurement", "采购订单需要授权审批"),
    ]
    chunks = [
        _chunk("s1", "A", "我们每月都会完成银行对账，主管会复核。"),  # bank
        _chunk("s2", "B", "系统访问权限每季度审阅，由IT部门负责。"),  # access
        _chunk("s3", "C", "薪酬计算完成后由人事部门复核。"),  # payroll
        _chunk("s4", "D", "存货盘点每年由仓库与财务一起进行。"),  # inventory
        _chunk("s5", "E", "采购订单需要授权审批后才能下单。"),  # procurement
    ]

    result = route_objectives(
        objectives, chunks, min_keep_chunks=1, include_score=INCLUDE_SCORE
    )

    assert result.aborted is False
    # Each objective's top chunk should be the topic-matched one.
    assert 0 in result.routes["bank"].included_chunk_indices
    assert 1 in result.routes["access"].included_chunk_indices
    assert 2 in result.routes["payroll"].included_chunk_indices
    assert 3 in result.routes["inventory"].included_chunk_indices
    assert 4 in result.routes["procurement"].included_chunk_indices


def test_routing_keeps_minimum_chunks_even_when_irrelevant() -> None:
    objectives = [
        _objective(str(i), f"控制要求 {i} 的特殊事项") for i in range(MIN_OBJECTIVES_FOR_ROUTING + 2)
    ]
    chunks = [
        _chunk(f"s{i}", "A", "银行对账与访问权限的讨论内容")
        for i in range(MIN_CHUNKS_FOR_ROUTING + 3)
    ]

    result = route_objectives(objectives, chunks)

    for objective in objectives:
        assert len(result.routes[objective.objective_no].included_chunk_indices) >= MIN_KEEP_CHUNKS


def test_routing_fails_open_when_nothing_matches() -> None:
    objectives = [
        _objective(str(i), f"完全无关的控制 {i}") for i in range(MIN_OBJECTIVES_FOR_ROUTING + 2)
    ]
    chunks = [
        _chunk(f"s{i}", "A", "银行对账与访问权限的讨论内容")
        for i in range(MIN_CHUNKS_FOR_ROUTING + 3)
    ]

    result = route_objectives(objectives, chunks)

    # No token overlap at all -> each objective must be routed to every chunk.
    for objective in objectives:
        route = result.routes[objective.objective_no]
        if route.best_score <= 0.0:
            assert route.included_chunk_indices == tuple(range(len(chunks)))


def test_routing_uses_semantic_summary_text_to_recall_paraphrases() -> None:
    objectives = [
        _objective("bank", "银行对账每月完成"),
        *[
            _objective(str(i), "无关控制")
            for i in range(MIN_OBJECTIVES_FOR_ROUTING)
        ],
    ]
    chunks = [
        _chunk("s1", "A", "呃那个我们其实有做"),
        _chunk("s2", "B", "今天天气不错"),
        _chunk("s3", "C", "下周开会"),
        _chunk("s4", "D", "谢谢"),
        _chunk("s5", "E", "再见"),
    ]
    summaries = [None] * len(chunks)
    summaries[0] = "财务每月核对银行账目并完成对账工作。"

    result = route_objectives(objectives, chunks, summaries, min_keep_chunks=1)

    assert 0 in result.routes["bank"].included_chunk_indices


def test_route_best_score_reflects_strong_versus_weak_match() -> None:
    objectives = [
        _objective("strong", "银行对账每月完成"),
        _objective("weak", "薪酬计算复核"),
        *[_objective(f"filler{i}", "无关控制") for i in range(MIN_OBJECTIVES_FOR_ROUTING)],
    ]
    chunks = [
        _chunk("s1", "A", "我们每月都会完成银行对账工作。"),
        _chunk("s2", "B", "今天天气一般。"),
        _chunk("s3", "C", "下周再开会。"),
        _chunk("s4", "D", "谢谢大家。"),
    ]

    result = route_objectives(objectives, chunks)

    assert result.routes["strong"].best_score >= STRONG_SCORE
    assert result.routes["weak"].best_score < STRONG_SCORE
