import { useQuery } from "@tanstack/react-query";
import { Activity, RefreshCw, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { attentionApi, type AttentionMetricRow } from "../../api/m4";
import { Badge, Button, EmptyState, Spinner } from "../../components/ui";
import { useT4 } from "../../i18n_m4";

const WEEK_MS = 7 * 24 * 60 * 60 * 1000;

function metricLabel(row: AttentionMetricRow, t4: ReturnType<typeof useT4>): string {
  const key = "attention.m." + row.metric;
  const text = t4(key);
  return text === key ? row.label || row.metric : text;
}

function fmt(value: number | null, unit = ""): string {
  if (value === null || value === undefined) return "—";
  const rounded = Math.round(value * 100) / 100;
  return unit === "%" ? rounded + "%" : String(rounded);
}

function tone(row: AttentionMetricRow): "green" | "amber" | "red" | "plain" {
  if (row.value === null) return "plain";
  if (row.metric === "space.ratio") return row.value >= 60 ? "green" : "red";
  if (row.metric === "confirm.keystrokes") return row.value <= 1 ? "green" : "amber";
  if (row.metric === "resume.clicks") return row.value <= 1 ? "green" : "amber";
  if (["scroll.unexpected", "state.unexplained", "modal.nonconflict"].includes(row.metric)) {
    return row.value === 0 ? "green" : "red";
  }
  return "plain";
}

export function AttentionPage() {
  const t4 = useT4();
  const [scope, setScope] = useState<"7d" | "all">("7d");
  const since = scope === "7d" ? new Date(Date.now() - WEEK_MS).toISOString() : "";
  const query = useQuery({
    queryKey: ["attention", scope],
    queryFn: () => attentionApi.report(since),
    refetchInterval: 60000,
  });

  const rows = query.data?.metrics ?? [];
  const disabled = query.data?.enabled === false;

  return (
    <div className="mx-auto max-w-[1180px] p-4">
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Activity size={16} className="text-[var(--primary-bg)]" />
        <h1 className="serif text-[18px] font-semibold">{t4("attention.title")}</h1>
        {disabled ? <Badge tone="amber">{t4("attention.disabled")}</Badge> : <Badge tone="green">local</Badge>}
        <div className="ml-auto flex items-center gap-1">
          <Button variant={scope === "7d" ? "primary" : "ghost"} onClick={() => setScope("7d")}>
            {t4("attention.since7")}
          </Button>
          <Button variant={scope === "all" ? "primary" : "ghost"} onClick={() => setScope("all")}>
            {t4("attention.all")}
          </Button>
          <Button variant="ghost" onClick={() => void query.refetch()}>
            <RefreshCw size={12} /> {t4("attention.refresh")}
          </Button>
        </div>
      </div>

      <p className="mb-3 text-[11px] text-[var(--text-secondary)]">{t4("attention.hint")}</p>

      {query.isLoading ? <Spinner /> : query.isError ? (
        <div className="flex items-center gap-2 text-[12px] text-[var(--danger-text)]">
          <ShieldAlert size={14} /> {(query.error as Error).message}
        </div>
      ) : rows.length === 0 ? (
        <EmptyState text={t4("attention.empty")} />
      ) : (
        <div className="card overflow-hidden">
          <table className="w-full text-[11px]">
            <thead className="bg-[var(--surface-muted)] text-left text-[10px] uppercase tracking-wide text-[var(--text-muted)]">
              <tr>
                <th className="px-3 py-2">{t4("attention.metric")}</th>
                <th className="px-3 py-2 text-right">{t4("attention.value")}</th>
                <th className="px-3 py-2">{t4("attention.target")}</th>
                <th className="px-3 py-2 text-right">{t4("attention.samples")}</th>
                <th className="px-3 py-2 text-right">{t4("attention.avg")}</th>
                <th className="px-3 py-2 text-right">{t4("attention.peak")}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.metric} className="border-t border-[var(--line-subtle)]">
                  <td className="px-3 py-2">
                    <div className="font-medium text-[var(--text)]">{metricLabel(row, t4)}</div>
                    <div className="font-mono text-[9px] text-[var(--text-muted)]">{row.metric}</div>
                  </td>
                  <td className="px-3 py-2 text-right">
                    <Badge tone={tone(row)}>{fmt(row.value, row.unit)}</Badge>
                  </td>
                  <td className="px-3 py-2 text-[var(--text-secondary)]">{row.target || "—"}</td>
                  <td className="px-3 py-2 text-right">{row.n}</td>
                  <td className="px-3 py-2 text-right">{fmt(row.n ? row.avg : null)}</td>
                  <td className="px-3 py-2 text-right">{fmt(row.n ? row.peak : null)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="mt-2 flex flex-wrap items-center gap-2 text-[10px] text-[var(--text-muted)]">
        {(rows.filter((row) => row.source === "derived")).length ? (
          <Badge tone="plain">{t4("attention.derived")}：{rows
            .filter((row) => row.source === "derived").map((row) => metricLabel(row, t4)).join("、")}</Badge>
        ) : null}
      </div>
    </div>
  );
}
