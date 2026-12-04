import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, BookOpen, FolderPlus, Target } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api/client";
import type { WorkspaceInfo } from "../../api/types";
import { Badge, Button, EmptyState, ProgressBar, Spinner, useToast } from "../../components/ui";
import { useT } from "../../i18n";
import { logMetric } from "../../lib/metrics";
import { unitPath } from "../../lib/route";
import { useUi } from "../../store/ui";
import { ProductionGateBadge } from "../workspace/ProductionGateBadge";

function BatchBadge({ info }: { info: WorkspaceInfo }) {
  const t = useT();
  const kind = info.batch_kind;
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Badge tone={kind === "production" ? "blue" : kind === "test" ? "purple" : "plain"}>
        {t("batch." + kind)}
      </Badge>
      <Badge tone={info.readonly ? "amber" : "green"}>
        {info.readonly ? t("batch.readonly") : t("batch.writable")}
      </Badge>
      {info.track ? <Badge tone="plain">{t("batch." + info.track)}</Badge> : null}
    </div>
  );
}

function ContinueCard({ infos }: { infos: WorkspaceInfo[] }) {
  const t = useT();
  const navigate = useNavigate();
  const { lastWorkspace, setLastWorkspace } = useUi();
  const candidate = useMemo(() => {
    const preferred = infos.find((x) => x.id === lastWorkspace && x.position);
    if (preferred) return preferred;
    return infos.find((x) => x.position) ?? infos[0];
  }, [infos, lastWorkspace]);

  const detail = useQuery({
    queryKey: ["detail", candidate?.id],
    queryFn: () => api.detail(candidate!.id),
    enabled: Boolean(candidate?.id),
  });
  const target = useUi((s) => s.dailyTarget);
  const today = detail.data?.today_confirmed ?? 0;
  const position = candidate?.position ?? detail.data?.last_position ?? null;

  const open = () => {
    if (!candidate) return;
    logMetric("resume.clicks", 1, { from: position?.unit_id ? "position" : "workspace" });
    setLastWorkspace(candidate.id);
    navigate(position?.unit_id
      ? unitPath("w", candidate.id, position.unit_id, position.block_id || undefined)
      : "/w/" + encodeURIComponent(candidate.id));
  };

  return (
    <div className="card flex flex-col gap-4 p-5 md:flex-row md:items-center">
      <div className="min-w-0 flex-1">
        <div className="text-[11px] uppercase tracking-wide text-[var(--text-muted)]">{t("home.title")}</div>
        <div className="serif mt-1 text-[22px] font-semibold">
          {candidate ? candidate.book_name : t("home.empty")}
        </div>
        <div className="mt-1 truncate text-[12px] text-[var(--text-secondary)]">
          {candidate ? candidate.path.split("/").slice(-2).join(" / ") : ""}
        </div>
        {candidate ? (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <BatchBadge info={candidate} />
            <Badge tone="plain">{candidate.unit_count} {t("home.units")}</Badge>
            <Badge tone="plain">{candidate.stats.opinions} {t("home.opinions")}</Badge>
          </div>
        ) : null}
      </div>
      <div className="w-full md:w-[300px]">
        <div className="mb-1 flex items-center justify-between text-[11px] text-[var(--text-secondary)]">
          <span className="inline-flex items-center gap-1"><Target size={12} /> {t("home.today")}</span>
          <span>{today} / {target}</span>
        </div>
        <ProgressBar value={target ? today / target : 0} />
        <Button variant="primary" className="mt-3 w-full justify-center" onClick={open}
          disabled={!candidate}>
          {t("home.continue")} <ArrowRight size={14} />
        </Button>
        <div className="mt-1 text-center text-[10px] text-[var(--text-muted)]">{t("home.continueHint")}</div>
      </div>
    </div>
  );
}

export function HomePage() {
  const t = useT();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const toast = useToast();
  const [path, setPath] = useState("");
  const [showRegister, setShowRegister] = useState(false);
  const { setLastWorkspace } = useUi();

  const workspaces = useQuery({ queryKey: ["workspaces"], queryFn: () => api.workspaces(false) });
  const register = useMutation({
    mutationFn: (value: string) => api.register(value),
    onSuccess: (info) => {
      toast.push(t("home.register") + " ✓", "ok");
      setPath("");
      setShowRegister(false);
      queryClient.invalidateQueries({ queryKey: ["workspaces"] });
      setLastWorkspace(info.id);
    },
    onError: (error: Error) => toast.push(error.message, "error"),
  });

  const infos = workspaces.data ?? [];
  const production = infos.filter((x) => x.batch_kind !== "test");
  const test = infos.filter((x) => x.batch_kind === "test");

  const open = (info: WorkspaceInfo) => {
    setLastWorkspace(info.id);
    navigate(info.position?.unit_id
      ? unitPath("w", info.id, info.position.unit_id, info.position.block_id || undefined)
      : "/w/" + encodeURIComponent(info.id));
  };

  const renderList = (items: WorkspaceInfo[]) => (
    <div className="grid grid-cols-1 gap-3 xl:grid-cols-2">
      {items.map((info) => (
        <div key={info.id} className="card flex flex-col gap-3 p-4">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="serif text-[16px] font-semibold">{info.book_name || "未识别书目"}</div>
              <div className="truncate text-[11px] text-[var(--text-muted)]" title={info.path}>
                {info.path.split("/").slice(-2).join(" / ")}
              </div>
            </div>
            <Button size="sm" onClick={() => open(info)}>
              <BookOpen size={13} /> {t("home.open")}
            </Button>
          </div>
          <BatchBadge info={info} />
          <div className="grid grid-cols-3 gap-2 text-center">
            <div className="rounded-md bg-[var(--surface-muted)] py-1.5">
              <div className="text-[15px] font-semibold">{info.unit_count}</div>
              <div className="text-[10px] text-[var(--text-muted)]">{t("home.units")}</div>
            </div>
            <div className="rounded-md bg-[var(--surface-muted)] py-1.5">
              <div className="text-[15px] font-semibold">{info.stats.opinions}</div>
              <div className="text-[10px] text-[var(--text-muted)]">{t("home.opinions")}</div>
            </div>
            <div className="rounded-md bg-[var(--surface-muted)] py-1.5">
              <div className="text-[15px] font-semibold">{info.stats.confirmed}</div>
              <div className="text-[10px] text-[var(--text-muted)]">{t("home.confirmed")}</div>
            </div>
          </div>
        </div>
      ))}
    </div>
  );

  return (
    <div className="mx-auto w-full max-w-[1180px] overflow-auto p-5 scroll-thin">
      {workspaces.isLoading ? (
        <div className="p-8"><Spinner label={t("common.loading")} /></div>
      ) : null}
      {workspaces.error ? (
        <div className="card p-4 text-[12px] text-[var(--danger-text)]">{(workspaces.error as Error).message}</div>
      ) : null}
      {infos.length ? <ContinueCard infos={infos} /> : null}

      <div className="card mt-3 flex flex-wrap items-center gap-3 px-4 py-2.5" data-testid="home-production-gate">
        <ProductionGateBadge wid="" global inline />
        <span className="text-[10px] text-[var(--text-muted)]">正式批次（7-成果输出/）</span>
      </div>

      <div className="mt-5 flex items-center justify-between">
        <h2 className="serif text-[16px] font-semibold">{t("home.batches")}</h2>
        <Button size="sm" variant="ghost" onClick={() => setShowRegister((v) => !v)}>
          <FolderPlus size={13} /> {t("home.register")}
        </Button>
      </div>

      {showRegister ? (
        <div className="card mt-2 flex flex-col gap-2 p-3 sm:flex-row sm:items-center">
          <input className="input flex-1" value={path} placeholder={t("home.pathPlaceholder")}
            onChange={(event) => setPath(event.target.value)} />
          <Button variant="primary" disabled={!path.trim() || register.isPending}
            onClick={() => register.mutate(path.trim())}>
            {register.isPending ? <Spinner /> : t("home.register")}
          </Button>
          <div className="text-[10px] text-[var(--text-muted)] sm:max-w-[240px]">{t("home.registerHint")}</div>
        </div>
      ) : null}

      {!workspaces.isLoading && infos.length === 0 ? (
        <div className="card mt-3"><EmptyState text={t("home.empty")} /></div>
      ) : null}

      {production.length ? (
        <section className="mt-4">
          <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">
            {t("batch.production")}
          </div>
          {renderList(production)}
        </section>
      ) : null}
      {test.length ? (
        <section className="mt-5">
          <div className="mb-2 text-[11px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">
            {t("batch.test")}
          </div>
          {renderList(test)}
        </section>
      ) : null}
    </div>
  );
}
