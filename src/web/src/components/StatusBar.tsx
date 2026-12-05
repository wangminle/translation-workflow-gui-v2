import { useQuery } from "@tanstack/react-query";
import {
  createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { api } from "../api/client";
import { useT } from "../i18n";
import { Tip } from "./ui";
import { formatVersion } from "./VersionPlate";

type StatusBarContextValue = {
  slotEl: HTMLDivElement | null;
  setSlotEl: (el: HTMLDivElement | null) => void;
  hasSlotContent: boolean;
  registerSlot: () => () => void;
};

const StatusBarContext = createContext<StatusBarContextValue>({
  slotEl: null,
  setSlotEl: () => undefined,
  hasSlotContent: false,
  registerSlot: () => () => undefined,
});

export function StatusBarProvider({ children }: { children: ReactNode }) {
  const [slotEl, setSlotEl] = useState<HTMLDivElement | null>(null);
  const [slotCount, setSlotCount] = useState(0);

  const registerSlot = useCallback(() => {
    setSlotCount((count) => count + 1);
    return () => setSlotCount((count) => Math.max(0, count - 1));
  }, []);

  const value = useMemo(
    () => ({ slotEl, setSlotEl, hasSlotContent: slotCount > 0, registerSlot }),
    [slotEl, slotCount, registerSlot],
  );

  return (
    <StatusBarContext.Provider value={value}>
      {children}
    </StatusBarContext.Provider>
  );
}

export function StatusBarSlot({ children }: { children: ReactNode }) {
  const { slotEl, registerSlot } = useContext(StatusBarContext);

  useEffect(() => registerSlot(), [registerSlot]);

  if (!slotEl) return null;
  return createPortal(children, slotEl);
}

export function EngineStatusBadge() {
  const t = useT();
  const { data, isError } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 30000,
  });
  const engine = ((data as Record<string, unknown> | undefined)?.engine ?? {}) as Record<string, unknown>;
  const available = !isError && Boolean(data) && engine.available !== false;
  const readonly = !available || Boolean(engine.readonly);
  const state: "active" | "readonly" | "offline" = !available
    ? "offline"
    : readonly
      ? "readonly"
      : "active";

  const colon = t("nav.versionColon");
  const fullStatus = state === "active"
    ? t("nav.engineActive")
    : state === "readonly"
      ? t("nav.engineInactiveReadonly")
      : t("nav.engineInactiveOffline");
  const compactStatus = state === "active"
    ? t("nav.engineActive")
    : state === "readonly"
      ? t("nav.readonly")
      : t("nav.engineInactive");

  const version = formatVersion(engine.version);
  const reason = String(engine.reason || "").trim();
  const tip = reason || (
    state === "active"
      ? `${t("nav.engineActiveHint")} (${version})`
      : t("nav.engineOfflineHint")
  );

  return (
    <Tip label={tip}>
      <span
        className={`engine-status engine-status-${state}`}
        data-testid="engine-status"
        data-engine-state={state}
      >
        <span className="engine-status-dot" aria-hidden="true" />
        <span className="engine-status-full">
          {t("nav.engine")}{colon}{fullStatus}
        </span>
        <span className="engine-status-compact">{compactStatus}</span>
      </span>
    </Tip>
  );
}

export function AppStatusBar() {
  const { setSlotEl, hasSlotContent } = useContext(StatusBarContext);
  const { data, isError } = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 30000,
  });
  const engine = ((data as Record<string, unknown> | undefined)?.engine ?? {}) as Record<string, unknown>;
  const reason = !isError ? String(engine.reason || "").trim() : "";

  return (
    <footer className="truthbar" data-testid="status-bar">
      <EngineStatusBadge />
      {!hasSlotContent && reason ? (
        <>
          <span className="truth-sep">|</span>
          <span className="truthbar-reason truncate" title={reason}>{reason}</span>
        </>
      ) : null}
      <div className="truthbar-slot" ref={setSlotEl} />
    </footer>
  );
}
