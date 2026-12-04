import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Download, Gavel, RefreshCw, ShieldCheck, XCircle } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../../api/client";
import { releaseApi as release, type ApprovalStatus, type GateItem, type GateReport } from "../../api/m4";
import type { WorkspaceInfo } from "../../api/types";
import { Badge, Button, EmptyState, Modal, Spinner } from "../../components/ui";
import { useT } from "../../i18n";
import { useT4 } from "../../i18n_m4";
import { decodeRoutePart, unitPath } from "../../lib/route";
import { ProductionGateBadge } from "../workspace/ProductionGateBadge";

const LEVEL_TONE = { pass: "green", warn: "amber", fail: "red" } as const;
const LEVEL_KEY = { pass: "release.pass", warn: "release.warn", fail: "release.fail" } as const;

function short(path: string): string {
  return path.split("/").slice(-1)[0] || path;
}

/** 除「人工批准记录」组以外的 FAIL：这些才真正拦住批准。 */
function gateFails(report: GateReport | null | undefined): GateItem[] {
  if (!report) return [];
  return report.groups.filter((g) => g.tool !== "approval")
    .flatMap((g) => g.items.filter((i) => i.level === "fail" && i.blocks_approval !== false));
}

function gateWarns(report: GateReport | null | undefined): GateItem[] {
  if (!report) return [];
  return report.groups.filter((g) => g.tool !== "approval").flatMap((g) => g.items.filter((i) => i.level === "warn"));
}

function ApprovalBanner({ approval, t4 }: { approval: ApprovalStatus | null | undefined; t4: ReturnType<typeof useT4> }) {
  if (!approval || !approval.exists) {
    return (
      <div className="flex items-start gap-2 rounded border border-[var(--warning-border)] bg-[var(--warning-bg)] p-2 text-[11px] text-[var(--warning-text)]">
        <AlertTriangle size={13} className="mt-0.5 shrink-0" />
        <span>{t4("release.approvalNone")}</span>
      </div>
    );
  }
  if (approval.valid) {
    return (
      <div className="flex items-start gap-2 rounded border border-[var(--success-border)] bg-[var(--success-bg)] p-2 text-[11px] text-[var(--success-text)]">
        <ShieldCheck size={13} className="mt-0.5 shrink-0" />
        <span data-testid="approval-valid">
          {t4("release.approvalValid", {
            approver: approval.approver, date: approval.date, n: approval.files.length })}
        </span>
      </div>
    );
  }
  return (
    <div className="rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] p-2 text-[11px] text-[var(--danger-text)]" data-testid="approval-stale">
      <div className="flex items-center gap-1.5 font-semibold">
        <XCircle size={13} /> {t4("release.approvalStale")}
      </div>
      <ul className="mt-1 list-disc space-y-0.5 pl-5">
        {approval.problems.map((problem, index) => <li key={index}>{problem}</li>)}
      </ul>
    </div>
  );
}

function GateItemRow({ item, wid, reason, onReason, t4 }: {
  item: GateItem; wid: string; reason: string; onReason: (value: string) => void;
  t4: ReturnType<typeof useT4>;
}) {
  const link = item.unit_id ? unitPath("w", wid, item.unit_id, item.block_id || undefined) : null;
  return (
    <li className="flex flex-wrap items-start gap-2 border-b border-[var(--line-subtle)] px-2 py-1.5 text-[11px] last:border-b-0">
      <Badge tone={LEVEL_TONE[item.level]}>{t4(LEVEL_KEY[item.level])}</Badge>
      <span className="min-w-0 flex-1 break-words text-[var(--text)]">{item.message}</span>
      {item.block_id ? <span className="font-mono text-[9px] text-[var(--text-muted)]">{item.block_id}</span> : null}
      {item.level === "warn" ? (
        <input className="input w-[260px]" placeholder={t4("release.warnReason")} value={reason}
          aria-label={t4("release.warnReason")} onChange={(event) => onReason(event.target.value)} />
      ) : null}
      {link ? (
        <Link className="btn btn-ghost btn-sm shrink-0" to={link}>
          {item.block_id ? t4("release.jump") : t4("release.jumpUnit")}
        </Link>
      ) : null}
    </li>
  );
}

function GateGroupCard({ report, wid, reasons, setReason, t4 }: {
  report: GateReport; wid: string; reasons: Record<string, string>;
  setReason: (id: string, value: string) => void; t4: ReturnType<typeof useT4>;
}) {
  return (
    <div className="space-y-3">
      {report.groups.map((group) => {
        const nonPass = group.items.filter((i) => i.level !== "pass");
        const passes = group.items.filter((i) => i.level === "pass");
        return (
          <section key={group.tool} className="card p-3" data-gate-tool={group.tool}>
            <div className="flex flex-wrap items-center gap-2">
              {group.ok ? <CheckCircle2 size={14} className="text-[var(--success-text)]" />
                : <XCircle size={14} className="text-[var(--danger-text)]" />}
              <span className="text-[12px] font-semibold">{group.label}</span>
              {group.exit_code !== null ? (
                <span className="text-[10px] text-[var(--text-muted)]">
                  {t4("release.exitCode", { code: group.exit_code, ms: Math.round(group.duration_ms) })}
                </span>
              ) : null}
              {group.summary ? <span className="ml-auto text-[10px] text-[var(--text-secondary)]">{group.summary}</span> : null}
            </div>
            {nonPass.length ? (
              <ul className="mt-2 rounded border border-[var(--line)]">
                {nonPass.map((item) => (
                  <GateItemRow key={item.id} item={item} wid={wid} reason={reasons[item.id] ?? ""}
                    onReason={(value) => setReason(item.id, value)} t4={t4} />
                ))}
              </ul>
            ) : null}
            {passes.length ? (
              <details className="mt-1 text-[10px] text-[var(--text-muted)]">
                <summary className="cursor-pointer">{t4("release.pass")} {passes.length}</summary>
                <ul className="mt-1 list-disc space-y-0.5 pl-5">
                  {passes.map((item) => <li key={item.id}>{item.message}</li>)}
                </ul>
              </details>
            ) : null}
          </section>
        );
      })}
    </div>
  );
}

export function ReleaseGatePage() {
  const t = useT();
  const t4 = useT4();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const params = useParams();
  const wid = params.wid ?? "";
  const routeTarget = params["*"] ? decodeRoutePart(params["*"]) : "";
  const [target, setTarget] = useState(routeTarget);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [approveOpen, setApproveOpen] = useState(false);
  const [exportOpen, setExportOpen] = useState(false);
  const [approver, setApprover] = useState(() => window.localStorage.getItem("workbench-approver") || "");
  const [basis, setBasis] = useState("");
  const [error, setError] = useState("");

  const targetsQ = useQuery({ queryKey: ["release-targets", wid], queryFn: () => release.targets(wid), enabled: Boolean(wid) });
  const workspacesQ = useQuery({ queryKey: ["workspaces"], queryFn: () => api.workspaces(false), enabled: !wid });
  const info = targetsQ.data;
  const current = useMemo(() => info?.targets.find((item) => item.key === target), [info, target]);

  useEffect(() => {
    if (info && !info.targets.some((item) => item.key === target)) {
      setTarget(info.targets[0]?.key ?? "");
    }
  }, [info, target]);

  const reportQ = useQuery({
    queryKey: ["release-report", wid, target],
    queryFn: () => release.report(wid, target),
    enabled: Boolean(wid && target),
  });
  const statusQ = useQuery({
    queryKey: ["release-status", wid, target],
    queryFn: () => release.status(wid, target),
    enabled: Boolean(wid && target),
    refetchInterval: 30000,
  });

  const refreshAll = () => {
    queryClient.invalidateQueries({ queryKey: ["release-status"] });
    queryClient.invalidateQueries({ queryKey: ["release-report", wid, target] });
  };

  const runQ = useMutation({
    mutationFn: () => release.run(wid, target),
    onSuccess: (report) => {
      queryClient.setQueryData(["release-report", wid, target], report);
      refreshAll();
    },
    onError: (exc: Error) => setError(exc.message),
  });
  const approveQ = useMutation({
    mutationFn: () => release.approve(wid, target, {
      approver: approver.trim(), basis,
      acknowledgements: gateWarns(reportQ.data).map((item) => ({ id: item.id, reason: (reasons[item.id] ?? "").trim() })),
      // 带上正在展示的这份报告的 WARN 指纹：条目 ID 只由位置决定，服务端重跑后若告警内容
      // 已变，会拒绝批准并要求重新检查，而不是把旧理由写成对新告警的签收。
      warn_fingerprint: reportQ.data?.warn_fingerprint ?? "",
    }),
    onSuccess: (result) => {
      queryClient.setQueryData(["release-report", wid, target], result.report);
      setApproveOpen(false);
      refreshAll();
    },
  });
  const exportQ = useMutation({
    mutationFn: (path: string) => release.export(wid, target, { path }),
    onSuccess: () => refreshAll(),
  });

  if (!wid) {
    return (
      <div className="mx-auto w-full max-w-[1100px] p-5">
        <h1 className="serif text-[18px] font-semibold">{t4("release.title")}</h1>
        <div className="mt-2 text-[12px] text-[var(--text-secondary)]">{t4("release.noWorkspace")}</div>
        <div className="mt-3 grid grid-cols-1 gap-2 xl:grid-cols-2">
          {(workspacesQ.data ?? []).map((item: WorkspaceInfo) => (
            <button key={item.id} className="card p-3 text-left text-[12px] hover:bg-[var(--surface-hover)]"
              onClick={() => navigate(`/release/${item.id}`)}>
              <div className="font-semibold">{item.book_name || item.path.split("/").slice(-1)[0]}</div>
              <div className="text-[10px] text-[var(--text-muted)]">{item.path.split("/").slice(-2).join(" / ")}</div>
            </button>
          ))}
        </div>
        {workspacesQ.isLoading ? <Spinner label={t("common.loading")} /> : null}
      </div>
    );
  }
  if (targetsQ.isError) {
    return <div className="p-6 text-[12px] text-[var(--danger-text)]">{(targetsQ.error as Error).message}</div>;
  }

  const report = reportQ.data ?? null;
  const approval = statusQ.data?.approval ?? report?.approval ?? null;
  const fails = gateFails(report);
  const warns = gateWarns(report);
  const readonly = Boolean(info?.readonly);
  const approveReason = !report ? t4("release.blockedNoReport")
    : fails.length ? t4("release.blockedFail", { n: fails.length }) : "";
  const exportReason = !approval?.valid ? t4("release.blockedApproval") : "";
  const setReason = (id: string, value: string) => setReasons((current) => ({ ...current, [id]: value }));
  const missingReason = warns.filter((item) => !(reasons[item.id] ?? "").trim()).length;

  return (
    <div className="mx-auto w-full max-w-[1240px] overflow-auto p-5 scroll-thin">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="serif text-[18px] font-semibold">{t4("release.title")}</h1>
        <span className="text-[12px] text-[var(--text-secondary)]">{info?.book_name}</span>
        <Badge tone={info?.track === "ledger" ? "blue" : "plain"}>
          {info?.track === "ledger" ? "ledger" : "legacy"}
        </Badge>
        {readonly ? <Badge tone="amber">{t("batch.readonly")}</Badge> : null}
      </div>
      {info?.batch_kind === "production" ? (
        <div className="card mt-2 flex flex-wrap items-center gap-3 px-3 py-2"
          data-testid="release-production-gate">
          <ProductionGateBadge wid={wid} batchKind={info.batch_kind}
            readonly={Boolean(info.readonly)} inline />
          <span className="text-[10px] text-[var(--text-muted)]">批准会写入正式批次；正式导出只写 runtime/exports。</span>
        </div>
      ) : null}
      <div className="mt-2 flex flex-wrap items-center gap-1">
        <span className="text-[10px] text-[var(--text-muted)]">{t4("release.target")}</span>
        {(info?.targets ?? []).map((item) => (
          <button key={item.key}
            className={"btn btn-sm " + (item.key === target ? "btn-primary" : "btn-ghost")}
            onClick={() => { setTarget(item.key); setError(""); }}>
            {item.label} <span className="text-[9px]">{t4("release.units", { n: item.unit_count })}</span>
          </button>
        ))}
      </div>
      <div className="mt-1 text-[10px] text-[var(--text-muted)]">
        {report?.track === "ledger" ? t4("release.ledgerTrack") : t4("release.legacyTrack")}
      </div>

      <div className="mt-3"><ApprovalBanner approval={approval} t4={t4} /></div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button variant="primary" disabled={runQ.isPending || !target} onClick={() => { setError(""); runQ.mutate(); }}>
          {runQ.isPending ? <Spinner /> : <RefreshCw size={12} />}
          {report ? t4("release.rerun") : t4("release.run")}
        </Button>
        <TipButton disabled={Boolean(approveReason) || readonly} reason={approveReason}
          onClick={() => { setError(""); setApproveOpen(true); }}>
          <Gavel size={12} /> {t4("release.approve")}
        </TipButton>
        <TipButton disabled={Boolean(exportReason) || readonly} reason={exportReason}
          onClick={() => { setError(""); setExportOpen(true); }}>
          <Download size={12} /> {t4("release.export")}
        </TipButton>
        <span className="ml-auto text-[10px] text-[var(--text-muted)]">
          {report ? `${t4("release.lastRun")}：${report.generated_at.replace("T", " ").slice(0, 19)}` : t4("release.neverRun")}
        </span>
      </div>
      {runQ.isPending ? <div className="mt-2 text-[11px] text-[var(--text-muted)]">{t4("release.running")}</div> : null}
      {error ? <div className="mt-2 rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] p-2 text-[12px] text-[var(--danger-text)]">{error}</div> : null}
      {reportQ.isError ? (
        <div className="mt-2 rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] p-2 text-[12px] text-[var(--danger-text)]">{(reportQ.error as Error).message}</div>
      ) : null}

      {report ? (
        <>
          <div className="mt-3 flex flex-wrap items-center gap-2 text-[11px]">
            <Badge tone={report.ok ? "green" : "red"}>
              {t4("release.summary", { pass: report.pass_count, warn: report.warn_count, fail: report.fail_count })}
            </Badge>
            {report.errors.map((message) => <Badge key={message} tone="red">{message}</Badge>)}
          </div>
          <div className="mt-2 grid grid-cols-1 gap-3 xl:grid-cols-[minmax(0,1fr)_340px]">
            <GateGroupCard report={report} wid={wid} reasons={reasons} setReason={setReason} t4={t4} />
            <FilesCard approval={report.approval} t4={t4} />
          </div>
        </>
      ) : !reportQ.isLoading ? <EmptyState text={t4("release.neverRun")} /> : null}
      {reportQ.isLoading ? <Spinner label={t("common.loading")} /> : null}

      <Modal open={approveOpen} onOpenChange={setApproveOpen} width={760} title={t4("release.approve")}
        footer={
          <>
            <Button variant="ghost" onClick={() => setApproveOpen(false)}>{t("common.cancel")}</Button>
            <Button variant="primary" disabled={approveQ.isPending || !approver.trim() || !basis.trim() || missingReason > 0}
              onClick={() => approveQ.mutate()}>
              {approveQ.isPending ? <Spinner /> : <Gavel size={12} />} {t4("release.confirmApprove")}
            </Button>
          </>
        }>
        <div className="text-[11px] text-[var(--text-secondary)]">{t4("release.approveHint")}</div>
        <label className="mt-3 block text-[11px] font-semibold">{t4("release.approver")}
          <input className="input mt-1 w-full" value={approver} onChange={(event) => {
            setApprover(event.target.value);
            window.localStorage.setItem("workbench-approver", event.target.value.trim());
          }} />
        </label>
        <label className="mt-2 block text-[11px] font-semibold">{t4("release.basis")}
          <textarea className="textarea mt-1 w-full" rows={3} value={basis} placeholder={t4("release.basisPlaceholder")}
            onChange={(event) => setBasis(event.target.value)} />
        </label>
        <div className="mt-3 text-[11px] font-semibold">{t4("release.warnList")}</div>
        {warns.length === 0 ? <div className="mt-1 text-[11px] text-[var(--text-muted)]">{t4("release.warnNone")}</div> : null}
        <ul className="mt-1 space-y-2">
          {warns.map((item) => (
            <li key={item.id} className="rounded border border-[var(--line)] p-2 text-[11px]">
              <div className="text-[var(--text)]">{item.message}</div>
              <input className="input mt-1 w-full" placeholder={t4("release.warnReason")} value={reasons[item.id] ?? ""}
                onChange={(event) => setReason(item.id, event.target.value)} />
            </li>
          ))}
        </ul>
        {approveQ.isError ? (
          <div className="mt-2 rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] p-2 text-[11px] text-[var(--danger-text)]">
            {(approveQ.error as Error).message}
          </div>
        ) : null}
      </Modal>

      <ExportModal open={exportOpen} onClose={() => setExportOpen(false)} approval={approval}
        mutation={exportQ} t={t} t4={t4} />
    </div>
  );
}

function TipButton({ disabled, reason, onClick, children }: {
  disabled: boolean; reason: string; onClick: () => void; children: React.ReactNode;
}) {
  return (
    <span title={disabled && reason ? reason : undefined}>
      <Button disabled={disabled} onClick={onClick}>{children}</Button>
    </span>
  );
}

function FilesCard({ approval, t4 }: { approval: ApprovalStatus | null | undefined; t4: ReturnType<typeof useT4> }) {
  if (!approval || !approval.files.length) return null;
  return (
    <aside className="card h-fit p-3">
      <div className="text-[12px] font-semibold">{t4("release.approvalFiles")}</div>
      <table className="mt-2 w-full border-collapse text-[10px]">
        <thead>
          <tr className="bg-[var(--surface-muted)] text-left text-[var(--text-secondary)]">
            <th className="border border-[var(--line)] p-1">{t4("release.file")}</th>
            <th className="border border-[var(--line)] p-1">{t4("release.role")}</th>
            <th className="border border-[var(--line)] p-1">{t4("release.recordedSha")}</th>
            <th className="border border-[var(--line)] p-1">{t4("release.currentSha")}</th>
          </tr>
        </thead>
        <tbody>
          {approval.files.map((file) => (
            <tr key={file.path} data-file-ok={file.ok ? "true" : "false"}>
              <td className="border border-[var(--line)] p-1" title={file.path}>{short(file.path)}</td>
              <td className="border border-[var(--line)] p-1 font-mono">{file.role}</td>
              <td className="border border-[var(--line)] p-1 font-mono">{file.sha256.slice(0, 12)}</td>
              <td className="border border-[var(--line)] p-1 font-mono">
                {file.ok ? file.current_sha256.slice(0, 12) : (
                  <span className="text-[var(--danger-text)]">{file.current_sha256.slice(0, 12)} · {t4("release.fingerprintChanged")}</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </aside>
  );
}

function ExportModal({ open, onClose, approval, mutation, t, t4 }: {
  open: boolean; onClose: () => void; approval: ApprovalStatus | null | undefined;
  mutation: { isPending: boolean; mutate: (path: string) => void; isError: boolean; error: Error | null;
    data?: { files: { kind: string; name: string; path: string }[]; verification: { paragraphs: number } } };
  t: ReturnType<typeof useT>; t4: ReturnType<typeof useT4>;
}) {
  const candidates = (approval?.files ?? []).filter((file) => file.ok && file.role === "md");
  const [picked, setPicked] = useState("");
  const path = picked && candidates.some((file) => file.path === picked) ? picked : candidates[0]?.path ?? "";
  return (
    <Modal open={open} onOpenChange={(value) => { if (!value) onClose(); }} width={720} title={t4("release.export")}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{t("common.close")}</Button>
          <Button variant="primary" disabled={mutation.isPending || !path}
            onClick={() => mutation.mutate(path)}>
            {mutation.isPending ? <Spinner /> : <Download size={12} />} {t4("release.exportRun")}
          </Button>
        </>
        }>
      <div className="text-[11px] text-[var(--text-secondary)]">{t4("release.exportHint")}</div>
      <div className="mt-2 text-[11px] font-semibold">{t4("release.exportPick")}</div>
      <ul className="mt-1 space-y-1">
        {candidates.map((file) => (
          <li key={file.path}>
            <label className="flex items-center gap-2 text-[11px]">
              <input type="radio" name="export-source" checked={path === file.path} onChange={() => setPicked(file.path)} />
              <span className="font-mono text-[10px]">{short(file.path)}</span>
            </label>
          </li>
        ))}
      </ul>
      {mutation.isError ? (
        <div className="mt-2 rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] p-2 text-[11px] text-[var(--danger-text)]">{mutation.error?.message}</div>
      ) : null}
      {mutation.data ? (
        <div className="mt-3 rounded border border-[var(--success-border)] bg-[var(--success-bg)] p-2 text-[11px] text-[var(--success-text)]" data-testid="export-result">
          <div>{t4("release.exportDone", { n: mutation.data.files.length, paragraphs: mutation.data.verification.paragraphs })}</div>
          <ul className="mt-1 space-y-1">
            {mutation.data.files.map((file) => (
              <li key={file.path} className="flex items-center gap-2">
                <span className="font-mono text-[10px]">{file.name}</span>
                {/* 新标签页打开：批准失效时下载接口会返回拒绝说明，不会把工作台页面带走。 */}
                <a className="btn btn-ghost btn-sm" href={api.exportDownloadUrl(file.path)}
                  target="_blank" rel="noopener">{t4("release.download")}</a>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Modal>
  );
}
