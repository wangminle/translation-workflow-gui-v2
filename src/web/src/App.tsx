import { useQuery } from "@tanstack/react-query";
import { Activity, BookOpenCheck, ClipboardList, Gavel, Languages, ScrollText } from "lucide-react";
import { NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api/client";
import { Badge, Tip } from "./components/ui";
import { useT } from "./i18n";
import { useT4 } from "./i18n_m4";
import { useUi } from "./store/ui";
import { AttentionPage } from "./features/attention/AttentionPage";
import { AuditPage } from "./features/audit/AuditPage";
import { CandidatesPage } from "./features/candidates/CandidatesPage";
import { CheckupPage } from "./features/checkup/CheckupPage";
import { CommitWizard } from "./features/commit-wizard/CommitWizard";
import { HomePage } from "./features/home-plan/HomePage";
import { ReleaseGatePage } from "./features/release-gate/ReleaseGatePage";
import { StaleApprovalBadge } from "./features/release-gate/StaleApprovalBadge";
import { WorkspacePage } from "./features/workspace/WorkspacePage";

function EngineBadge() {
  const t = useT();
  const { data, isError } = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30000 });
  const engine = (data?.engine ?? {}) as Record<string, unknown>;
  const readonly = isError || !data || Boolean(engine.readonly);
  const label = readonly ? t("nav.readonly") : t("nav.ready");
  return (
    <Tip label={String(engine.reason || engine.version || "")}>
      <span>
        <Badge tone={readonly ? "amber" : "green"}>
          {t("nav.engine")} · {label} · {String(engine.version || "—")}
        </Badge>
      </span>
    </Tip>
  );
}

export function App() {
  const t = useT();
  const t4 = useT4();
  const { lang, setLang } = useUi();

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="flex items-center gap-2 text-[13px] font-semibold">
          <BookOpenCheck size={16} className="text-[#8a6a35]" />
          <span className="serif">{t("app.title")}</span>
        </div>
        <nav className="ml-4 flex items-center gap-1 text-[12px]">
          <NavLink to="/" end className={({ isActive }) => "btn btn-ghost btn-sm" + (isActive ? " bg-[#efe2c2]" : "")}>
            <ClipboardList size={13} /> {t("nav.home")}
          </NavLink>
          <NavLink to="/audit" className={({ isActive }) => "btn btn-ghost btn-sm" + (isActive ? " bg-[#efe2c2]" : "")}>
            <ScrollText size={13} /> {t("nav.audit")}
          </NavLink>
          <NavLink to="/release" className={({ isActive }) => "btn btn-ghost btn-sm" + (isActive ? " bg-[#efe2c2]" : "")}>
            <Gavel size={13} /> {t4("release.title")}
          </NavLink>
          <NavLink to="/attention" className={({ isActive }) => "btn btn-ghost btn-sm" + (isActive ? " bg-[#efe2c2]" : "")}>
            <Activity size={13} /> {t4("attention.title")}
          </NavLink>
        </nav>
        <div className="ml-auto flex items-center gap-2">
          <StaleApprovalBadge />
          <EngineBadge />
          <button className="btn btn-ghost btn-sm" onClick={() => setLang(lang === "zh" ? "en" : "zh")}>
            <Languages size={13} /> {t("nav.lang")}
          </button>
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
