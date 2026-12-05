import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Tip } from "./ui";

export function formatVersion(raw: unknown): string {
  const cleaned = String(raw ?? "").trim().replace(/^[vV]/, "");
  return cleaned || "—";
}

export function VersionPlate() {
  const t = useT();
  const { data } = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 30000 });
  const engine = ((data as Record<string, unknown> | undefined)?.engine ?? {}) as Record<string, unknown>;
  const engineVersion = formatVersion(engine.version);
  const guiVersion = formatVersion((data as Record<string, unknown> | undefined)?.version);
  const colon = t("nav.versionColon");

  const expected = formatVersion(engine.expected);
  const engineTip = engine.expected && expected !== "—" && expected !== engineVersion
    ? `${t("nav.engineVersionHint")}${colon}${engineVersion}（${expected}）`
    : `${t("nav.engineVersionHint")}${colon}${engineVersion}`;
  const guiTip = `${t("nav.appVersion")}${colon}${guiVersion}`;

  return (
    <div
      className="version-plate"
      data-testid="version-plate"
      aria-label={`${t("nav.version")}（${t("nav.engine")}${colon}${engineVersion}；${t("nav.gui")}${colon}${guiVersion}）`}
    >
      <span className="version-plate-title" data-testid="version-plate-title">
        <span className="version-plate-mark" aria-hidden="true" />
        <span>{t("nav.version")}</span>
      </span>
      <div className="version-plate-slots">
        <Tip label={engineTip}>
          <span className="version-slot version-slot-engine" data-testid="engine-version">
            <span className="version-slot-accent" aria-hidden="true" />
            <span className="version-slot-label">{t("nav.engine")}{colon}</span>
            <span className="version-slot-value">{engineVersion}</span>
          </span>
        </Tip>
        <Tip label={guiTip}>
          <span className="version-slot version-slot-gui" data-testid="app-version">
            <span className="version-slot-accent" aria-hidden="true" />
            <span className="version-slot-label">{t("nav.gui")}{colon}</span>
            <span className="version-slot-value">{guiVersion}</span>
          </span>
        </Tip>
      </div>
    </div>
  );
}
