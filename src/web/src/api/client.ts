import type {
  AuditEntry, CandidateReport, CheckupReport, Comment, Confirmation, ConflictPayload,
  Draft, ExportResult, GlossaryHit, Job, PreflightReport, QCResponse, SearchResponse,
  UnitWorkspace, WorkspaceDetail, WorkspaceInfo, ReadingPosition,
} from "./types";

const API = "/api/v1";
const ACTOR = "local-reviewer";

export class ApiError extends Error {
  status: number;
  code: string;
  details?: unknown;
  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
  asConflict(): ConflictPayload | null {
    if (this.status !== 409) return null;
    return (this.details as ConflictPayload) ?? null;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    "X-Actor": ACTOR,
    ...(init.body ? { "Content-Type": "application/json" } : {}),
    ...((init.headers as Record<string, string>) ?? {}),
  };
  const resp = await fetch(API + path, { ...init, headers });
  if (!resp.ok) {
    let code = "HTTP_" + resp.status;
    let message = resp.statusText || "请求失败";
    let details: unknown;
    try {
      const body = await resp.json();
      if (body?.error) {
        code = body.error.code ?? code;
        message = body.error.message ?? message;
        details = body.error.details;
      } else if (body?.detail) {
        message = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      /* ignore */
    }
    throw new ApiError(resp.status, code, message, details);
  }
  if (resp.status === 204) return undefined as T;
  return (await resp.json()) as T;
}

export function unitPath(wid: string, unitId: string): string {
  const encoded = unitId.split("/").map(encodeURIComponent).join("/");
  return "/workspaces/" + encodeURIComponent(wid) + "/units/" + encoded;
}

export const api = {
  health: () => request<Record<string, unknown>>("/health"),
  config: () => request<Record<string, unknown>>("/config"),
  audit: (params: Record<string, string> = {}) => {
    const qs = new URLSearchParams(params).toString();
    return request<AuditEntry[]>("/audit" + (qs ? "?" + qs : ""));
  },

  workspaces: (force = false) =>
    request<WorkspaceInfo[]>("/workspaces" + (force ? "?force=true" : "")),
  register: (path: string) =>
    request<WorkspaceInfo>("/workspaces", { method: "POST", body: JSON.stringify({ path }) }),
  detail: (wid: string, dailyTarget = 12) =>
    request<WorkspaceDetail>("/workspaces/" + wid + "?daily_target=" + dailyTarget),
  unit: (wid: string, unitId: string, cache = true) =>
    request<UnitWorkspace>(unitPath(wid, unitId) + "/workspace?cache=" + cache),
  setPosition: (wid: string, unitId: string, blockId: string, unitName = "") =>
    request<ReadingPosition>("/workspaces/" + wid + "/position", {
      method: "POST",
      body: JSON.stringify({ unit_id: unitId, block_id: blockId, unit_name: unitName }),
    }),
  checkup: (wid: string, unitIds?: string[]) =>
    request<CheckupReport>(
      "/workspaces/" + wid + "/checkup" +
        (unitIds?.length ? "?unit_ids=" + encodeURIComponent(unitIds.join(",")) : ""),
    ),
  search: (wid: string, q: string) =>
    request<SearchResponse>("/workspaces/" + wid + "/search?q=" + encodeURIComponent(q)),
  glossary: (wid: string) => request<GlossaryHit[]>("/workspaces/" + wid + "/glossary"),
  originPdfUrl: (wid: string) => API + "/workspaces/" + wid + "/origin-pdf",

  drafts: (wid: string, unitId: string) =>
    request<Draft[]>(unitPath(wid, unitId) + "/drafts"),
  putDraft: (wid: string, unitId: string, blockId: string, body: {
    text: string; base_rev: number; base_output_version: string;
    client_draft_id?: string;
  }) =>
    request<{ draft: Draft }>(
      unitPath(wid, unitId) + "/drafts/" + encodeURIComponent(blockId),
      { method: "PUT", body: JSON.stringify(body) },
    ),
  resolveDraft: (wid: string, unitId: string, blockId: string, body: {
    strategy: "keep_disk" | "keep_draft" | "merged"; merged_text?: string; base_rev: number;
  }) =>
    request<{ draft: Draft }>(
      unitPath(wid, unitId) + "/drafts/" + encodeURIComponent(blockId) + "/resolve",
      { method: "POST", body: JSON.stringify(body) },
    ),

  decide: (wid: string, unitId: string, body: {
    block_id: string; opinion_id: string;
    action: "accept" | "reject" | "query" | "partial";
    note?: string; replacement?: string;
  }) =>
    request<{ id: string }>(unitPath(wid, unitId) + "/decisions", {
      method: "POST", body: JSON.stringify(body),
    }),

  comments: (wid: string, unitId: string, blockId?: string) =>
    request<Comment[]>(
      unitPath(wid, unitId) + "/comments" +
        (blockId ? "?block_id=" + encodeURIComponent(blockId) : ""),
    ),
  addComment: (wid: string, unitId: string, body: {
    block_id: string; kind: string; body: string; anchor_text?: string;
    sentence_no?: number; parent_id?: string;
  }) =>
    request<Comment>(unitPath(wid, unitId) + "/comments", {
      method: "POST", body: JSON.stringify(body),
    }),
  patchComment: (wid: string, unitId: string, cid: string, body: {
    body?: string; status?: "open" | "resolved" | "needs_reattach";
  }) =>
    request<Comment>(unitPath(wid, unitId) + "/comments/" + cid, {
      method: "PATCH", body: JSON.stringify(body),
    }),

  park: (wid: string, unitId: string, blockId: string, parked: boolean, reason = "") =>
    request<{ block_id: string; parked: boolean }>(
      unitPath(wid, unitId) + "/blocks/" + encodeURIComponent(blockId) + "/park",
      { method: "POST", body: JSON.stringify({ block_id: blockId, parked, reason }) },
    ),

  confirm: (wid: string, unitId: string, blockIds: string[],
            mode: "single" | "range" = "single", note = "",
            seenTexts: Record<string, string> = {}) =>
    request<{ confirmed: Confirmation[]; blocked: { block_id: string; reason: string }[] }>(
      unitPath(wid, unitId) + "/confirmations",
      { method: "POST",
        body: JSON.stringify({ mode, block_ids: blockIds, note, seen_texts: seenTexts }) },
    ),

  qc: (wid: string, unitId: string, blockId?: string, text?: string) =>
    request<QCResponse>(unitPath(wid, unitId) + "/qc", {
      method: "POST", body: JSON.stringify({ block_id: blockId ?? null, text: text ?? "" }),
    }),

  guardRescue: (wid: string, unitId: string, blockId: string, opinionId: string,
                action: "apply" | "decline", note: string, overwrite = false) =>
    request<Record<string, unknown>>(
      unitPath(wid, unitId) + "/guard-rescue?block_id=" + encodeURIComponent(blockId),
      { method: "POST", body: JSON.stringify({ action, note, opinion_id: opinionId, overwrite }) },
    ),

  candidates: (wid: string, unitId: string, includeBlocks = true) =>
    request<CandidateReport>(
      unitPath(wid, unitId) + "/candidates?include_blocks=" + includeBlocks,
    ),
  selectCandidate: (wid: string, unitId: string, candidate: string, basis: string) =>
    request<Record<string, unknown>>(unitPath(wid, unitId) + "/candidates/select", {
      method: "POST", body: JSON.stringify({ candidate, basis }),
    }),
  borrow: (wid: string, unitId: string, blockId: string, fromCandidate: string,
           options: {
             apply_to_draft?: boolean; source_sentence_no?: number | null;
             target_sentence_no?: number | null; expected_rev?: number | null;
             overwrite?: boolean;
           } = {}) =>
    request<{ draft: Draft | null; preview_text: string; block_id: string; from: string }>(
      unitPath(wid, unitId) + "/borrow", {
        method: "POST",
        body: JSON.stringify({
          block_id: blockId, from_candidate: fromCandidate, ...options,
        }),
      }),

  preflight: (wid: string, unitId: string, basis: string, acknowledged: string[] = []) =>
    request<PreflightReport>("/workspaces/" + wid + "/commit/preflight", {
      method: "POST",
      body: JSON.stringify({ unit_id: unitId, basis, acknowledged_warnings: acknowledged }),
    }),
  commit: (wid: string, unitId: string, basis: string, acknowledged: string[],
           reviewer = "local-reviewer", forceRefresh = false) =>
    request<Job>("/workspaces/" + wid + "/commit", {
      method: "POST",
      body: JSON.stringify({
        unit_id: unitId, basis, acknowledged_warnings: acknowledged,
        reviewer, force_refresh: forceRefresh,
      }),
    }),
  jobs: (wid?: string) =>
    request<Job[]>("/jobs" + (wid ? "?workspace_id=" + encodeURIComponent(wid) : "")),
  job: (id: string) => request<Job>("/jobs/" + id),
  retryRefresh: (id: string) =>
    request<Job>("/jobs/" + id + "/retry-refresh", { method: "POST" }),
  rollback: (id: string) =>
    request<Job>("/jobs/" + id + "/rollback", { method: "POST" }),
  jobStreamUrl: (id: string) => API + "/jobs/" + id + "/stream",

  exportL0: (wid: string, kinds: string[], unitIds: string[] = []) =>
    request<ExportResult>("/workspaces/" + wid + "/exports", {
      method: "POST", body: JSON.stringify({ kinds, unit_ids: unitIds }),
    }),
  exportDownloadUrl: (path: string) =>
    API + "/exports/download?path=" + encodeURIComponent(path),
};
