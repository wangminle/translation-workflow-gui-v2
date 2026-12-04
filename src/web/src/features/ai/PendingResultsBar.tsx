import { useQuery } from "@tanstack/react-query";
import { aiApi } from "../../api/m4";
import { Badge } from "../../components/ui";
import { useT4 } from "../../i18n_m4";

const OPEN = new Set(["queued", "running", "pending_review", "stale"]);

/**
 * 待处理结果区（WBS 4.2）：列出本章所有未处置的 AI 结果，包括因基线变化而迟到的结果。
 * 它们永远不会自动写进草稿，只能由人点回对应段落后比对、采纳或放弃。
 */
export function PendingResultsBar({ wid, unitId, onJump }: {
  wid: string; unitId: string; onJump: (blockId: string) => void;
}) {
  const t4 = useT4();
  const query = useQuery({
    queryKey: ["proposals", wid, unitId, "all"],
    queryFn: () => aiApi.proposals.list(wid, unitId),
    refetchInterval: (q) => ((q.state.data ?? []).some((p) => p.status === "queued" || p.status === "running")
      ? 1500 : 10000),
  });
  const open = (query.data ?? []).filter((proposal) => OPEN.has(proposal.status));
  if (!open.length) return null;
  const staleCount = open.filter((proposal) => proposal.status === "stale").length;
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-[var(--line)] bg-[var(--surface-muted)] px-3 py-1.5 text-[11px]"
      data-testid="pending-results">
      <span className="font-semibold text-[var(--warning-text)]">{t4("pending.title")}（{open.length}）</span>
      {staleCount ? <Badge tone="amber">{t4("ai.status.stale")} {staleCount}</Badge> : null}
      <span className="text-[10px] text-[var(--text-muted)]">{t4("pending.hint")}</span>
      <div className="flex max-h-16 flex-wrap gap-1 overflow-auto scroll-thin">
        {open.map((proposal) => (
          <button key={proposal.id} onClick={() => onJump(proposal.block_id)}
            className={"rounded border px-1.5 py-0.5 font-mono text-[10px] " +
              (proposal.status === "stale" ? "border-[var(--warning-border)] bg-[var(--warning-bg)] text-[var(--warning-text)]"
                : "border-[var(--success-border)] bg-[var(--success-bg)] text-[var(--success-text)]")}>
            {proposal.block_id} · {proposal.kind}
          </button>
        ))}
      </div>
    </div>
  );
}
