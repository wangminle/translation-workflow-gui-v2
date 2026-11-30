import { create } from "zustand";
import { persist } from "zustand/middleware";

export type Mode = "compare" | "reading";
export type Filter = "all" | "blocked" | "redline" | "guard" | "stale" | "unconfirmed";
export type InspectorTab = "opinions" | "comments" | "glossary" | "version" | "candidates" | "pdf" | "ai";

interface UiState {
  lang: "zh" | "en";
  mode: Mode;
  filter: Filter;
  focus: boolean;
  drawerOpen: boolean;
  inspectorTab: InspectorTab;
  dailyTarget: number;
  positions: Record<string, string>;
  lastUnits: Record<string, string>;
  lastWorkspace: string | null;
  setLang: (lang: "zh" | "en") => void;
  setMode: (mode: Mode) => void;
  setFilter: (filter: Filter) => void;
  toggleFocus: () => void;
  setDrawer: (open: boolean) => void;
  setInspectorTab: (tab: InspectorTab) => void;
  setDailyTarget: (n: number) => void;
  setPosition: (key: string, blockId: string) => void;
  setLastUnit: (wid: string, unitId: string) => void;
  setLastWorkspace: (wid: string) => void;
}

export const useUi = create<UiState>()(
  persist(
    (set) => ({
      lang: "zh",
      mode: "compare",
      filter: "all",
      focus: false,
      drawerOpen: false,
      inspectorTab: "opinions",
      dailyTarget: 12,
      positions: {},
      lastUnits: {},
      lastWorkspace: null,
      setLang: (lang) => set({ lang }),
      setMode: (mode) => set({ mode }),
      setFilter: (filter) => set({ filter }),
      toggleFocus: () => set((s) => ({ focus: !s.focus })),
      setDrawer: (drawerOpen) => set({ drawerOpen }),
      setInspectorTab: (inspectorTab) => set({ inspectorTab, drawerOpen: true }),
      setDailyTarget: (dailyTarget) => set({ dailyTarget }),
      setPosition: (key, blockId) =>
        set((s) => ({ positions: { ...s.positions, [key]: blockId } })),
      setLastUnit: (wid, unitId) =>
        set((s) => ({ lastUnits: { ...s.lastUnits, [wid]: unitId } })),
      setLastWorkspace: (wid) => set({ lastWorkspace: wid }),
    }),
    { name: "workbench-ui" },
  ),
);

export function positionKey(wid: string, unitId: string): string {
  return wid + "|" + unitId;
}
