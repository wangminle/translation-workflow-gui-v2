import { useQuery } from "@tanstack/react-query";
import { BookOpenCheck, ClipboardList, Languages, ScrollText } from "lucide-react";
import { NavLink, Route, Routes } from "react-router-dom";
import { api } from "./api/client";
import { Badge, Tip } from "./components/ui";
import { useT } from "./i18n";
import { useUi } from "./store/ui";
import { AuditPage } from "./features/audit/AuditPage";
import { CandidatesPage } from "./features/candidates/CandidatesPage";
import { CheckupPage } from "./features/checkup/CheckupPage";
import { CommitWizard } from "./features/commit-wizard/CommitWizard";
import { HomePage } from "./features/home-plan/HomePage";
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
        </nav>
        <div className="ml-auto flex items-center gap-2">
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
        </Routes>
      </main>
    </div>
  );
}
