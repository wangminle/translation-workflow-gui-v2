/**
 * 生产写入闸门状态（WBS 3.8）：只在正式批次上出现。
 *
 * 默认显示「已锁」；管理员打开 allow_production_write 后，操作人仍须手输
 * 确认短语、填写理由并领取有时限的解锁。锁定/解锁都记入审计。
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, Unlock } from "lucide-react";
import { useState } from "react";
import { api } from "../../api/client";
import type { UnitWorkspace } from "../../api/types";
import { Badge, Button, Modal, useToast } from "../../components/ui";
import { useT4 } from "../../i18n_m4";

export function ProductionGateBadge({
  wid, unit, batchKind, readonly = false, global = false, inline = false,
}: {
  wid: string;
  unit?: UnitWorkspace;
  batchKind?: string;
  readonly?: boolean;
  /** 首页/发布页没有具体单元时显示全局闸门状态。 */
  global?: boolean;
  /** true 用于页面内嵌；false 用于底部真相条（自带分隔符）。 */
  inline?: boolean;
}) {
  const t = useT4();
  const toast = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [phrase, setPhrase] = useState("");
  const [reason, setReason] = useState("");
  const [minutes, setMinutes] = useState(30);
  const [busy, setBusy] = useState(false);

  const production = global || (batchKind ?? unit?.batch_kind) === "production";
  const statusKey = ["production-status", wid || "global"];
  const statusQ = useQuery({
    queryKey: statusKey,
    queryFn: api.productionStatus,
    enabled: production,
    refetchInterval: 30_000,
  });
  if (!production) return null;

  const status = statusQ.data;
  const unlocked = Boolean(status?.unlocked);
  const adminEnabled = Boolean(status?.admin_enabled);
  const tone = !adminEnabled ? "amber" : unlocked ? "green" : "red";
  const label = !adminEnabled ? t("production.adminDisabled")
    : unlocked ? t("production.unlocked", { until: status?.unlocked_until ?? "" })
      : t("production.locked");
  const hint = unlocked
    ? t("production.unlockedHint", { by: status?.unlocked_by ?? "", reason: status?.unlocked_reason ?? "" })
    : (status?.locked_reason || t("production.lockedHint"));

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["production-status"] });
    void queryClient.invalidateQueries({ queryKey: ["config"] });
  };

  const unlock = async () => {
    setBusy(true);
    try {
      await api.productionUnlock({ confirm_phrase: phrase, reason, unlock_minutes: minutes });
      toast.push(t("production.unlockOk"), "ok");
      setOpen(false);
      setPhrase("");
      setReason("");
      refresh();
    } catch (error) {
      toast.push((error as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  const relock = async () => {
    try {
      await api.productionLock();
      toast.push(t("production.lockOk"), "ok");
      refresh();
    } catch (error) {
      toast.push((error as Error).message, "error");
    }
  };

  const bar = (
    <span
      className={inline
        ? "inline-flex flex-wrap items-center gap-2 text-[11px]"
        : "inline-flex items-center gap-1"}
      data-testid="production-gate" title={hint}>
      {unlocked ? <Unlock size={11} /> : <Lock size={11} />}
      <span className={inline ? "font-semibold" : undefined}>{t("production.gate")}：</span>
      <Badge tone={tone}>{label}</Badge>
      {adminEnabled && !unlocked && !readonly ? (
        <Button size="sm" variant="ghost" onClick={() => setOpen(true)}>
          {t("production.unlock")}
        </Button>
      ) : null}
      {adminEnabled && unlocked && !readonly ? (
        <Button size="sm" variant="ghost" onClick={() => void relock()}>
          {t("production.relock")}
        </Button>
      ) : null}
    </span>
  );

  return (
    <>
      {inline ? null : <span className="truth-sep">|</span>}
      {bar}
      <Modal open={open} onOpenChange={setOpen} width={520} title={t("production.unlock")}
        footer={
          <>
            <Button variant="ghost" onClick={() => setOpen(false)} disabled={busy}>
              {t("common.cancel")}
            </Button>
            <Button variant="primary" onClick={() => void unlock()}
              disabled={busy || !phrase.trim() || !reason.trim()}>
              {t("production.unlock")}
            </Button>
          </>
        }>
        <div className="mb-2 text-[11px] text-[var(--warning-text)]">{t("production.lockedHint")}</div>
        <label className="mt-2 block text-[11px] font-semibold">
          {t("production.phrase")}
          <span className="ml-2 text-[10px] font-normal text-[var(--text-muted)]">
            {t("production.phraseHint", { phrase: status?.confirm_phrase ?? "" })}
          </span>
        </label>
        <input className="input mt-1 w-full" value={phrase}
          onChange={(event) => setPhrase(event.target.value)} />
        <label className="mt-2 block text-[11px] font-semibold">{t("production.reason")}</label>
        <textarea className="textarea mt-1 h-20 w-full" value={reason}
          onChange={(event) => setReason(event.target.value)} />
        <label className="mt-2 block text-[11px] font-semibold">{t("production.minutes")}</label>
        <input className="input mt-1 w-28" type="number" min={1} max={240} value={minutes}
          onChange={(event) => setMinutes(Number(event.target.value) || 30)} />
      </Modal>
    </>
  );
}