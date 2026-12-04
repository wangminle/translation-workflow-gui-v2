import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ExternalLink } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../../api/client";
import type { CheckupItem } from "../../api/types";
import { Badge, Button, Chip, EmptyState, Spinner } from "../../components/ui";
import { useT } from "../../i18n";
import { unitPath } from "../../lib/route";

const CATEGORIES = ["all", "structure", "alignment", "integrity", "evidence", "norms"] as const;

function severityTone(severity: string) {
  return severity === "error" ? "red" : severity === "warn" ? "amber" : "plain";
}

export function CheckupPage() {
  const t = useT();
  const { wid = "" } = useParams();
  const navigate = useNavigate();
  const [category, setCategory] = useState<(typeof CATEGORIES)[number]>("all");
  const [severity, setSeverity] = useState<"all" | "error" | "warn" | "info">("all");
  const query = useQuery({ queryKey: ["checkup", wid], queryFn: () => api.checkup(wid) });
  const report = query.data;
  const items = useMemo(() => {
    const list = report?.items ?? [];
    return list.filter((item) =>
      (category === "all" || item.category === category) &&
      (severity === "all" || item.severity === severity));
  }, [report, category, severity]);

  const jump = (item: CheckupItem) => {
    navigate(unitPath("w", wid, item.unit_id, item.block_id || undefined));
  };

  return (
    <div className="mx-auto w-full max-w-[1100px] overflow-auto p-5 scroll-thin">
      <div className="mb-3 flex items-center gap-2">
        <Link className="btn btn-ghost btn-sm" to={"/w/" + encodeURIComponent(wid)}><ArrowLeft size={13} /></Link>
        <h1 className="serif text-[18px] font-semibold">{t("checkup.title")}</h1>
        <span className="ml-auto text-[10px] text-[var(--text-muted)]">{report?.generated_at}</span>
      </div>
      <div className="mb-2 text-[11px] text-[var(--text-secondary)]">{t("checkup.hint")}</div>

      {query.isLoading ? <Spinner label={t("common.loading")} /> : null}
      {report ? (
        <>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {[
              ["checkup.total", report.summary.total, "plain"],
              ["checkup.error", report.summary.error, "red"],
              ["checkup.warn", report.summary.warn, "amber"],
              ["checkup.info", report.summary.info, "plain"],
            ].map(([label, value, tone]) => (
              <div key={String(label)} className="card p-3">
                <div className="text-[10px] text-[var(--text-muted)]">{t(String(label))}</div>
                <div className="mt-1 flex items-center gap-2">
                  <span className="text-[22px] font-semibold">{String(value)}</span>
                  <Badge tone={tone as "plain"}>{t(String(label))}</Badge>
                </div>
              </div>
            ))}
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-1">
            {CATEGORIES.map((key) => (
              <Chip key={key} active={category === key} onClick={() => setCategory(key)}>
                {t("checkup.category." + key)}
                {report.summary.by_category[key] ? (
                  <span className="text-[9px]">{report.summary.by_category[key]}</span>
                ) : null}
              </Chip>
            ))}
            <span className="mx-1 text-[var(--line)]">|</span>
            {(["all", "error", "warn", "info"] as const).map((key) => (
              <Chip key={key} active={severity === key} onClick={() => setSeverity(key)}>
                {key === "all" ? t("filters.all") : t("checkup." + key)}
              </Chip>
            ))}
          </div>

          <div className="card mt-3 divide-y divide-[var(--line-subtle)]">
            {items.length ? items.map((item, index) => (
              <div key={index} className="flex items-start gap-2 px-3 py-2">
                <Badge tone={severityTone(item.severity) as "red"}>{t("checkup." + item.severity)}</Badge>
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-1.5 text-[12px]">
                    <span className="font-mono text-[10px] text-[var(--text-muted)]">{item.code}</span>
                    <span>{item.message}</span>
                    {item.is_upstream_defect ? <Badge tone="purple">{t("checkup.upstream")}</Badge> : null}
                  </div>
                  <div className="text-[10px] text-[var(--text-muted)]">
                    {item.unit_name}{item.block_id ? " · " + item.block_id : ""}
                    {item.detail ? " · " + item.detail.slice(0, 120) : ""}
                  </div>
                </div>
                {item.block_id ? (
                  <Button size="sm" variant="ghost" onClick={() => jump(item)}>
                    <ExternalLink size={11} /> {t("checkup.jump")}
                  </Button>
                ) : null}
              </div>
            )) : <EmptyState text={t("checkup.empty")} />}
          </div>
        </>
      ) : null}
    </div>
  );
}
