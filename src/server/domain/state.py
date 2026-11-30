"""四维状态只读投影：不存可手改的「大状态」，每次由证据推导。"""
from __future__ import annotations

from .models import Block, UnitStats, UnitState


RESOLVED_ACTIONS = {"accept", "reject"}


def open_redlines(block: Block, decisions: dict[str, str]) -> int:
    count = 0
    for op in block.opinions:
        if op.severity != "redline":
            continue
        if op.apply_result == "guard_rejected":
            if decisions.get(op.id) not in RESOLVED_ACTIONS:
                count += 1
            continue
        if decisions.get(op.id) not in RESOLVED_ACTIONS:
            count += 1
    return count


def open_guards(block: Block, decisions: dict[str, str]) -> int:
    return sum(
        1 for op in block.opinions
        if op.apply_result == "guard_rejected" and decisions.get(op.id) not in RESOLVED_ACTIONS
    )


def block_state(block: Block, *, confirmed: bool, parked: bool,
                decisions: dict[str, str], has_draft: bool) -> tuple[UnitState, list[str]]:
    reasons: list[str] = []
    red = open_redlines(block, decisions)
    guard = open_guards(block, decisions)
    if red:
        reasons.append(f"锁住：{red} 条红线意见未决定")
    if guard:
        reasons.append(f"锁住：{guard} 条被拦补丁待救援")
    if parked:
        return "parked", reasons + ["等待答复（parked）：已移出日常顺审队列，阻断落稿"]
    if red or guard:
        return "blocked", reasons
    if confirmed:
        return "confirmed", reasons
    if block.align_status == "pending":
        reasons.append("句级对齐待核验：已退化为整段对照")
    if has_draft:
        reasons.append("存在未提交草稿")
    return "pending", reasons


def project_stats(blocks: list[Block], drafts: int = 0) -> UnitStats:
    stats = UnitStats(total=len(blocks), drafts=drafts)
    for block in blocks:
        if block.kind == "title":
            stats.titles += 1
        else:
            stats.bodies += 1
        if block.en.strip():
            stats.generated += 1
        if block.state == "confirmed":
            stats.confirmed += 1
        if block.state == "verified":
            stats.verified += 1
        if block.state in {"blocked", "parked"}:
            stats.blocked += 1
        if block.state == "parked":
            stats.parked += 1
        if block.align_status == "pending":
            stats.pending_alignment += 1
        stats.opinions += len(block.opinions)
        stats.opinions_open += sum(
            1 for op in block.opinions
            if op.severity == "redline"
            and (op.decision is None or op.decision.action not in RESOLVED_ACTIONS)
        )
        stats.redline_open += sum(
            1 for op in block.opinions
            if op.severity == "redline"
            and (op.decision is None or op.decision.action not in RESOLVED_ACTIONS)
        )
        stats.guard_open += sum(
            1 for op in block.opinions
            if op.apply_result == "guard_rejected"
            and (op.decision is None or op.decision.action not in RESOLVED_ACTIONS)
        )
    stats.pending_confirm = max(0, stats.total - stats.confirmed)
    stats.coverage = round(stats.confirmed / stats.total, 4) if stats.total else 0.0
    stats.next_block_id = next(
        (b.id for b in blocks if b.state != "confirmed" and b.state != "parked"), None
    )
    return stats


def attach_decisions(blocks: list[Block], decisions: list) -> None:
    """把数据库决策挂回意见；同时刷新块状态。"""
    by_opinion: dict[str, object] = {}
    for decision in decisions:
        by_opinion[decision.opinion_id] = decision
    for block in blocks:
        mapping: dict[str, str] = {}
        for op in block.opinions:
            decision = by_opinion.get(op.id)
            if decision:
                op.decision = decision
                mapping[op.id] = decision.action
        previous = list(block.stale_reasons)
        state, reasons = block_state(
            block, confirmed=block.confirmed, parked=block.parked,
            decisions=mapping, has_draft=block.has_draft,
        )
        block.state = state
        block.stale_reasons = list(dict.fromkeys(previous + reasons))
