import { useQuery } from "@tanstack/react-query";
import { Activity, BookOpenCheck, ClipboardList, Gavel, ScrollText } from "lucide-react";
import { NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api/client";
import { LanguageToggle } from "./components/LanguageToggle";
import { ThemeToggleButton } from "./components/ThemeToggleButton";
import { Badge, Tip } from "./components/ui";
import { useT } from "./i18n";
import { useT4 } from "./i18n_m4";
import { AttentionPage } from "./features/attention/AttentionPage";
import { AuditPage } from "./features/audit/AuditPage";
import { CandidatesPage } from "./features/candidates/CandidatesPage";
import { CheckupPage } from "./features/checkup/CheckupPage";
import { CommitWizard } from "./features/commit-wizard/CommitWizard";
import { HomePage } from "./features/home-plan/HomePage";
import { ReleaseGatePage } from "./features/release-gate/ReleaseGatePage";
import { StaleApprovalBadge } from "./features/release-gate/StaleApprovalBadge";
import { WorkspacePage } from "./features/workspace/WorkspacePage";

export function EngineBadge() {
  const t = useT();
  const { data, isError } = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30000 });
  const engine = (data?.engine ?? {}) as Record<string, unknown>;
  const readonly = isError || !data || Boolean(engine.readonly);
  const label = readonly ? t("nav.readonly") : t("nav.ready");
  return (
    <Tip label={String(engine.reason || engine.version || "")}>
      <span className="engine-status" data-testid="engine-status">
        <Badge tone={readonly ? "amber" : "green"}>
          <span className="engine-status-full">
            {t("nav.engine")} · {label} · {String(engine.version || "—")}
          </span>
          <span className="engine-status-compact">{label}</span>
        </Badge>
      </span>
    </Tip>
  );
}

function AppVersionBadge() {
  const t = useT();
  const { data } = useQuery({ queryKey: ["health"], queryFn: api.health });
  const version = String((data as Record<string, unknown> | undefined)?.version || "");
  return (
    <Tip label={t("nav.appVersion")}>
      <span className="app-version" data-testid="app-version">
        v{version || "—"}
      </span>
    </Tip>
  );
}

export function App() {
  const t = useT();
  const t4 = useT4();

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-brand flex min-w-0 shrink-0 items-center gap-2 text-[13px] font-semibold">
          <BookOpenCheck size={16} className="shrink-0 text-[var(--primary-bg)]" aria-hidden="true" />
          <span className="topbar-brand-title serif truncate">{t("app.title")}</span>
        </div>
        <nav className="topbar-nav flex min-w-0 flex-1 items-center gap-1 text-[12px]">
          <NavLink to="/" end className={({ isActive }) => "btn btn-ghost btn-sm shrink-0" + (isActive ? " nav-link-active" : "")}>
            <ClipboardList size={13} /> {t("nav.home")}
          </NavLink>
          <NavLink to="/audit" className={({ isActive }) => "btn btn-ghost btn-sm shrink-0" + (isActive ? " nav-link-active" : "")}>
            <ScrollText size={13} /> {t("nav.audit")}
          </NavLink>
          <NavLink to="/release" className={({ isActive }) => "btn btn-ghost btn-sm shrink-0" + (isActive ? " nav-link-active" : "")}>
            <Gavel size={13} /> {t4("release.title")}
          </NavLink>
          <NavLink to="/attention" className={({ isActive }) => "btn btn-ghost btn-sm shrink-0" + (isActive ? " nav-link-active" : "")}>
            <Activity size={13} /> {t4("attention.title")}
          </NavLink>
        </nav>
        <div className="topbar-actions flex shrink-0 items-center gap-2">
          <StaleApprovalBadge />
          <AppVersionBadge />
          <EngineBadge />
          <LanguageToggle />
          <ThemeToggleButton />
        </div>
      </header>
      <main className="app-body">
        <Routes>
          <Route path="/" element={<HomePage />} />
          <Route path="/w/:wid/*" element={<WorkspacePage />} />
          <Route path="/checkup/:wid" element={<CheckupPage />} />
          <Route path="/candidates/:wid/*" element={<CandidatesPage />} />
          <Route path="/wizard/:wid/*" element={<CommitWizard />} />
          <Route path="/audit" element={<AuditPage />} />
          <Route path="/attention" element={<AttentionPage />} />
          <Route path="/release" element={<ReleaseGatePage />} />
          <Route path="/release/:wid" element={<ReleaseGatePage />} />
          <Route path="/release/:wid/*" element={<ReleaseGatePage />} />
        </Routes>
      </main>
    </div>
  );
}
