"""Deterministic topic routing for RCM analysis requests.

The router only *narrows* which transcript chunks a control-objective batch
needs to see. It intentionally over-includes (very low include threshold plus a
minimum number of chunks per objective) and fails open: whenever the router is
unsure, the caller falls back to scanning every chunk. It never makes the final
audit decision and never adds an LLM round trip.

Scoring is a plain coverage ratio: how many of an objective's key tokens are
present in a chunk. ``jieba`` provides Chinese word segmentation and a curated
synonym table maps audit terminology (審批/批准/核准 ...) onto a shared canonical
token so that paraphrases still match.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import jieba

from backend.schemas import RCMObjective

logger = logging.getLogger(__name__)

INCLUDE_SCORE = 0.15
STRONG_SCORE = 0.50
MIN_KEEP_CHUNKS = 2
MIN_CHUNKS_FOR_ROUTING = 4
# Routing is evaluated per category group at analysis time, and real RCM
# workbooks frequently have only 3-4 objectives per category. A threshold above
# that would silently abort routing for every category and fall back to a full
# scan. Keep it low so per-category routing actually engages; the router still
# fails open (over-includes and never drops the strongest chunks).
MIN_OBJECTIVES_FOR_ROUTING = 2

# Kept local instead of importing backend.llm_analyzer so that llm_analyzer can
# import this module without a circular dependency.
_EVIDENCE_LINE_PATTERN = re.compile(
    r"^\[source_id=[^;\]]+;[^\]]*\]\s*"
    r"\[\d{2}:\d{2}:\d{2}-\d{2}:\d{2}:\d{2}\]\s*"
    r"[^:\r\n]+:\s*(?P<text>.*)$"
)

SYNONYM_GROUPS: tuple[tuple[str, ...], ...] = (
    ("审批", "審批", "批准", "核准", "批核", "签批", "簽批", "审批权", "批核交易", "签核", "簽核", "会签", "會簽", "sign-off", "signoff"),
    ("对账", "對賬", "对帐", "核对", "核對", "核销", "核銷", "调节表", "調節表", "对账单", "對賬單", "reconcil"),
    ("复核", "複核", "审核", "審核", "review", "检视", "檢視", "检查", "檢查"),
    ("授权", "授權", "权限", "權限", "authorization", "authorisation", "审批权限", "额度", "額度"),
    ("频率", "頻率", "频次", "頻次", "周期", "週期", "多久一次", "按月", "每月", "每周", "每週", "每年", "每日", "每季"),
    ("凭证", "憑證", "单据", "單據", "发票", "發票", "supporting", "attachment"),
    ("职责分离", "職責分離", "权责分离", "權責分離", "不相容", "segregation", "sod"),
    ("库存", "庫存", "存货", "存貨", "盘点", "盤點", "stocktake", "inventory"),
    ("应收", "應收", "应收账款", "revenue", "收款", "回款"),
    ("应付", "應付", "应付账款", "付款", "payable", "供应商", "供應商", "vendor"),
    ("采购", "採購", "申购", "申購", "订货", "訂貨", "procurement", "purchase"),
    ("日记账", "日記帳", "总账", "總賬", "明细账", "分類帳", "ledger", "journal"),
    ("系统", "系統", "資訊系統", "权限设置", "權限設置", "itgc", "账户权限"),
    ("访问", "存取", "访问", "访问权限", "登入", "登录", "login", "access", "密码", "密碼"),
    ("预算", "預算", "budget", "超支", "overrun"),
    ("银行", "銀行", "bank", "存款", "bank statement"),
    ("资金", "資金", "现金流", "現金流", "cash flow", "treasury"),
    ("关联方", "關聯方", "关联交易", "關聯交易", "related party"),
    ("合同", "合約", "contract", "合约", "协议", "協議"),
    ("税务", "稅務", "报税", "報稅", "tax", "增值税", "增值稅"),
    ("薪酬", "工资", "工資", "payroll", "薪資", "社保"),
)


_STOPWORDS = frozenset(
    {
        # Chinese function words and generic business terms that appear in almost
        # every objective/chunk; keeping them would inflate overlap for unrelated
        # topics.
        "的", "了", "和", "與", "与", "及", "或", "在", "是", "有", "為", "为",
        "對", "对", "將", "将", "被", "把", "等", "這", "这", "那", "其", "且",
        "並", "并", "以", "於", "于", "由", "如", "若", "均", "都", "也", "即",
        "我們", "我们", "你們", "你们", "他們", "他们", "一個", "一个", "進行",
        "进行", "相關", "相关", "有關", "有关", "上述", "如下", "是否", "如何",
        "可以", "應當", "应当", "應該", "应该", "必須", "必须", "需要", "公司",
        "企業", "企业", "部門", "部门", "人員", "人员", "情況", "情况", "工作",
        "管理", "制度", "流程", "控制", "内控", "內控", "內部控制", "内部控制",
        "有效", "有效性", "建立", "健全", "完善", "適當", "适当", "確保", "确保",
        "目標", "目标", "之", "者",
        # English function words and generic audit terms.
        "the", "a", "an", "of", "to", "and", "or", "for", "with", "is", "are",
        "be", "in", "on", "by", "as", "at", "that", "this", "control", "controls",
        "process", "management", "company", "objective", "should", "shall",
    }
)


def _is_meaningful_token(token: str) -> bool:
    if len(token) < 2:
        return False
    if token in _STOPWORDS:
        return False
    if token.isdigit():
        return False
    return True


def _canonical_map() -> dict[str, str]:
    mapping: dict[str, str] = {}
    for group in SYNONYM_GROUPS:
        representative = group[0]
        for synonym in group:
            mapping[synonym.casefold()] = representative
    return mapping


_CANONICAL_MAP = _canonical_map()


def _tokenize(text: str) -> set[str]:
    tokens: set[str] = set()
    for raw in jieba.cut(text or ""):
        token = raw.strip().casefold()
        if not token or not _is_meaningful_token(token):
            continue
        tokens.add(_CANONICAL_MAP.get(token, token))
    return tokens


def _extract_transcript_text(chunk: str) -> str:
    """Strip ``[source_id=...]`` / timestamp prefixes, leaving spoken text.

    Only the spoken ``text`` group of each evidence line is kept; this prevents
    source ids and timestamps from polluting the token bag.
    """

    texts: list[str] = []
    for line in chunk.splitlines():
        match = _EVIDENCE_LINE_PATTERN.match(line)
        texts.append(match.group("text") if match else line)
    return " ".join(texts)


def _objective_tokens(objective: RCMObjective) -> set[str]:
    return _tokenize(f"{objective.control_objective} {objective.key_procedure}")


def _chunk_tokens(chunk: str, summary_text: str | None) -> set[str]:
    combined = _extract_transcript_text(chunk)
    if summary_text:
        combined = combined + " " + summary_text
    return _tokenize(combined)


def _objective_score(objective_tokens: set[str], chunk_tokens: set[str]) -> float:
    if not objective_tokens or not chunk_tokens:
        return 0.0
    overlap = len(objective_tokens & chunk_tokens)
    return overlap / len(objective_tokens)


@dataclass(frozen=True)
class ObjectiveRoute:
    objective_no: str
    included_chunk_indices: tuple[int, ...]
    best_score: float


@dataclass(frozen=True)
class RoutingResult:
    routes: dict[str, ObjectiveRoute]
    aborted: bool
    reason: str = ""

    def chunks_for_objective(self, objective_no: str) -> tuple[int, ...] | None:
        route = self.routes.get(objective_no)
        return route.included_chunk_indices if route else None


def _all_chunk_indices(chunk_count: int) -> tuple[int, ...]:
    return tuple(range(chunk_count))


def route_objectives(
    objectives: list[RCMObjective],
    chunks: list[str],
    summary_texts: list[str | None] | None = None,
    *,
    include_score: float = INCLUDE_SCORE,
    strong_score: float = STRONG_SCORE,
    min_keep_chunks: int = MIN_KEEP_CHUNKS,
    min_chunks_for_routing: int = MIN_CHUNKS_FOR_ROUTING,
    min_objectives_for_routing: int = MIN_OBJECTIVES_FOR_ROUTING,
) -> RoutingResult:
    """Route objectives to the transcript chunks worth analysing.

    Returns ``RoutingResult`` with ``aborted=True`` when routing is pointless or
    unsafe (too few chunks/objectives, or every objective tokenises to nothing).
    A per-objective empty token set is handled by routing that objective to every
    chunk (fail-open) rather than aborting the whole run.
    """

    chunk_count = len(chunks)
    all_indices = _all_chunk_indices(chunk_count)
    summary_texts = summary_texts or [None] * chunk_count

    if chunk_count == 0 or not objectives:
        return RoutingResult(routes={}, aborted=True, reason="empty input")
    if chunk_count < min_chunks_for_routing:
        return RoutingResult(
            routes={},
            aborted=True,
            reason=f"only {chunk_count} transcript chunk(s)",
        )
    if len(objectives) < min_objectives_for_routing:
        return RoutingResult(
            routes={},
            aborted=True,
            reason=f"only {len(objectives)} objective(s)",
        )

    chunk_token_sets = [
        _chunk_tokens(chunks[index], summary_texts[index])
        for index in range(chunk_count)
    ]

    routes: dict[str, ObjectiveRoute] = {}
    any_routable = False
    for objective in objectives:
        tokens = _objective_tokens(objective)
        if not tokens:
            routes[objective.objective_no] = ObjectiveRoute(
                objective_no=objective.objective_no,
                included_chunk_indices=all_indices,
                best_score=0.0,
            )
            continue
        any_routable = True
        scores = [
            _objective_score(tokens, chunk_tokens)
            for chunk_tokens in chunk_token_sets
        ]
        best_score = max(scores) if scores else 0.0
        included = {
            index for index, score in enumerate(scores) if score >= include_score
        }
        # Always keep the strongest chunks so a genuinely relevant topic is not
        # dropped just because it fell below the include threshold.
        ranked = sorted(
            range(chunk_count), key=lambda index: scores[index], reverse=True
        )
        for index in ranked[:min_keep_chunks]:
            included.add(index)
        # Fail open: if nothing matched at all, this objective sees every chunk.
        if best_score <= 0.0 or not included:
            included = set(all_indices)
        routes[objective.objective_no] = ObjectiveRoute(
            objective_no=objective.objective_no,
            included_chunk_indices=tuple(sorted(included)),
            best_score=best_score,
        )

    if not any_routable:
        return RoutingResult(
            routes=routes,
            aborted=True,
            reason="no objective produced routable tokens",
        )

    return RoutingResult(routes=routes, aborted=False)
