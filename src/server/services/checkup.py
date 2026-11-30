"""五维批次体检：结构一致性、逐句对账、完整性、流程证据、规范命中。"""
from __future__ import annotations

import re

from ..domain.models import CheckupItem, CheckupReport, CheckupSummary, UnitWorkspace
from ..domain.state import RESOLVED_ACTIONS
from ..db import Repository, get_database
from ..util import now_iso
from ..gateway.adapters import WorkspaceScanner
from .qc import QCService, get_qc_service
from .workspaces import WorkspaceService, get_workspace_service

CJK_RE = re.compile(r"[\u4e00-\u9fff]")


class CheckupService:
    def __init__(self, workspaces: WorkspaceService | None = None,
                 qc: QCService | None = None, repo: Repository | None = None):
        self.workspaces = workspaces or get_workspace_service()
        self.qc = qc or get_qc_service()
        self.repo = repo or Repository(get_database())

    def report(self, wid: str, *, unit_ids: list[str] | None = None,
               max_items: int = 3000) -> CheckupReport:
        detail = self.workspaces.detail(wid)
        units = [u for u in detail.units if not unit_ids or u.unit_id in unit_ids]
        items: list[CheckupItem] = []
        for summary in units:
            try:
                ws = self.workspaces.unit(wid, summary.unit_id)
            except Exception as exc:  # noqa: BLE001
                items.append(CheckupItem(
                    category="structure", severity="error", code="UNIT_READ_FAILED",
                    unit_id=summary.unit_id, unit_name=summary.name,
                    message=f"单元装配失败：{exc}", is_upstream_defect=True,
                ))
                continue
            drafts = {row["block_id"]: row["text"]
                      for row in self.repo.list_drafts(wid, summary.unit_id, status="active")}
            texts = {block.id: drafts.get(block.id, block.en) for block in ws.blocks}
            items.extend(self._unit_items(ws, texts))
            if len(items) >= max_items:
                break
        summary = CheckupSummary(total=len(items))
        for item in items:
            if item.severity == "error":
                summary.error += 1
            elif item.severity == "warn":
                summary.warn += 1
            else:
                summary.info += 1
            summary.by_category[item.category] = summary.by_category.get(item.category, 0) + 1
        return CheckupReport(workspace_id=wid, generated_at=now_iso(),
                             summary=summary, items=items[:max_items])

    def _unit_items(self, ws: UnitWorkspace, texts: dict[str, str]) -> list[CheckupItem]:
        out: list[CheckupItem] = []

        def add(category, severity, code, message, *, block_id=None,
                detail="", upstream=False):
            out.append(CheckupItem(
                category=category,  # type: ignore[arg-type]
                severity=severity, code=code, block_id=block_id,
                unit_id=ws.unit_id, unit_name=ws.name, message=message,
                detail=detail, is_upstream_defect=upstream,
            ))

        # 1) 结构一致性
        for check in ws.contract:
            if not check.ok:
                add("structure", "error", f"CONTRACT_{check.key.upper()}",
                    check.message or f"契约检查失败：{check.key}",
                    detail=check.key, upstream=True)
        seen_ids: set[str] = set()
        for block in ws.blocks:
            if block.id in seen_ids:
                add("structure", "error", "DUPLICATE_BLOCK_ID",
                    f"块 ID 重复：{block.id}", block_id=block.id, upstream=True)
            seen_ids.add(block.id)
            if not re.fullmatch(r"(U\d+-P\d+(?:\.\d+)*|P\d{4})", block.id):
                add("structure", "error", "BAD_BLOCK_ID",
                    f"非规范块锚点：{block.id}", block_id=block.id, upstream=True)
        if not any(b.kind == "title" for b in ws.blocks):
            add("structure", "error", "MISSING_TITLE", "单元缺少标题块", upstream=True)

        # 2) 逐句对账
        for block in ws.blocks:
            if block.align_status == "pending":
                add("alignment", "warn", "ALIGN_PENDING",
                    "句级对齐待核验：已退化为整段对照", block_id=block.id,
                    detail=block.align_reason or "")
            if block.groups:
                covered = {i for g in block.groups for i in g.en_ids}
                if len(block.en_sentences) and max(covered or {0}) > len(block.en_sentences):
                    add("alignment", "warn", "SENTENCE_COUNT_MISMATCH",
                        f"句组覆盖的英文句号超出当前句数（{len(block.en_sentences)}）",
                        block_id=block.id)
            if (block.en and block.en_step3 and block.en != block.en_step3
                    and not block.opinions):
                add("alignment", "warn", "REVISION_WITHOUT_OPINION",
                    "审后相对审前有改动，但没有任何意见记录（H≠G 且原因为无）",
                    block_id=block.id, upstream=True)
            for op in block.opinions:
                if op.apply_result == "partially_applied":
                    add("alignment", "warn", "PATCH_PARTIAL",
                        f"补丁仅部分应用：{op.code or op.reason}", block_id=block.id,
                        detail=op.problem_span, upstream=True)

        # 3) 完整性
        en_seen: dict[str, str] = {}
        for block in ws.blocks:
            text = texts.get(block.id, block.en) or ""
            if not text.strip():
                add("integrity", "error", "EMPTY_TRANSLATION",
                    "空译：段落没有英文内容", block_id=block.id)
                continue
            if CJK_RE.search(text):
                add("integrity", "error", "CJK_RESIDUAL",
                    "英文段落残留汉字", block_id=block.id)
            key = re.sub(r"\s+", " ", text).strip().lower()
            if len(key) > 60 and key in en_seen:
                add("integrity", "warn", "DUPLICATE_PARAGRAPH",
                    f"疑似重复段（与 {en_seen[key]} 相同）", block_id=block.id)
            else:
                en_seen[key] = block.id
            if len(block.cn) > 100 and len(text) < len(block.cn) * 0.30:
                add("integrity", "warn", "SUSPECTED_TRUNCATION",
                    "疑似截断漏译：英文长度不足中文 30%", block_id=block.id)
            qc = self.qc.check(text, cn=block.cn, block_id=block.id)
            for finding in qc.findings:
                if finding.code in {"Q003", "Q004", "Q005", "Q008"}:
                    add("integrity", finding.level, finding.code, finding.message,
                        block_id=block.id, detail=finding.before)

        # 4) 流程证据
        for block in ws.blocks:
            if block.parked:
                add("evidence", "warn", "PARKED", "等待答复（parked），阻断落稿",
                    block_id=block.id)
            elif not block.confirmed:
                add("evidence", "warn", "UNCONFIRMED", "尚未人工确认",
                    block_id=block.id)
            for op in block.opinions:
                if op.apply_result == "guard_rejected" and (
                        op.decision is None or op.decision.action not in RESOLVED_ACTIONS):
                    add("evidence", "error", "GUARD_REJECTED",
                        f"被拦补丁待救援：{op.code or op.reason}", block_id=block.id,
                        detail=op.problem_span, upstream=True)
                if op.severity == "redline" and (
                        op.decision is None
                        or op.decision.action not in RESOLVED_ACTIONS):
                    add("evidence", "error", "REDLINE_OPEN",
                        f"红线意见未决定：{op.code or op.reason}", block_id=block.id,
                        upstream=True)

        # 5) 规范命中
        for block in ws.blocks:
            qc = self.qc.check(texts.get(block.id, block.en), cn=block.cn, block_id=block.id)
            for finding in qc.findings:
                if finding.code in {"Q001", "Q002", "Q003", "Q004", "Q005", "Q008"}:
                    continue  # 已由完整性/结构覆盖
                severity = "error" if finding.level == "error" else (
                    "warn" if finding.level == "warn" else "info")
                add("norms", severity, finding.code, finding.message,
                    block_id=block.id, detail=finding.suggestion)
        return out


_service: CheckupService | None = None


def get_checkup_service() -> CheckupService:
    global _service
    if _service is None:
        _service = CheckupService()
    return _service
