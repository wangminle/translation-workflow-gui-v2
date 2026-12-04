import { useQuery } from "@tanstack/react-query";
import { Fragment, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { auditApi } from "../../api/m4";
import type { AuditEntry } from "../../api/types";
import { Badge, Button, Chip, EmptyState, Spinner, Tip } from "../../components/ui";
import { useT } from "../../i18n";
import { unitPath } from "../../lib/route";

const RESULT_TONE: Record<string, "green" | "red" | "amber" | "plain"> = {
  ok: "green", rejected: "red", failed: "red", conflict: "amber", blocked: "amber",
};

function toIso(local: string): string {
  // datetime-local 给出 "YYYY-MM-DDTHH:mm"；补上秒后与审计时间戳（+08:00）按字符串可比。
  return local ? local + (local.length === 16 ? ":00" : "") : "";
}

function categoryLabel(t: (key: string) => string, key: string | null, fallback: string): string {
  if (!key) return fallback;
  const text = t("audit.cat." + key);
  return text === "audit.cat." + key ? fallback : text;
}

function EntryLine({ row, t, highlight, onClick }: {
  row: AuditEntry; t: (key: string) => string; highlight?: boolean; onClick?: () => void;
}) {
  const link = row.workspace_id && row.unit_id
    ? unitPath("w", row.workspace_id, row.unit_id, row.block_id || undefined) : null;
  return (
    <div onClick={onClick}
      className={"flex items-start gap-2 border-b border-[var(--line-subtle)] px-2 py-1.5 text-[11px] " +
        (onClick ? "cursor-pointer " : "") +
        (highlight ? "bg-[var(--active-bg)]" : onClick ? "hover:bg-[var(--surface-hover)]" : "")}>
      <span className="shrink-0 whitespace-nowrap font-mono text-[10px] text-[var(--text-muted)]">
        #{row.id} {row.ts.replace("T", " ").slice(0, 19)}
      </span>
      <span className="shrink-0">{row.actor || "—"}</span>
      {row.category ? (
        <Badge tone={RESULT_TONE[row.result] ?? "plain"}>{categoryLabel(t, row.category, row.category_label || row.category)}</Badge>
      ) : null}
      <span className="shrink-0 font-mono text-[10px]">{row.action}</span>
      <span className="min-w-0 flex-1 break-words text-[var(--text)]">{row.summary || JSON.stringify(row.detail)}</span>
      {link ? (
        <Link className="btn btn-ghost btn-sm shrink-0" to={link} onClick={(event) => event.stopPropagation()}>
          {row.block_id || row.unit_id}
        </Link>
      ) : null}
      {row.result ? <Badge tone={RESULT_TONE[row.result] ?? "plain"}>{row.result}</Badge> : null}
      {!row.chained ? <Tip label="哈希链启用前的历史记录，不参与链校验"><Badge tone="plain">未链</Badge></Tip> : null}
    </div>
  );
}

export function AuditPage() {
  const t = useT();
  const [category, setCategory] = useState("");
  const [action, setAction] = useState("");
  const [actor, setActor] = useState("");
  const [workspace, setWorkspace] = useState("");
  const [unit, setUnit] = useState("");
  const [block, setBlock] = useState("");
  const [job, setJob] = useState("");
  const [since, setSince] = useState("");
  const [until, setUntil] = useState("");
  const [selected, setSelected] = useState<number | null>(null);

  const params = useMemo(() => ({
    category, action, actor, workspace_id: workspace, unit_id: unit, block_id: block,
    job_id: job, since: toIso(since), until: toIso(until), limit: "300",
  }), [category, action, actor, workspace, unit, block, job, since, until]);

  const query = useQuery({ queryKey: ["audit", params], queryFn: () => auditApi.list(params) });
  const categories = useQuery({ queryKey: ["audit-categories"], queryFn: auditApi.categories });
  const integrity = useQuery({ queryKey: ["audit-integrity"], queryFn: auditApi.integrity });
  const workspaces = useQuery({ queryKey: ["workspaces"], queryFn: () => api.workspaces(false) });
  const context = useQuery({
    queryKey: ["audit-context", selected],
    queryFn: () => auditApi.context(selected as number, 6),
    enabled: selected !== null,
  });

  const names = useMemo(() => {
    const map = new Map<string, string>();
    for (const info of workspaces.data ?? []) map.set(info.id, info.book_name || info.path.split("/").slice(-1)[0]);
    return map;
  }, [workspaces.data]);

  const filtered = Boolean(category || action || actor || workspace || unit || block || job || since || until);
  const clear = () => {
    setCategory(""); setAction(""); setActor(""); setWorkspace(""); setUnit("");
    setBlock(""); setJob(""); setSince(""); setUntil("");
  };

  return (
    <div className="mx-auto w-full max-w-[1240px] overflow-auto p-5 scroll-thin">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="serif text-[18px] font-semibold">{t("audit.title")}</h1>
        {integrity.data ? (
          integrity.data.ok ? (
            <Badge tone="green">{t("audit.integrityOk").replace("{n}", String(integrity.data.checked))}</Badge>
          ) : (
            <Tip label={t("audit.integrityBroken").replace("{id}", String(integrity.data.first_break?.id ?? "?"))}>
              <Badge tone="red">{t("audit.integrityBroken").replace("{id}", String(integrity.data.first_break?.id ?? "?"))}</Badge>
            </Tip>
          )
        ) : null}
        {integrity.isError ? <Badge tone="amber">{(integrity.error as Error).message}</Badge> : null}
      </div>

      <div className="card mt-3 p-3">
        <div className="flex flex-wrap items-center gap-1">
          <Chip active={category === ""} onClick={() => setCategory("")}>
            {t("audit.allCategories")} <span className="text-[9px]">
              {(categories.data ?? []).reduce((sum, c) => sum + c.count, 0)}
            </span>
          </Chip>
          {(categories.data ?? []).map((item) => (
            <Chip key={item.key} active={category === item.key} onClick={() => setCategory(item.key)}
              title={item.high_sensitivity ? t("audit.highSensitivity") : item.label}>
              {categoryLabel(t, item.key, item.label)} <span className="text-[9px]">{item.count}</span>
              {item.high_sensitivity ? <span className="ml-1 text-[9px] text-[var(--warning-text)]">★</span> : null}
            </Chip>
          ))}
        </div>
        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <input className="input w-[170px]" placeholder={t("audit.action")} value={action} onChange={(e) => setAction(e.target.value)} />
          <input className="input w-[130px]" placeholder={t("audit.actor")} value={actor} onChange={(e) => setActor(e.target.value)} />
          <select className="select w-[170px]" value={workspace} onChange={(e) => setWorkspace(e.target.value)}>
            <option value="">{t("audit.workspaceAll")}</option>
            {(workspaces.data ?? []).map((info) => (
              <option key={info.id} value={info.id}>{names.get(info.id)}</option>
            ))}
          </select>
          <input className="input w-[130px]" placeholder={t("audit.unit")} value={unit} onChange={(e) => setUnit(e.target.value)} />
          <input className="input w-[120px]" placeholder={t("audit.block")} value={block} onChange={(e) => setBlock(e.target.value)} />
          <input className="input w-[130px]" placeholder={t("audit.job")} value={job} onChange={(e) => setJob(e.target.value)} />
          <label className="flex items-center gap-1 text-[10px] text-[var(--text-muted)]">
            {t("audit.since")}
            <input className="input" type="datetime-local" value={since} onChange={(e) => setSince(e.target.value)} />
          </label>
          <label className="flex items-center gap-1 text-[10px] text-[var(--text-muted)]">
            {t("audit.until")}
            <input className="input" type="datetime-local" value={until} onChange={(e) => setUntil(e.target.value)} />
          </label>
          {filtered ? <Button size="sm" variant="ghost" onClick={clear}>{t("audit.clear")}</Button> : null}
        </div>
      </div>

      {query.isLoading ? <div className="mt-3"><Spinner label={t("common.loading")} /></div> : null}
      {query.isError ? (
        <div className="card mt-3 text-[12px] text-[var(--danger-text)]">{(query.error as Error).message}</div>
      ) : null}

      <div className={"card mt-3 overflow-hidden " + (selected !== null ? "mr-[340px]" : "")}>
        {query.data?.length ? (
          <div>
            <div className="flex items-center gap-2 border-b border-[var(--line)] bg-[var(--surface-muted)] px-2 py-1 text-[10px] font-semibold text-[var(--text-secondary)]">
              <span className="w-[128px]">{t("audit.time")}</span>
              <span className="w-[64px]">{t("audit.actor")}</span>
              <span className="w-[76px]">{t("audit.action")}</span>
              <span className="flex-1">{t("audit.summary")}</span>
              <span>{t("audit.target")}</span>
              <span>{t("audit.result")}</span>
            </div>
            {query.data.map((row) => (
              <EntryLine key={row.id} row={row} t={t} highlight={row.id === selected}
                onClick={() => setSelected(row.id)} />
            ))}
          </div>
        ) : !query.isLoading ? <EmptyState text={t("audit.empty")} /> : null}
      </div>

      {selected !== null ? (
        <>
          <div className="drawer-overlay" onClick={() => setSelected(null)} />
          <div className="drawer-panel" role="dialog" aria-label={t("audit.context")} data-tab="audit-context">
            <div className="flex items-center justify-between border-b border-[var(--line)] px-4 py-2.5">
              <div className="text-[12px] font-semibold">{t("audit.context")}</div>
              <Button size="sm" variant="ghost" onClick={() => setSelected(null)}>✕</Button>
            </div>
            <div className="min-h-0 flex-1 overflow-auto p-2 scroll-thin">
              <div className="px-2 pb-2 text-[10px] text-[var(--text-muted)]">
                {t("audit.contextHint").replace("{id}", String(selected))}
              </div>
              {context.isLoading ? <Spinner label={t("common.loading")} /> : null}
              {(context.data ?? []).map((row) => (
                <Fragment key={row.id}>
                  <EntryLine row={row} t={t} highlight={row.id === selected} onClick={() => setSelected(row.id)} />
                  {row.id === selected ? (
                    <details open className="border-b border-[var(--line-subtle)] bg-[var(--surface-muted)] px-4 py-2">
                      <summary className="cursor-pointer text-[10px] font-semibold text-[var(--text-secondary)]">{t("audit.detail")}</summary>
                      <pre className="mt-1 max-h-72 overflow-auto rounded bg-[var(--canvas)] p-2 text-[10px] text-[var(--text)] scroll-thin">
                        {JSON.stringify(row.detail, null, 2)}
                      </pre>
                    </details>
                  ) : null}
                </Fragment>
              ))}
            </div>
          </div>
        </>
      ) : null}
    </div>
  );
}
