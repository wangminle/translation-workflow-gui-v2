"""领域模型：双轨统一的可编辑单元、四维状态投影与请求/响应契约。

块身份只用稳定锚点：台账轨 `U\\d+-P\\d+(\\.\\d+)*`，旧批次轨 `[[P0001:指纹]]`。
展示序号 `seq` 可变，任何持久化记录都必须绑定块 ID 与文本指纹。
"""
from __future__ import annotations

import hashlib
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Track = Literal["ledger", "legacy"]
BlockKind = Literal["title", "body", "footer"]
AlignStatus = Literal["ok", "pending"]
ApplyResult = Literal["applied", "partially_applied", "not_applied", "guard_rejected", "pending"]
Severity = Literal["redline", "normal", "hint"]
BatchKind = Literal["production", "test", "archive", "unknown"]
UnitState = Literal["generated", "verified", "confirmed", "blocked", "parked", "pending"]


class Model(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class SentenceItem(Model):
    cn: str = ""
    en: str = ""
    e_id: str = ""


class SentenceGroup(Model):
    cn_ids: list[int] = Field(default_factory=list)
    en_ids: list[int] = Field(default_factory=list)
    cn_text: str = ""
    en_text: str = ""
    step3_en_text: str = ""
    status: Literal["exact", "grouped", "pending"] = "exact"
    ratio: str = ""

    def label(self) -> str:
        cn = ", ".join(f"S{i:02d}" for i in self.cn_ids) or "S—"
        en = ", ".join(f"E{i}" for i in self.en_ids) or "E—"
        return f"{cn} ↔ {en} · {len(self.cn_ids)}:{len(self.en_ids)}"


class Opinion(Model):
    id: str
    block_id: str
    sent_no: int | None = None
    e_id: str = ""
    code: str = ""
    layer: int = 4
    severity: Severity = "normal"
    reason: str = ""
    note: str = ""
    problem_span: str = ""
    before: str = ""
    after: str = ""
    apply_result: ApplyResult = "pending"
    requires_explicit: bool = False
    patch_rejected: bool = False
    decision: "Decision | None" = None


REDLINE_CODES = {"1.1.1", "1.1.3"}


def opinion_severity(code: str, *, patch_rejected: bool = False) -> Severity:
    if patch_rejected or code in REDLINE_CODES:
        return "redline"
    if code.startswith("1.") or code.startswith("2."):
        return "normal"
    return "hint"


def opinion_requires_explicit(code: str, *, patch_rejected: bool = False) -> bool:
    """红线意见与被拦补丁强制逐条处置；其余一般意见随段确认记为已阅。"""
    return bool(patch_rejected or code in REDLINE_CODES)


class Block(Model):
    id: str
    source_id: str | None = None
    seq: int = 0
    kind: BlockKind = "body"
    cn: str = ""
    en_step3: str = ""
    en: str = ""
    en_spans: list[list[int]] = Field(default_factory=list)
    cn_sentences: list[str] = Field(default_factory=list)
    en_sentences: list[str] = Field(default_factory=list)
    groups: list[SentenceGroup] = Field(default_factory=list)
    align_status: AlignStatus = "ok"
    align_reason: str | None = None
    origin_page: int | None = None
    fingerprint: str = ""
    output_version: str = ""
    opinions: list[Opinion] = Field(default_factory=list)
    # 以下字段由服务端按数据库投影填充
    confirmed: bool = False
    parked: bool = False
    has_draft: bool = False
    draft_rev: int = 0
    state: UnitState = "pending"
    stale_reasons: list[str] = Field(default_factory=list)

    @property
    def is_title(self) -> bool:
        return self.kind == "title"

    def text_fingerprint(self, text: str | None = None) -> str:
        value = self.en if text is None else text
        return hashlib.sha256(value.encode("utf-8")).hexdigest()


class UnitStats(Model):
    total: int = 0
    bodies: int = 0
    titles: int = 0
    generated: int = 0
    verified: int = 0
    confirmed: int = 0
    pending_confirm: int = 0
    blocked: int = 0
    parked: int = 0
    redline_open: int = 0
    guard_open: int = 0
    pending_alignment: int = 0
    drafts: int = 0
    opinions: int = 0
    opinions_open: int = 0
    coverage: float = 0.0
    next_block_id: str | None = None


class ContractCheck(Model):
    key: str
    ok: bool
    message: str = ""


class GlossaryHit(Model):
    term: str
    expected: str
    found: str | None = None
    applied: bool = False
    block_ids: list[str] = Field(default_factory=list)
    note: str = ""
    suspect_spelling: bool = False


class UnitWorkspace(Model):
    workspace_id: str
    book_slug: str
    book_name: str
    batch_root: str
    batch_kind: BatchKind = "unknown"
    track: Track = "legacy"
    readonly: bool = True
    unit_id: str
    volume: str = ""
    name: str
    label: str = ""
    candidate: str = ""
    structure_revision: int = 0
    pipeline_version: str = ""
    step4_path: str = ""
    step3_path: str = ""
    review_json: str = ""
    cert_sha256: str = ""
    step4_sha256: str = ""
    ledger_events_sha256: str = ""
    human_review: bool = False
    output_version: str = ""
    blocks: list[Block] = Field(default_factory=list)
    opinions: list[Opinion] = Field(default_factory=list)
    stats: UnitStats = Field(default_factory=UnitStats)
    glossary: list[GlossaryHit] = Field(default_factory=list)
    contract: list[ContractCheck] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: str = ""

    def block(self, block_id: str) -> Block | None:
        return next((b for b in self.blocks if b.id == block_id), None)


class WorkspaceInfo(Model):
    id: str
    path: str
    book_slug: str
    book_name: str
    batch_kind: BatchKind = "unknown"
    track: Track | None = None
    readonly: bool = True
    registered: bool = True
    unit_count: int = 0
    stats: UnitStats = Field(default_factory=UnitStats)
    last_opened_at: str | None = None
    position: "ReadingPosition | None" = None
    scan_error: str | None = None
    batch_date: str = ""


class UnitSummary(Model):
    unit_id: str
    volume: str = ""
    name: str
    label: str = ""
    step4_path: str = ""
    candidate: str = ""
    blocks: int = 0
    opinions: int = 0
    stats: UnitStats = Field(default_factory=UnitStats)
    track: Track = "legacy"


class ReadingPosition(Model):
    unit_id: str = ""
    block_id: str = ""
    unit_name: str = ""
    updated_at: str = ""


class WorkspaceDetail(Model):
    info: WorkspaceInfo
    volumes: list[str] = Field(default_factory=list)
    units: list[UnitSummary] = Field(default_factory=list)
    daily_target: int = 12
    today_confirmed: int = 0
    last_position: ReadingPosition | None = None


class CheckupItem(Model):
    category: Literal[
        "structure", "alignment", "integrity", "evidence", "norms"
    ]
    severity: Literal["error", "warn", "info"] = "warn"
    code: str
    block_id: str | None = None
    unit_id: str = ""
    unit_name: str = ""
    message: str
    detail: str = ""
    is_upstream_defect: bool = False


class CheckupSummary(Model):
    total: int = 0
    error: int = 0
    warn: int = 0
    info: int = 0
    by_category: dict[str, int] = Field(default_factory=dict)


class CheckupReport(Model):
    workspace_id: str
    generated_at: str = ""
    summary: CheckupSummary = Field(default_factory=CheckupSummary)
    items: list[CheckupItem] = Field(default_factory=list)


# ---------------- 编辑与裁决 ----------------


class Draft(Model):
    workspace_id: str
    unit_id: str
    block_id: str
    text: str = ""
    rev: int = 1
    base_rev: int = 0
    base_output_version: str = ""
    status: Literal["active", "committed", "archived", "conflict"] = "active"
    actor: str = ""
    updated_at: str = ""
    created_at: str = ""


class DraftPutRequest(Model):
    text: str
    base_rev: int = 0
    base_output_version: str = ""
    client_draft_id: str = ""
    mode: Literal["group", "paragraph"] = "group"


class ConflictSide(Model):
    rev: int = 0
    text: str = ""
    sha256: str = ""
    updated_at: str = ""


class ConflictPayload(Model):
    code: str = "DRAFT_CONFLICT"
    message: str
    base: ConflictSide
    disk: ConflictSide
    draft: ConflictSide
    block_id: str
    unit_id: str


class DraftResponse(Model):
    draft: Draft
    conflict: ConflictPayload | None = None


class DraftResolveRequest(Model):
    strategy: Literal["keep_disk", "keep_draft", "merged"]
    merged_text: str | None = None
    base_rev: int = 0


class DecisionRequest(Model):
    block_id: str
    opinion_id: str
    action: Literal["accept", "reject", "query", "partial"]
    note: str = ""
    replacement: str | None = None


class Decision(Model):
    id: str
    workspace_id: str
    unit_id: str
    block_id: str
    opinion_id: str
    action: str
    note: str = ""
    replacement: str | None = None
    actor: str = ""
    created_at: str = ""
    opinion_sha256: str = ""


class CommentCreate(Model):
    block_id: str
    kind: Literal[
        "objection", "query_source", "query_term", "idiom", "supplement", "source_pending", "structure"
    ] = "supplement"
    body: str
    anchor_text: str = ""
    sentence_no: int | None = None
    parent_id: str | None = None


class Comment(Model):
    id: str
    workspace_id: str
    unit_id: str
    block_id: str
    kind: str
    body: str
    anchor_text: str = ""
    sentence_no: int | None = None
    parent_id: str | None = None
    status: Literal["open", "resolved", "needs_reattach"] = "open"
    actor: str = ""
    created_at: str = ""
    resolved_at: str | None = None
    resolved_by: str | None = None


class CommentPatch(Model):
    body: str | None = None
    status: Literal["open", "resolved", "needs_reattach"] | None = None


class ConfirmRequest(Model):
    mode: Literal["single", "range"] = "single"
    block_ids: list[str] = Field(default_factory=list)
    note: str = ""
    # 评审者实际看到的正文；服务端只对这段文本签指纹，防止后台刷新后签了没看过的稿。
    seen_texts: dict[str, str] = Field(default_factory=dict)


class Confirmation(Model):
    id: str
    workspace_id: str
    unit_id: str
    block_id: str
    kind: str = "single"
    fingerprint: str
    actor: str = ""
    created_at: str = ""
    invalidated_at: str | None = None
    invalid_reason: str | None = None
    group_id: str | None = None


class ConfirmResponse(Model):
    confirmed: list[Confirmation] = Field(default_factory=list)
    invalidated: list[Confirmation] = Field(default_factory=list)
    blocked: list[dict[str, str]] = Field(default_factory=list)
    stats: UnitStats = Field(default_factory=UnitStats)


class ParkRequest(Model):
    block_id: str
    parked: bool = True
    reason: str = ""


class QCRequest(Model):
    text: str
    block_id: str | None = None


class QCFinding(Model):
    code: str
    level: Literal["error", "warn", "hint"] = "warn"
    message: str
    span: list[int] = Field(default_factory=list)
    before: str = ""
    suggestion: str = ""
    rule: str = ""


class QCResponse(Model):
    block_id: str | None = None
    findings: list[QCFinding] = Field(default_factory=list)
    error_count: int = 0
    warn_count: int = 0
    blocked: bool = False
    elapsed_ms: float = 0.0


class CandidateCard(Model):
    candidate: str
    label: str
    score: float = 0.0
    redline_hits: int = 0
    step2_fixes: int = 0
    selected: bool = False
    selectable: bool = True
    reason: str = ""
    step4_path: str = ""


class CandidateBlock(Model):
    block_id: str
    cn: str = ""
    texts: dict[str, str] = Field(default_factory=dict)
    sentences: dict[str, list[str]] = Field(default_factory=dict)
    diffs: dict[str, list[list[int]]] = Field(default_factory=dict)


class CandidateReport(Model):
    unit_id: str
    unit_name: str
    cards: list[CandidateCard] = Field(default_factory=list)
    blocks: list[CandidateBlock] = Field(default_factory=list)
    warning: str = "排名不等于质量结论；红线未清零不可选为最佳。"


class BorrowRequest(Model):
    block_id: str
    from_candidate: str
    apply_to_draft: bool = True
    source_sentence_no: int | None = None
    target_sentence_no: int | None = None
    expected_rev: int | None = None
    overwrite: bool = False


# ---------------- 落稿 ----------------


class PreflightCheck(Model):
    key: str
    label: str
    ok: bool
    message: str = ""
    blocking: bool = True
    details: dict[str, Any] = Field(default_factory=dict)


class PreflightReport(Model):
    workspace_id: str
    unit_id: str
    ok: bool
    checks: list[PreflightCheck] = Field(default_factory=list)
    confirmed: int = 0
    total: int = 0
    gaps: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: str = ""


class CommitRequest(Model):
    unit_id: str
    basis: str = ""
    reviewer: str = ""
    acknowledged_warnings: list[str] = Field(default_factory=list)
    title_confirmed: bool = False
    force_refresh: bool = False


class JobStep(Model):
    key: str
    label: str
    status: Literal["pending", "running", "ok", "failed", "skipped", "interrupted"] = "pending"
    started_at: str | None = None
    finished_at: str | None = None
    detail: str = ""
    log_tail: str = ""


class Job(Model):
    id: str
    workspace_id: str
    unit_id: str
    kind: str
    status: Literal["queued", "running", "succeeded", "failed", "interrupted"] = "queued"
    params: dict[str, Any] = Field(default_factory=dict)
    steps: list[JobStep] = Field(default_factory=list)
    result: dict[str, Any] = Field(default_factory=dict)
    error: str = ""
    actor: str = ""
    created_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None


class CommitPlan(Model):
    unit_id: str
    manifest_path: str
    changed_blocks: list[str] = Field(default_factory=list)
    unchanged: int = 0
    summary: str = ""
    backup_dir: str = ""


class ExportRequest(Model):
    kinds: list[str] = Field(default_factory=lambda: ["final_md"])
    unit_ids: list[str] = Field(default_factory=list)


class ExportResult(Model):
    export_dir: str
    files: list[dict[str, str]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    created_at: str = ""


class AuditEntry(Model):
    id: int
    ts: str
    actor: str
    action: str
    workspace_id: str = ""
    unit_id: str = ""
    block_id: str = ""
    detail: dict[str, Any] = Field(default_factory=dict)
    result: str = ""


class SearchHit(Model):
    block_id: str
    unit_id: str
    unit_name: str
    field: Literal["cn", "en", "id"]
    snippet: str = ""
    offset: int = 0


class SearchResponse(Model):
    query: str
    total: int = 0
    hits: list[SearchHit] = Field(default_factory=list)
    truncated: bool = False
