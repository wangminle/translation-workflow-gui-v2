/**
 * M4/M5 接口客户端：发布门禁与批准、AI 提案、端点防呆、审计扩展、Word/Excel 往返、注意力度量。
 *
 * 与 ./client.ts 共用同一个 request 封装与 API_BASE；这里只放 M4/M5 新增的调用，
 * 避免 M0–M3 的客户端随里程碑膨胀。
 */
import { request } from "./client";
import type { AuditCategory, AuditEntry, AuditIntegrity, Draft, ExportFile } from "./types";

const json = (body: unknown): RequestInit => ({
  method: "POST", body: JSON.stringify(body),
});

function unitPath(wid: string, unitId: string): string {
  const encoded = unitId.split("/").map(encodeURIComponent).join("/");
  return "/workspaces/" + encodeURIComponent(wid) + "/units/" + encoded;
}

// ---------------- 4.6 审计扩展 ----------------

export const auditApi = {
  list: (params: Record<string, string>) => {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "")).toString();
    return request<AuditEntry[]>("/audit" + (qs ? "?" + qs : ""));
  },
  categories: () => request<AuditCategory[]>("/audit/categories"),
  integrity: () => request<AuditIntegrity>("/audit/integrity"),
  context: (id: number, around = 5) =>
    request<AuditEntry[]>(`/audit/${id}/context?around=${around}`),
};

// ---------------- 4.4 / 4.5 发布门禁与批准 ----------------

export type GateLevel = "pass" | "warn" | "fail";

export interface GateItem {
  id: string;
  tool: string;
  level: GateLevel;
  blocks_approval?: boolean;
  message: string;
  unit_id?: string | null;
  block_id?: string | null;
  file?: string;
}

export interface GateGroup {
  tool: string;
  label: string;
  ok: boolean;
  exit_code: number | null;
  duration_ms: number;
  summary: string;
  items: GateItem[];
}

export interface ApprovalFile {
  path: string;
  role: string;
  sha256: string;
  current_sha256: string;
  ok: boolean;
}

export interface ApprovalStatus {
  exists: boolean;
  valid: boolean;
  approver: string;
  basis: string;
  date: string;
  approval_path: string;
  approval_sha256: string;
  files: ApprovalFile[];
  problems: string[];
}

export interface GateReport {
  workspace_id: string;
  target: string;
  kind: string;
  track: string;
  generated_at: string;
  ok: boolean;
  pass_count: number;
  warn_count: number;
  fail_count: number;
  groups: GateGroup[];
  approval: ApprovalStatus | null;
  errors: string[];
  // WARN 清单的内容指纹；批准时原样带回，服务端据此确认签收理由对应的就是这份告警。
  warn_fingerprint?: string;
}

export interface ReleaseTargetStatus {
  key: string; kind: string; exists: boolean; valid: boolean; stale: boolean;
}

export interface ReleaseStatusResponse {
  target: string | null;
  approval: ApprovalStatus | null;
  stale: boolean;
  gate_ok: boolean | null;
  targets: ReleaseTargetStatus[];
}

export interface ReleaseTarget {
  key: string;
  label: string;
  kind: "volume" | "unit";
  unit_count: number;
}

export interface ReleaseTargets {
  workspace_id: string;
  book_slug: string;
  book_name: string;
  track: string;
  readonly: boolean;
  batch_kind: string;
  targets: ReleaseTarget[];
}

export interface WarnAcknowledgement {
  id: string;
  reason: string;
}

export const releaseApi = {
  targets: (wid: string) => request<ReleaseTargets>(`/workspaces/${wid}/release/targets`),
  report: (wid: string, target: string) =>
    request<GateReport>(`/workspaces/${wid}/release/gate?target=${encodeURIComponent(target)}`),
  run: (wid: string, target: string) =>
    request<GateReport>(`/workspaces/${wid}/release/gate`, json({ target })),
  status: (wid: string, target?: string) =>
    request<ReleaseStatusResponse>(
      `/workspaces/${wid}/release/status${target ? "?target=" + encodeURIComponent(target) : ""}`),
  // target 是服务端的查询参数（release.py 的 target: str），放进 JSON body 会被 422 拒绝。
  approve: (wid: string, target: string, body: {
    approver: string; basis: string; acknowledgements: WarnAcknowledgement[];
    warn_fingerprint?: string;
  }) => request<{ ok: boolean; approval: ApprovalStatus; report: GateReport }>(
    `/workspaces/${wid}/release/approve?target=${encodeURIComponent(target)}`, json(body)),
  export: (wid: string, target: string, body: { path: string }) =>
    request<{ files: ExportFile[]; verification: { ok: boolean; paragraphs: number; problems: string[] };
      approval_sha256: string }>(
      `/workspaces/${wid}/release/export?target=${encodeURIComponent(target)}`, json(body)),
};

// ---------------- 4.1 / 4.2 人工标记、AI 提案与端点防呆 ----------------

export type MarkKind = "missing" | "mistranslation" | "term";
export type ProposalKind = "gap_fill" | "block_rerun" | "patch_retry" | "align_suggest";

export interface BlockMark {
  block_id: string; kind: MarkKind; note: string; actor: string;
  created_at: string; updated_at: string;
}

export interface AiProposal {
  id: string; workspace_id: string; unit_id: string; block_id: string; job_id: string;
  kind: ProposalKind | string; endpoint: string; status: string; instruction: string;
  base_rev: number; base_output_version: string; base_draft_sha256: string;
  lease_generation: number; result_text: string; result_json: Record<string, unknown>;
  error: string; actor: string; created_at: string; updated_at: string; still_current: boolean;
}

export interface EndpointStatus {
  production_unlocked: boolean;
  unlocked_by: string;
  unlocked_reason: string;
  unlocked_until: string;
  confirm_phrase: string;
}

export const aiApi = {
  marks: {
    list: (wid: string, unitId: string) => request<BlockMark[]>(`${unitPath(wid, unitId)}/marks`),
    set: (wid: string, unitId: string, body: { block_id: string; kind: MarkKind; note: string }) =>
      request<BlockMark>(`${unitPath(wid, unitId)}/marks`, { method: "PUT", body: JSON.stringify(body) }),
    clear: (wid: string, unitId: string, blockId: string) =>
      request<{ removed: boolean }>(`${unitPath(wid, unitId)}/marks/${encodeURIComponent(blockId)}`,
        { method: "DELETE" }),
  },
  endpoint: {
    status: (wid: string) => request<EndpointStatus>(`/workspaces/${wid}/ai/endpoint`),
    unlock: (wid: string, body: { confirm_phrase: string; reason: string; unlock_minutes: number }) =>
      request<EndpointStatus>(`/workspaces/${wid}/ai/endpoint/unlock`, json(body)),
    lock: (wid: string) => request<EndpointStatus>(`/workspaces/${wid}/ai/endpoint/lock`, json({})),
  },
  proposals: {
    list: (wid: string, unitId: string, blockId?: string) =>
      request<AiProposal[]>(`${unitPath(wid, unitId)}/proposals${blockId ? "?block_id=" + encodeURIComponent(blockId) : ""}`),
    request: (wid: string, unitId: string, body: {
      block_id: string; kind: ProposalKind; instruction?: string; old_text?: string; endpoint?: string;
      opinion_id?: string;
    }) => request<AiProposal>(`${unitPath(wid, unitId)}/proposals`, json(body)),
    adopt: (wid: string, unitId: string, proposalId: string, body: {
      base_rev: number; base_output_version: string; edited_text?: string | null;
    }) => request<{ draft: Draft; proposal: AiProposal }>(
      `${unitPath(wid, unitId)}/proposals/${encodeURIComponent(proposalId)}/adopt`, json(body)),
    discard: (wid: string, unitId: string, proposalId: string) =>
      request<AiProposal>(`${unitPath(wid, unitId)}/proposals/${encodeURIComponent(proposalId)}/discard`,
        json({})),
  },
  alignment: {
    suggest: (wid: string, unitId: string, body: { block_id: string; endpoint?: string }) =>
      request<AiProposal>(`${unitPath(wid, unitId)}/alignment/suggest`, json(body)),
    confirm: (wid: string, unitId: string, body: {
      block_id: string; groups?: { cn_ids: number[]; en_ids: number[] }[];
      method?: "manual" | "ai_confirmed"; source_proposal_id?: string;
    }) => request<{ block_id: string; groups: unknown; align_status: string }>(
      `${unitPath(wid, unitId)}/alignment/confirm`, json(body)),
    clear: (wid: string, unitId: string, blockId: string) =>
      request<{ removed: boolean }>(`${unitPath(wid, unitId)}/alignment/${encodeURIComponent(blockId)}`,
        { method: "DELETE" }),
  },
};

// ---------------- 5.1 / 5.2 / 5.3 Word / Excel 双向往返 ----------------

export interface ExchangeFile { kind: string; name: string; path: string; sha256: string; bytes: string }

export interface DocxComment { id: string; author: string; date: string; text: string }

export interface WordProposal {
  id: string;
  kind: "replace" | "split_merge" | "comment" | "move_request" | string;
  block_id: string | null;
  base_text: string;
  current_text: string;
  new_text: string;
  summary: string;
  comments: DocxComment[];
  conflict: boolean;
  status: string;
  decided_by: string;
  decided_at: string;
  parts: unknown[];
}

export interface WordImportReport {
  import_id: string; workspace_id: string; unit_id: string; filename: string; file_sha256: string;
  rows: number; matched: number; unmatched: number; split_rows: number;
  proposals: WordProposal[]; warnings: string[]; generated_at: string;
}

export interface SheetProposal {
  id: string; block_id: string; e_id: string; kind: "note" | "replace" | string; text: string;
  sentence_no?: number | null;
  loc_key: string; conflict: boolean; status: string; decided_by: string; decided_at: string;
}

export interface SheetImportReport {
  import_id: string; workspace_id: string; unit_id: string; filename: string; file_sha256: string;
  rows: number; accepted_rows: number; rejected_rows: number; unread_rows: number;
  rejected: { loc_key: string | null; reason: string | null }[];
  rejected_all: boolean; proposals: SheetProposal[]; warnings: string[]; generated_at: string;
}

export interface ExchangeDecisionResult {
  proposal: string; action: string; status: string;
  draft?: Draft; comment?: Record<string, unknown>; conflict?: boolean;
}

export const exchangeApi = {
  word: {
    export: (wid: string, unitId: string) =>
      request<{ file: ExchangeFile; insertions: number; deletions: number; comments: number; rows: number }>(
        `${unitPath(wid, unitId)}/exchange/word/export`, { method: "POST" }),
    import: (wid: string, unitId: string, file: File) => {
      const form = new FormData();
      form.append("file", file);
      return request<WordImportReport>(`${unitPath(wid, unitId)}/exchange/word/import`, { method: "POST", body: form });
    },
    list: (wid: string, unitId: string) =>
      request<WordImportReport[]>(`${unitPath(wid, unitId)}/exchange/word/imports`),
    decide: (wid: string, unitId: string, importId: string, proposalId: string,
             body: { action: "accept" | "reject" | "edit"; text?: string }) =>
      request<ExchangeDecisionResult>(
        `${unitPath(wid, unitId)}/exchange/word/imports/${encodeURIComponent(importId)}/proposals/${encodeURIComponent(proposalId)}`,
        json(body)),
  },
  sheet: {
    export: (wid: string, unitId: string) =>
      request<{ files: ExchangeFile[] }>(`${unitPath(wid, unitId)}/exchange/sheet/export`, { method: "POST" }),
    import: (wid: string, unitId: string, file: File, productPath = "") => {
      const form = new FormData();
      form.append("file", file);
      if (productPath) form.append("product_path", productPath);
      return request<SheetImportReport>(`${unitPath(wid, unitId)}/exchange/sheet/import`, { method: "POST", body: form });
    },
    list: (wid: string, unitId: string) =>
      request<SheetImportReport[]>(`${unitPath(wid, unitId)}/exchange/sheet/imports`),
    decide: (wid: string, unitId: string, importId: string, proposalId: string,
             body: { action: "accept" | "reject" | "edit"; text?: string }) =>
      request<ExchangeDecisionResult>(
        `${unitPath(wid, unitId)}/exchange/sheet/imports/${encodeURIComponent(importId)}/proposals/${encodeURIComponent(proposalId)}`,
        json(body)),
  },
};

// ---------------- 5.5 注意力度量 ----------------

export interface AttentionMetricRow {
  metric: string;
  label: string;
  unit: string;
  target: string;
  n: number;
  total: number;
  avg: number;
  peak: number;
  value: number | null;
  source: "events" | "derived";
}

export interface AttentionReport {
  since: string;
  enabled: boolean;
  metrics: AttentionMetricRow[];
  card: Record<string, number | null>;
}

export const attentionApi = {
  report: (since?: string) =>
    request<AttentionReport>("/attention/report" + (since ? "?since=" + encodeURIComponent(since) : "")),
  log: (body: { metric: string; value: number; context?: Record<string, unknown> }) =>
    request<{ id: number; accepted: boolean; enabled: boolean }>("/attention/events", json(body)),
};
