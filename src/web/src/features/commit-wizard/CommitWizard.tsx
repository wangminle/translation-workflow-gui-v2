import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle, ArrowLeft, CheckCircle2, ChevronRight, Circle, Loader2, XCircle,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../../api/client";
import type { Job, PreflightReport } from "../../api/types";
import { Badge, Button, Modal, ProgressBar, Spinner, useToast } from "../../components/ui";
import { decodeRoutePart, unitPath } from "../../lib/route";
import { isTerminalJobStatus, shouldForgetJobError } from "../../lib/jobRecovery";
import { useT } from "../../i18n";

const STEPS = [
  ["wizard.step1", "wizard.coverage"],
  ["wizard.step2", "wizard.preflight"],
  ["wizard.step3", "wizard.changed"],
  ["wizard.step4", "wizard.running"],
  ["wizard.step5", "wizard.done"],
];

function stepIcon(status: string) {
  if (status === "ok") return <CheckCircle2 size={13} className="text-[var(--success-text)]" />;
  if (status === "running") return <Loader2 size={13} className="animate-spin text-[var(--warning-text)]" />;
  if (status === "failed") return <XCircle size={13} className="text-[var(--danger-text)]" />;
  return <Circle size={13} className="text-[var(--control-border)]" />;
}

export function CommitWizard() {
  const t = useT();
  const toast = useToast();
  const { wid = "", "*": wildcard = "" } = useParams();
  const unitId = wildcard ? decodeRoutePart(wildcard) : "";
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [step, setStep] = useState(1);
  const [basis, setBasis] = useState("");
  const [reviewer, setReviewer] = useState(
    () => window.localStorage.getItem("workbench-reviewer") || "local-reviewer",
  );
  const [ack, setAck] = useState<string[]>([]);
  const [preflight, setPreflight] = useState<PreflightReport | null>(null);
  const [loading, setLoading] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [error, setError] = useState("");
  const [streamGeneration, setStreamGeneration] = useState(0);

  const unitQ = useQuery({
    queryKey: ["unit", wid, unitId],
    queryFn: () => api.unit(wid, unitId),
    enabled: Boolean(wid && unitId),
  });
  const draftsQ = useQuery({
    queryKey: ["drafts", wid, unitId],
    queryFn: () => api.drafts(wid, unitId),
    enabled: Boolean(wid && unitId),
  });
  const unit = unitQ.data;
  const pendingAlignment = preflight?.checks.find((check) => check.key === "coverage")
    ?.details?.pending_alignment;
  const jobKey = `workbench-job:${wid}:${unitId}`;
  const terminal = isTerminalJobStatus;

  const rememberJob = useCallback((next: Job | null) => {
    setJob(next);
    if (next?.id) window.localStorage.setItem(jobKey, next.id);
    else window.localStorage.removeItem(jobKey);
  }, [jobKey]);

  const refreshJob = useCallback(async (jobId?: string, resetCompleted = false) => {
    const target = jobId || window.localStorage.getItem(jobKey);
    if (!target) return;
    try {
      const latest = await api.job(target);
      if (resetCompleted && terminal(latest.status)) {
        rememberJob(null);
        setStep(1);
        return;
      }
      rememberJob(latest);
      setStep(terminal(latest.status) ? 5 : 4);
      setError("");
      if (terminal(latest.status)) {
        queryClient.invalidateQueries({ queryKey: ["unit", wid, unitId] });
        queryClient.invalidateQueries({ queryKey: ["detail", wid] });
      }
    } catch (exc) {
      if (shouldForgetJobError(exc)) {
        rememberJob(null);
        setStep(1);
        setError("原作业已不存在，已清除恢复记录");
      } else {
        setError("作业状态读取失败：" + (exc as Error).message + "（作业 ID 已保留，可重试）");
      }
    }
  }, [jobKey, queryClient, rememberJob, wid, unitId]);

  const runPreflight = useCallback(async (acknowledged: string[]) => {
    setLoading(true);
    setError("");
    try {
      const data = await api.preflight(wid, unitId, basis, acknowledged);
      setPreflight(data);
      return data;
    } catch (exc) {
      setError((exc as Error).message);
      return null;
    } finally {
      setLoading(false);
    }
  }, [wid, unitId, basis]);

  useEffect(() => {
    if (!wid || !unitId) return;
    void runPreflight([]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wid, unitId]);

  // SSE 断开或页面重开后，用持久化的作业 ID 直接查询真实状态。
  useEffect(() => {
    if (!wid || !unitId) return;
    const stored = window.localStorage.getItem(jobKey);
    if (!stored) return;
    void refreshJob(stored, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobKey]);

  useEffect(() => {
    if (!job?.id) return;
    const source = new EventSource(api.jobStreamUrl(job.id));
    const handle = (event: MessageEvent) => {
      try {
        const data = JSON.parse(event.data);
        if (data?.job) {
          rememberJob(data.job as Job);
          if (["succeeded", "failed", "interrupted"].includes(data.job.status)) {
            source.close();
            setStep(5);
            queryClient.invalidateQueries({ queryKey: ["unit", wid, unitId] });
            queryClient.invalidateQueries({ queryKey: ["detail", wid] });
          }
        }
      } catch {
        /* ignore malformed chunk */
      }
    };
    source.addEventListener("job", handle as EventListener);
    source.addEventListener("done", handle as EventListener);
    const terminate = (message: string) => {
      source.close();
      setError(message + "，正在重新查询作业状态…");
      void refreshJob();
      window.setTimeout(() => setStreamGeneration((value) => value + 1), 1500);
    };
    source.addEventListener("job_error", () => terminate("作业不存在或实时状态读取失败"));
    source.addEventListener("timeout", () => terminate("实时状态连接超时"));
    source.onerror = () => terminate("实时连接中断");
    return () => source.close();
  }, [job?.id, streamGeneration, queryClient, wid, unitId, rememberJob, refreshJob]);

  const changed = useMemo(() => {
    const drafts = new Map((draftsQ.data ?? []).map((draft) => [draft.block_id, draft.text]));
    return (unit?.blocks ?? [])
      .filter((block) => drafts.has(block.id) && drafts.get(block.id) !== block.en)
      .map((block) => ({ block, text: drafts.get(block.id) as string }));
  }, [draftsQ.data, unit]);

  const startCommit = async () => {
    setConfirmOpen(false);
    setError("");
    rememberJob(null);
    try {
      window.localStorage.setItem("workbench-reviewer", reviewer.trim() || "local-reviewer");
      const created = await api.commit(wid, unitId, basis, ack,
                                       reviewer.trim() || "local-reviewer",
                                       changed.length > 0);
      rememberJob(created);
      setStep(4);
    } catch (exc) {
      setError((exc as Error).message);
      toast.push((exc as Error).message, "error");
    }
  };

  const gateOk = Boolean(preflight?.ok);

  return (
    <div className="mx-auto flex w-full max-w-[1120px] gap-5 overflow-auto p-5 scroll-thin">
      <aside className="w-[190px] shrink-0">
        <div className="mb-2 flex items-center gap-1">
          <Link className="btn btn-ghost btn-sm" to={unitPath("w", wid, unitId)}><ArrowLeft size={13} /></Link>
          <span className="serif text-[15px] font-semibold">{t("wizard.title")}</span>
        </div>
        <div className="text-[10px] text-[var(--text-muted)]">{unit?.label ?? unitId}</div>
        <ol className="mt-3 space-y-1">
          {STEPS.map(([key, label], index) => {
            const number = index + 1;
            const active = step === number;
            const done = step > number;
            return (
              <li key={key}>
                <button
                  className={"flex w-full items-center gap-2 rounded px-2 py-1.5 text-left text-[11px] " +
                    (active
                      ? "bg-[var(--active-bg)] font-medium text-[var(--active-text)]"
                      : "text-[var(--text-secondary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text)]")}
                  onClick={() => { if (done || number === 1) setStep(number); }}>
                  <span className={"flex h-5 w-5 items-center justify-center rounded-full border text-[10px] " +
                    (done
                      ? "border-[var(--success-border)] bg-[var(--success-bg)] text-[var(--success-text)]"
                      : active
                        ? "border-[var(--primary-bg)] bg-[var(--primary-bg)] text-[var(--primary-text)]"
                        : "border-[var(--control-border)] text-[var(--text-muted)]")}>
                    {done ? "✓" : number}
                  </span>
                  <span>{t(key)}</span>
                </button>
              </li>
            );
          })}
        </ol>
      </aside>

      <section className="min-w-0 flex-1">
        {error ? (
          <div className="mb-3 rounded border border-[var(--danger-border)] bg-[var(--danger-bg)] p-2 text-[12px] text-[var(--danger-text)]">
            {error}
          </div>
        ) : null}

        {step === 1 ? (
          <div className="card p-4">
            <h2 className="serif text-[16px] font-semibold">{t("wizard.coverage")}</h2>
            {loading && !preflight ? <Spinner label={t("common.loading")} /> : null}
            {preflight ? (
              <>
                <div className="mt-3 flex items-center gap-3">
                  <div className="text-[28px] font-semibold">{preflight.confirmed}/{preflight.total}</div>
                  <div className="flex-1"><ProgressBar value={preflight.total ? preflight.confirmed / preflight.total : 0} /></div>
                  <Badge tone={preflight.gaps.length ? "red" : "green"}>
                    {preflight.gaps.length} {t("wizard.gaps")}
                  </Badge>
                </div>
                <div className="mt-2 text-[10px] text-[var(--text-muted)]">{t("wizard.gapsHint")}</div>
                {preflight.gaps.length ? (
                  <div className="mt-2 max-h-56 overflow-auto rounded border border-[var(--line)] scroll-thin">
                    {preflight.gaps.map((blockId) => (
                      <button key={blockId} className="flex w-full items-center gap-2 border-b border-[var(--line-subtle)] px-2 py-1 text-left text-[11px] last:border-b-0 hover:bg-[var(--surface-hover)]"
                        onClick={() => navigate(unitPath("w", wid, unitId, blockId))}>
                        <Badge tone="red">{blockId}</Badge>
                        <span className="text-[var(--text-muted)]">{
                          Array.isArray(pendingAlignment) && pendingAlignment.includes(blockId)
                            ? t("workspace.alignPending") : t("wizard.gaps")
                        }</span>
                        <ChevronRight size={12} className="ml-auto" />
                      </button>
                    ))}
                  </div>
                ) : null}
                <div className="mt-4 flex justify-end">
                  <Button variant="primary" onClick={() => setStep(2)}>{t("wizard.next")}</Button>
                </div>
              </>
            ) : null}
          </div>
        ) : null}

        {step === 2 ? (
          <div className="card p-4">
            <h2 className="serif text-[16px] font-semibold">{t("wizard.gate")}</h2>
            <div className="mt-3 divide-y divide-[var(--line-subtle)]">
              {(preflight?.checks ?? []).map((check) => (
                <div key={check.key} className="flex items-start gap-2 py-2">
                  {check.ok ? stepIcon("ok") : stepIcon("failed")}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5 text-[12px] font-medium">
                      {check.label}
                      <Badge tone={check.ok ? "green" : "red"}>{check.ok ? "PASS" : "FAIL"}</Badge>
                    </div>
                    <div className="text-[10px] text-[var(--text-muted)]">{check.message}</div>
                  </div>
                </div>
              ))}
            </div>
            {preflight?.warnings.length ? (
              <div className="mt-3 rounded border border-[var(--warning-border)] bg-[var(--warning-bg)] p-2">
                <div className="mb-1 text-[11px] font-semibold text-[var(--warning-text)]">
                  {preflight.warnings.length} 条警告须逐条知悉
                </div>
                <div className="grid max-h-40 gap-1 overflow-auto scroll-thin">
                  {preflight.warnings.map((warning) => (
                    <label key={warning} className="flex items-center gap-2 text-[11px]">
                      <input type="checkbox" checked={ack.includes(warning)}
                        onChange={(event) => setAck((current) =>
                          event.target.checked ? [...current, warning] : current.filter((item) => item !== warning))} />
                      <span className="font-mono text-[10px]">{warning}</span>
                    </label>
                  ))}
                </div>
                <div className="mt-2 flex justify-end">
                  <Button size="sm" onClick={() => void runPreflight(ack)} disabled={loading}>
                    {loading ? <Spinner /> : t("wizard.refresh")}
                  </Button>
                </div>
              </div>
            ) : null}
            {!gateOk ? (
              <div className="mt-3 flex items-center gap-1 text-[11px] text-[var(--danger-text)]">
                <AlertTriangle size={12} /> {t("wizard.preflightBlocked")}
              </div>
            ) : null}
            <div className="mt-4 flex justify-between">
              <Button variant="ghost" onClick={() => setStep(1)}>{t("wizard.back")}</Button>
              <Button variant="primary" disabled={!gateOk} onClick={() => setStep(3)}>{t("wizard.next")}</Button>
            </div>
          </div>
        ) : null}

        {step === 3 ? (
          <div className="card p-4">
            <h2 className="serif text-[16px] font-semibold">{t("wizard.changed")}</h2>
            {changed.length ? (
              <div className="mt-2 max-h-64 overflow-auto rounded border border-[var(--line)] scroll-thin">
                {changed.map(({ block, text }) => (
                  <div key={block.id} className="border-b border-[var(--line-subtle)] px-2 py-1.5 last:border-b-0">
                    <div className="flex items-center gap-1.5">
                      <Badge tone="plain">{block.id}</Badge>
                      <span className="text-[10px] text-[var(--text-muted)]">{block.cn.slice(0, 40)}</span>
                    </div>
                    <div className="serif mt-0.5 text-[11px] text-[var(--success-text)]">{text.slice(0, 160)}</div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="mt-2 text-[11px] text-[var(--text-muted)]">{t("wizard.noChange")}</div>
            )}
            <div className="mt-3">
              <div className="mb-1 text-[11px] font-semibold">核定人（写入 manual_revision 清单）</div>
              <input className="input mb-2" value={reviewer}
                onChange={(event) => setReviewer(event.target.value)}
                placeholder="local-reviewer" />
              <div className="mb-1 text-[11px] font-semibold">{t("wizard.basis")}</div>
              <textarea className="textarea" rows={4} value={basis}
                placeholder={t("wizard.basisPlaceholder")}
                onChange={(event) => setBasis(event.target.value)} />
            </div>
            <div className="mt-4 flex justify-between">
              <Button variant="ghost" onClick={() => setStep(2)}>{t("wizard.back")}</Button>
              <Button variant="primary" onClick={() => setConfirmOpen(true)}>{t("wizard.start")}</Button>
            </div>
          </div>
        ) : null}

        {step === 4 && job ? (
          <div className="card p-4">
            <h2 className="serif text-[16px] font-semibold">{t("wizard.running")}</h2>
            <div className="mt-1 flex items-center gap-2">
              <Badge tone={job.status === "failed" ? "red" : job.status === "succeeded" ? "green" : "amber"}>
                {t("job." + job.status)}
              </Badge>
              <span className="font-mono text-[10px] text-[var(--text-muted)]">{job.id}</span>
              {!terminal(job.status) ? (
                <Button size="sm" className="ml-auto" onClick={() => void refreshJob(job.id)}>
                  刷新作业状态
                </Button>
              ) : null}
            </div>
            <div className="mt-3 space-y-1">
              {job.steps.map((jobStep) => (
                <div key={jobStep.key} className="flex items-start gap-2 text-[11px]">
                  {stepIcon(jobStep.status)}
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span>{jobStep.label}</span>
                      <span className="text-[9px] text-[var(--text-muted)]">{jobStep.status}</span>
                    </div>
                    {jobStep.detail ? <div className="text-[10px] text-[var(--text-secondary)]">{jobStep.detail}</div> : null}
                    {jobStep.log_tail ? (
                      <pre className="mt-0.5 max-h-20 overflow-auto rounded bg-[var(--surface-muted)] p-1 text-[9px] text-[var(--text)] scroll-thin">
                        {jobStep.log_tail}
                      </pre>
                    ) : null}
                  </div>
                </div>
              ))}
            </div>
            {job.status === "failed" || job.status === "interrupted" ? (
              <div className="mt-3 flex flex-wrap items-center gap-2">
                <span className="text-[11px] text-[var(--danger-text)]">{job.error}</span>
                {job.result?.needs_refresh ? (
                <Button size="sm" className="ml-auto" onClick={async () => {
                  try {
                    const retried = await api.retryRefresh(job.id);
                    rememberJob(retried);
                  } catch (exc) {
                    toast.push((exc as Error).message, "error");
                  }
                }}>{t("wizard.retryRefresh")}</Button>
                ) : null}
                {job.result?.backup && job.result?.written_sha256 && !job.result?.apply_started && !job.result?.apply_done ? (
                  <Button size="sm" variant="danger" onClick={async () => {
                    if (!window.confirm("从备份回滚 Step4 与证书？")) return;
                    try {
                      const rolled = await api.rollback(job.id);
                      rememberJob(rolled);
                      toast.push("已回滚到落稿前", "ok");
                    } catch (exc) {
                      toast.push((exc as Error).message, "error");
                    }
                  }}>回滚到落稿前</Button>
                ) : null}
              </div>
            ) : null}
          </div>
        ) : null}

        {step === 5 && job ? (
          <div className="card p-4">
            <h2 className="serif flex items-center gap-2 text-[16px] font-semibold">
              {job.status === "succeeded" ? <CheckCircle2 size={18} className="text-[var(--success-text)]" /> : <XCircle size={18} className="text-[var(--danger-text)]" />}
              {job.status === "succeeded" ? t("wizard.done") : t("wizard.failed")}
            </h2>
            {job.error ? <div className="mt-1 text-[11px] text-[var(--danger-text)]">{job.error}</div> : null}
            <div className="mt-2 text-[11px] text-[var(--text-secondary)]">
              {job.result?.changed_blocks ? (
                <div>{t("wizard.changed")}: {(job.result.changed_blocks as string[]).join(", ")}</div>
              ) : null}
              {job.result?.cert_sha256 ? (
                <div className="mt-1 font-mono text-[10px]">{t("wizard.cert")}: {String(job.result.cert_sha256).slice(0, 24)}…</div>
              ) : null}
            </div>
            <div className="mt-4 flex gap-2">
              <Button onClick={() => navigate(unitPath("w", wid, unitId))}>{t("wizard.backWorkspace")}</Button>
              {job.status !== "succeeded" && job.result?.backup && job.result?.written_sha256 && !job.result?.apply_started && !job.result?.apply_done ? (
                <Button variant="danger" onClick={async () => {
                  if (!window.confirm("从备份回滚 Step4 与证书？")) return;
                  try {
                    const rolled = await api.rollback(job.id);
                    rememberJob(rolled);
                    toast.push("已回滚到落稿前", "ok");
                  } catch (exc) {
                    toast.push((exc as Error).message, "error");
                  }
                }}>回滚到落稿前</Button>
              ) : null}
              {job.status !== "succeeded" && job.result?.needs_refresh ? (
                <Button variant="primary" onClick={async () => {
                  try {
                    const retried = await api.retryRefresh(job.id);
                    rememberJob(retried);
                    setStep(4);
                  } catch (exc) {
                    toast.push((exc as Error).message, "error");
                  }
                }}>{t("wizard.retryRefresh")}</Button>
              ) : null}
            </div>
          </div>
        ) : null}
      </section>

      <Modal open={confirmOpen} onOpenChange={setConfirmOpen} title={t("wizard.start")}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirmOpen(false)}>{t("common.cancel")}</Button>
            <Button variant="primary" onClick={() => void startCommit()}>{t("wizard.start")}</Button>
          </>
        }>
        <div className="text-[12px] leading-relaxed">{t("wizard.confirmTitle")}</div>
        <div className="mt-2 text-[11px] text-[var(--text-muted)]">
          {changed.length} {t("wizard.changed")} · {t("wizard.unchanged")} {Math.max(0, (unit?.blocks.length ?? 0) - changed.length)}
        </div>
      </Modal>
    </div>
  );
}
