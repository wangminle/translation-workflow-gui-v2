export type Track = "ledger" | "legacy";
export type Severity = "redline" | "normal" | "hint";
export type BlockKind = "title" | "body" | "footer";
export type StepKey = "step1" | "step2" | "step3" | "step4";
export type StepSource = "jsonl" | "step_json" | "markdown" | "none";
export interface StepIssue { id: string; level: string; detail: string }
/** 某一块在 Step 1～4 的只读历史快照：后端只读装配，前端只展示、不可写。 */
export interface BlockStepSnapshot {
  step: StepKey;
  en: string;
  available: boolean;
  source: StepSource;
  output_version: string;
  model: string;
  ts: string;
  /** 章节说明里点名了本块的条目（块 ID / 正文段序）。 */
  notes: string[];
  /** 该步自动质检的告警。 */
  issues: StepIssue[];
  /** 章节说明没有点名、但引用的词句正好是本步改动处的条目。 */
  related: string[];
}

export interface SentenceGroup {
  cn_ids: number[];
  en_ids: number[];
  cn_text: string;
  en_text: string;
  step3_en_text?: string;
  status: "exact" | "grouped" | "pending";
  ratio: string;
}

export interface Decision {
  id: string;
  block_id: string;
  opinion_id: string;
  action: "accept" | "reject" | "query" | "partial";
  note: string;
  replacement?: string | null;
  actor: string;
  created_at: string;
}

export interface Opinion {
  id: string;
  block_id: string;
  sent_no?: number | null;
  e_id: string;
  code: string;
  layer: number;
  severity: Severity;
  reason: string;
  note: string;
  problem_span: string;
  before: string;
  after: string;
  apply_result: "applied" | "partially_applied" | "not_applied" | "guard_rejected" | "pending";
  requires_explicit: boolean;
  patch_rejected: boolean;
  decision?: Decision | null;
}

export interface Block {
  id: string;
  source_id?: string | null;
  seq: number;
  kind: BlockKind;
  cn: string;
  en_step3: string;
  en: string;
  en_spans: [number, number][];
  cn_sentences: string[];
  en_sentences: string[];
  // 当前生效稿（有草稿按草稿，否则按磁盘 Step4）的切句结果；句组确认按这一列校验。
  effective_en_sentences?: string[];
  groups: SentenceGroup[];
  align_status: "ok" | "pending";
  align_reason?: string | null;
  origin_page?: number | null;
  fingerprint: string;
  output_version: string;
  opinions: Opinion[];
  // Step 1～4 的只读历史快照；缺步的旧批次没有对应键。
  steps?: Partial<Record<StepKey, BlockStepSnapshot>>;
  confirmed: boolean;
  parked: boolean;
  has_draft: boolean;
  draft_rev: number;
  state: "generated" | "verified" | "confirmed" | "blocked" | "parked" | "pending";
  stale_reasons: string[];
}

export interface UnitStats {
  total: number; bodies: number; titles: number; generated: number; verified: number;
  confirmed: number; pending_confirm: number; blocked: number; parked: number;
  redline_open: number; guard_open: number; pending_alignment: number; drafts: number;
  opinions: number; opinions_open: number; coverage: number; next_block_id?: string | null;
}

export interface ContractCheck { key: string; ok: boolean; message: string }
export interface GlossaryHit {
  term: string; expected: string; applied: boolean; block_ids: string[];
  note: string; suspect_spelling: boolean;
}

export interface UnitWorkspace {
  workspace_id: string; book_slug: string; book_name: string; batch_root: string;
  batch_kind: string; track: Track; readonly: boolean; unit_id: string; volume: string;
  name: string; label: string; candidate: string; structure_revision: number;
  pipeline_version: string; step4_path: string; step3_path: string; review_json: string;
  cert_sha256: string; step4_sha256: string; human_review: boolean; output_version: string;
  blocks: Block[]; opinions: Opinion[]; stats: UnitStats; glossary: GlossaryHit[];
  contract: ContractCheck[]; warnings: string[]; generated_at: string;
  /** 本单元至少有一块可用的历史步骤；前端据此把缺步的标签置灰。 */
  available_steps?: StepKey[];
  /** 章节级的复核 / 易读性说明原文，供弹层按需展开。 */
  step_notes?: Record<string, string>;
  /** 每个步骤的主要文本来源。 */
  step_sources?: Record<string, string>;
}

export interface WorkspaceInfo {
  id: string; path: string; book_slug: string; book_name: string;
  batch_kind: "production" | "test" | "archive" | "unknown";
  track?: Track | null; readonly: boolean; unit_count: number; stats: UnitStats;
  last_opened_at?: string | null; position?: ReadingPosition | null;
  scan_error?: string | null; batch_date: string;
}

export interface ReadingPosition {
  unit_id: string; block_id: string; unit_name: string; updated_at: string;
}

export interface UnitSummary {
  unit_id: string; volume: string; name: string; label: string; step4_path: string;
  candidate: string; blocks: number; opinions: number; stats: UnitStats; track: Track;
}

export interface WorkspaceDetail {
  info: WorkspaceInfo; volumes: string[]; units: UnitSummary[];
  daily_target: number; today_confirmed: number; last_position?: ReadingPosition | null;
}

export interface CheckupItem {
  category: "structure" | "alignment" | "integrity" | "evidence" | "norms";
  severity: "error" | "warn" | "info";
  code: string; block_id?: string | null; unit_id: string; unit_name: string;
  message: string; detail: string; is_upstream_defect: boolean;
}

export interface CheckupReport {
  workspace_id: string; generated_at: string;
  summary: { total: number; error: number; warn: number; info: number; by_category: Record<string, number> };
  items: CheckupItem[];
}

export interface Draft {
  workspace_id: string; unit_id: string; block_id: string; text: string; rev: number;
  base_rev: number; base_output_version: string; status: string; actor: string;
  updated_at: string; created_at: string;
}

export interface ConflictSide { rev: number; text: string; sha256: string; updated_at: string }
export interface ConflictPayload {
  code: string; message: string; base: ConflictSide; disk: ConflictSide;
  draft: ConflictSide; block_id: string; unit_id: string;
}

export interface Comment {
  id: string; block_id: string; kind: string; body: string; anchor_text: string;
  sentence_no?: number | null; parent_id?: string | null; status: string;
  actor: string; created_at: string; resolved_at?: string | null;
}

export interface Confirmation {
  id: string; block_id: string; fingerprint: string; kind: string; actor: string;
  created_at: string; group_id?: string | null;
}

export interface QCFinding {
  code: string; level: "error" | "warn" | "hint"; message: string;
  span: [number, number]; before: string; suggestion: string; rule: string;
}
export interface QCResponse {
  block_id?: string | null; findings: QCFinding[]; error_count: number;
  warn_count: number; blocked: boolean; elapsed_ms: number;
}

export interface CandidateCard {
  candidate: string; label: string; score: number; redline_hits: number;
  step2_fixes: number; selected: boolean; selectable: boolean; reason: string;
  step4_path: string;
}
export interface CandidateBlock {
  block_id: string; cn: string; texts: Record<string, string>;
  sentences: Record<string, string[]>;
  diffs: Record<string, [number, number][]>;
}
export interface CandidateReport {
  unit_id: string; unit_name: string; cards: CandidateCard[];
  blocks: CandidateBlock[]; warning: string;
}

export interface PreflightCheck {
  key: string; label: string; ok: boolean; message: string; blocking: boolean;
  details: Record<string, unknown>;
}
export interface PreflightReport {
  workspace_id: string; unit_id: string; ok: boolean; checks: PreflightCheck[];
  confirmed: number; total: number; gaps: string[]; warnings: string[];
  generated_at: string;
}

export interface JobStep {
  key: string; label: string;
  status: "pending" | "running" | "ok" | "failed" | "skipped" | "interrupted";
  started_at?: string | null; finished_at?: string | null; detail: string; log_tail: string;
}
export interface Job {
  id: string; workspace_id: string; unit_id: string; kind: string;
  status: "queued" | "running" | "succeeded" | "failed" | "interrupted";
  params: Record<string, unknown>; steps: JobStep[]; result: Record<string, unknown>;
  error: string; actor: string; created_at: string;
  started_at?: string | null; finished_at?: string | null;
}

export interface ExportFile { kind: string; name: string; path: string; sha256: string; bytes: string }
export interface ExportResult {
  export_dir: string; files: ExportFile[]; warnings: string[]; created_at: string;
}

export interface SearchHit {
  block_id: string; unit_id: string; unit_name: string;
  field: "cn" | "en" | "id"; snippet: string; offset: number;
}
export interface SearchResponse { query: string; total: number; hits: SearchHit[]; truncated: boolean }

export interface AuditEntry {
  id: number; ts: string; actor: string; action: string; workspace_id: string;
  unit_id: string; block_id: string;
  detail: Record<string, unknown>; result: string;
  category?: string | null; category_label?: string; summary?: string; chained?: boolean;
}

export interface AuditCategory {
  key: string; label: string; count: number; high_sensitivity: boolean;
}

export interface AuditIntegrity {
  ok: boolean; checked: number; total: number;
  first_break: { id: number; ts: string; action: string } | null;
}
