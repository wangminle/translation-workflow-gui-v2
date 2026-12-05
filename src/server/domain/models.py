"""领域模型：双轨统一的可编辑单元、四维状态投影与请求/响应契约。

块身份只用稳定锚点：台账轨 `U\\d+-P\\d+(\\.\\d+)*`，旧批次轨 `[[P0001:指纹]]`。
展示序号 `seq` 可变，任何持久化记录都必须绑定块 ID 与文本指纹。
"""
from __future__ import annotations

import hashlib
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr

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


StepKey = Literal["step1", "step2", "step3", "step4"]
StepSource = Literal["jsonl", "step_json", "markdown", "none"]


class StepIssue(Model):
    id: str = ""
    level: str = "warn"       # ok | warn | fail
    detail: str = ""


class BlockStepSnapshot(Model):
    """某一块在 Step 1～4 的只读历史快照：由后端只读装配，前端只展示、不可写。"""

    step: StepKey
    en: str = ""
    available: bool = False
    source: StepSource = "none"
    output_version: str = ""
    model: str = ""
    ts: str = ""
    # 章节说明里点名了本块的条目（块 ID / 正文段序）。
    notes: list[str] = Field(default_factory=list)
    # 该步自动质检的告警（*.md.step.json 的 blocks[].check.issues）。
    issues: list[StepIssue] = Field(default_factory=list)
    # 章节说明没有点名、但引用的词句出现在本步或上一步文本里的条目。
    related: list[str] = Field(default_factory=list)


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
    _alignment_evidence: str = PrivateAttr(default="")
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
    # 当前生效稿（有草稿按草稿，否则按磁盘 Step4）的切句结果；句组确认与对齐编辑器都以它为准。
    effective_en_sentences: list[str] = Field(default_factory=list)
    groups: list[SentenceGroup] = Field(default_factory=list)
    align_status: AlignStatus = "ok"
    align_reason: str | None = None
    origin_page: int | None = None
    fingerprint: str = ""
    output_version: str = ""
    opinions: list[Opinion] = Field(default_factory=list)
    # Step 1～4 的只读历史快照；缺步的旧批次不出现对应键。
    steps: dict[StepKey, BlockStepSnapshot] = Field(default_factory=dict)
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
    # 本单元至少有一块可用的历史步骤；前端据此把缺步的标签置灰。
    available_steps: list[StepKey] = Field(default_factory=list)
    # 章节级的复核 / 易读性说明原文，供弹层按需展开。
    step_notes: dict[str, str] = Field(default_factory=dict)
    # 每个步骤的主要文本来源，便于排查「为什么这一步是置灰的」。
    step_sources: dict[str, str] = Field(default_factory=dict)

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


class AuditRow(AuditEntry):
    """审计面板行：在原始记录之上投影类别、类别名与一句话摘要。"""

    category: str | None = None
    category_label: str = ""
    summary: str = ""
    chained: bool = False


class AuditCategory(Model):
    key: str
    label: str
    count: int = 0
    high_sensitivity: bool = False


class AuditMirrorIntegrity(Model):
    """WBS 3.13：runtime/audit/<date>.jsonl 与 SQLite 审计行的对账结果。"""

    ok: bool
    checked: int = 0
    missing: int = 0
    extra: int = 0
    mismatched: int = 0
    untracked: int = 0
    days: list[str] = Field(default_factory=list)
    first_issue: dict[str, Any] | None = None


class AuditIntegrity(Model):
    ok: bool
    checked: int
    total: int
    first_break: dict[str, Any] | None = None
    mirror: AuditMirrorIntegrity | None = None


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


# ---------------- M4：人工标记与 AI 提案 ----------------

MarkKind = Literal["missing", "mistranslation", "term"]
ProposalKind = Literal["gap_fill", "block_rerun", "patch_retry", "align_suggest"]
ProposalStatus = Literal[
    "queued", "running", "pending_review", "adopted", "discarded", "stale", "failed",
]


class BlockMark(Model):
    """审校人在某段显式标记的问题；只有标记过的段落才浮现 AI 补译入口。"""

    block_id: str
    kind: MarkKind
    note: str = ""
    actor: str = ""
    created_at: str = ""
    updated_at: str = ""


class BlockMarkRequest(Model):
    block_id: str
    kind: MarkKind
    note: str = ""


class AiProposal(Model):
    id: str
    workspace_id: str
    unit_id: str
    block_id: str
    job_id: str = ""
    kind: str
    endpoint: str = "test"
    status: str = "queued"
    instruction: str = ""
    base_rev: int = 0
    base_output_version: str = ""
    base_draft_sha256: str = ""
    lease_generation: int = 0
    result_text: str = ""
    result_json: dict[str, Any] = Field(default_factory=dict)
    error: str = ""
    actor: str = ""
    created_at: str = ""
    updated_at: str = ""
    # 服务端按当前草稿版本投影：still_current=True 表示可直接采纳。
    still_current: bool = True


class ProposalRequest(Model):
    block_id: str
    kind: ProposalKind = "gap_fill"
    instruction: str = ""
    # 缺口最小替换模式下由人给出需替换的原句片段（必须唯一出现）。
    old_text: str = ""
    endpoint: str = "test"
    # 局部重试针对的被拦补丁意见；留空时取该段第一条。
    opinion_id: str = ""


class AdoptProposalRequest(Model):
    # 采纳时必须带上审校者看到的草稿版本，服务端按乐观锁写入。
    base_rev: int = 0
    base_output_version: str = ""
    edited_text: str | None = None


class EndpointUnlockRequest(Model):
    """切换正式端点的硬防呆：管理员开关 + 手输确认短语 + 理由。"""

    confirm_phrase: str
    reason: str
    unlock_minutes: int = 30


class EndpointStatus(Model):
    production_unlocked: bool = False
    unlocked_by: str = ""
    unlocked_reason: str = ""
    unlocked_until: str = ""
    confirm_phrase: str = ""


class ProductionWriteStatus(Model):
    """WBS 3.8：生产写入闸门状态。"""

    admin_enabled: bool = False
    unlocked: bool = False
    unlocked_by: str = ""
    unlocked_reason: str = ""
    unlocked_until: str = ""
    confirm_phrase: str = ""
    production_roots: list[str] = Field(default_factory=list)
    # 管理员开关关闭时的固定说明；前端无需自己拼原因。
    locked_reason: str = ""


class ProductionUnlockRequest(Model):
    """解锁生产写入：管理员开关 + 手输确认短语 + 理由 + 有时限。"""

    confirm_phrase: str
    reason: str
    unlock_minutes: int = 30


class AttentionEvent(Model):
    metric: str
    value: float
    context: dict[str, Any] = Field(default_factory=dict)


# ---------------- M4.3：句组重对齐 ----------------

class GroupLink(Model):
    cn_ids: list[int] = Field(default_factory=list)
    en_ids: list[int] = Field(default_factory=list)


class AlignmentConfirmRequest(Model):
    block_id: str
    groups: list[GroupLink] = Field(default_factory=list)
    method: Literal["manual", "ai_confirmed"] = "manual"
    # 采纳 AI 建议时带上提案 ID，服务端只接受仍然有效的建议内容。
    source_proposal_id: str = ""


class AlignmentOverride(Model):
    block_id: str
    groups: list[GroupLink] = Field(default_factory=list)
    method: str = "manual"
    cn_sha256: str = ""
    en_count: int = 0
    # 确认时生效英文句列的指纹；句数相同但顺序或句界变了，覆盖即失效。
    en_sha256: str = ""
    source_proposal_id: str = ""
    actor: str = ""
    updated_at: str = ""


# ---------------- M4：发布门禁、批准签收与正式交付 ----------------

GateLevel = Literal["pass", "warn", "fail"]


class ReleaseTarget(Model):
    key: str
    label: str
    kind: Literal["volume", "unit"] = "volume"
    unit_count: int = 0


class ReleaseTargets(Model):
    workspace_id: str
    book_slug: str
    book_name: str
    track: str = "legacy"
    readonly: bool = False
    batch_kind: str = "unknown"
    targets: list[ReleaseTarget] = Field(default_factory=list)


class GateItem(Model):
    id: str
    tool: str
    level: GateLevel = "pass"
    blocks_approval: bool = True
    message: str
    unit_id: str | None = None
    block_id: str | None = None
    file: str = ""


class GateGroup(Model):
    tool: str
    label: str
    ok: bool = False
    exit_code: int | None = None
    duration_ms: float = 0.0
    summary: str = ""
    items: list[GateItem] = Field(default_factory=list)


class ApprovalFile(Model):
    path: str
    role: str = "file"
    sha256: str = ""
    current_sha256: str = ""
    ok: bool = False


class ApprovalStatus(Model):
    """批准状态的实时投影：每次由批准记录与当前磁盘指纹推导，不落布尔值。"""

    key: str
    approval_path: str
    exists: bool = False
    valid: bool = False
    approver: str = ""
    basis: str = ""
    date: str = ""
    approval_sha256: str = ""
    warnings_at_approval: list[str] = Field(default_factory=list)
    files: list[ApprovalFile] = Field(default_factory=list)
    finals: list[ApprovalFile] = Field(default_factory=list)
    problems: list[str] = Field(default_factory=list)
    ledger_track: bool = False
    # 台账交付证据的状态：ok / none / stale / blocked / corrupt；旧轨为 legacy，桥接未分类时为 unclassified。
    ledger_state: str = "unclassified"
    # 交付闸门给出的全部原因。
    ledger_reasons: list[str] = Field(default_factory=list)
    # 其中只说明「清单落后于台账」、生成交付批次即可解决的原因；其余原因一律阻断。
    ledger_regenerable: list[str] = Field(default_factory=list)
    # 批准有效性还依赖的证据路径（台账事件流、结构、交付批次）；供缓存指纹使用。
    evidence: list[str] = Field(default_factory=list)


class GateReport(Model):
    workspace_id: str
    target: str
    kind: str = "volume"
    track: str = "legacy"
    generated_at: str = ""
    ok: bool = False
    pass_count: int = 0
    warn_count: int = 0
    fail_count: int = 0
    groups: list[GateGroup] = Field(default_factory=list)
    approval: ApprovalStatus | None = None
    errors: list[str] = Field(default_factory=list)
    # WARN 清单的内容指纹。条目 ID 只由输出位置决定，告警换了内容 ID 也不变，
    # 所以签收理由必须绑定到审批人实际看到的这份内容上。
    warn_fingerprint: str = ""

    def all_items(self) -> list[GateItem]:
        return [item for group in self.groups for item in group.items]


class WarnAcknowledgement(Model):
    id: str
    reason: str


class ApproveRequest(Model):
    approver: str = ""
    basis: str = ""
    acknowledgements: list[WarnAcknowledgement] = Field(default_factory=list)
    # 审批人逐条签收时看到的那份门禁报告的 WARN 指纹；与服务端重跑的结果不一致即拒绝。
    warn_fingerprint: str = ""


class ApproveResult(Model):
    ok: bool
    approval: ApprovalStatus
    report: GateReport


class ReleaseExportRequest(Model):
    path: str = ""      # 批准记录中登记的源稿路径；留空时取首个 md


class ExportVerification(Model):
    ok: bool
    paragraphs: int = 0
    expected: int = 0
    problems: list[str] = Field(default_factory=list)


class ReleaseExportResult(Model):
    files: list[dict[str, str]] = Field(default_factory=list)
    verification: ExportVerification = Field(default_factory=ExportVerification)
    approval_sha256: str = ""
    export_dir: str = ""
    created_at: str = ""


class ReleaseStatus(Model):
    target: str | None = None
    approval: ApprovalStatus | None = None
    stale: bool = False
    gate_ok: bool | None = None
    targets: list[dict[str, Any]] = Field(default_factory=list)


# ---------------- M5：Word / Excel 双向往返 ----------------

class DocxComment(Model):
    id: str = ""
    author: str = ""
    initials: str = ""
    date: str = ""
    text: str = ""


class DocxRow(Model):
    index: int
    cn_text: str = ""
    en_final: str = ""            # 接受全部修订后的最终态
    revisions: list[dict[str, str]] = Field(default_factory=list)   # [{kind: eq|ins|del, text}]
    cn_revisions: list[dict[str, str]] = Field(default_factory=list)
    merged_with_next: bool = False
    comments: list[dict[str, Any]] = Field(default_factory=list)
    # 稳定块标识：导出稿左格书签里的块 ID（工作台导出的稿子才有），对块时优先于中文指纹。
    block_id: str = ""
    # 单栏稿顺序对齐的结果：对应块的中文指纹；两列稿为 None。
    block_hint: str | None = None


WordProposalKind = Literal["replace", "split_merge", "comment", "move_request"]


class WordProposal(Model):
    id: str
    kind: WordProposalKind = "replace"
    block_id: str | None = None
    base_text: str = ""            # 基线（step3 英文）
    current_text: str = ""         # 导入时网页里的当前有效稿（含草稿）
    new_text: str = ""
    summary: str = ""
    comments: list[DocxComment] = Field(default_factory=list)
    conflict: bool = False
    status: Literal["pending", "accepted", "rejected"] = "pending"
    decided_by: str = ""
    decided_at: str = ""
    parts: list[DocxRow] = Field(default_factory=list)


class WordImportReport(Model):
    import_id: str = ""
    workspace_id: str = ""
    unit_id: str = ""
    filename: str = ""
    file_sha256: str = ""
    rows: int = 0
    matched: int = 0
    unmatched: int = 0
    split_rows: int = 0
    # 原样回传的工作台批注数：它们已经在工作台里，不再生成待采纳提案。
    original_comments: int = 0
    proposals: list[WordProposal] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: str = ""


class SheetProposal(Model):
    id: str
    block_id: str
    e_id: str = ""
    kind: Literal["note", "replace"] = "note"
    text: str = ""
    loc_key: str = ""
    sentence_no: int | None = None
    conflict: bool = False
    status: Literal["pending", "accepted", "rejected"] = "pending"
    decided_by: str = ""
    decided_at: str = ""


class SheetImportReport(Model):
    import_id: str = ""
    workspace_id: str = ""
    unit_id: str = ""
    filename: str = ""
    file_sha256: str = ""
    rows: int = 0
    accepted_rows: int = 0
    rejected_rows: int = 0
    unread_rows: int = 0
    rejected: list[dict[str, Any]] = Field(default_factory=list)
    rejected_all: bool = False
    proposals: list[SheetProposal] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    generated_at: str = ""


class ExchangeDecision(Model):
    """外部 Word / 审核表提案的人工处置：accept 采纳、reject 驳回；text 为空时用提案自带文本。"""
    action: Literal["accept", "reject", "edit"]
    text: str | None = None

# ---------------- M5：注意力度量（WBS 3.11 / 5.5） ----------------

class AttentionEventRequest(Model):
    """本机埋点事件：只收指标名、数值与脱敏后的上下文，绝不带正文。"""

    metric: str
    value: float = 1.0
    context: dict[str, Any] = Field(default_factory=dict)


class AttentionEventResult(Model):
    id: int = 0
    accepted: bool = True
    enabled: bool = True


class AttentionMetric(Model):
    metric: str
    label: str = ""
    unit: str = ""
    target: str = ""
    n: int = 0
    total: float = 0
    avg: float = 0
    peak: float = 0
    value: float | None = None
    source: Literal["events", "derived"] = "events"


class AttentionReport(Model):
    since: str = ""
    enabled: bool = True
    metrics: list[AttentionMetric] = Field(default_factory=list)
    card: dict[str, float | str | None] = Field(default_factory=dict)
