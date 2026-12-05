import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { PreviewStep, ReviewViewMode } from "../lib/stepDiff";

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
  /** 右侧英文栏正在看的步骤。每次打开工作区都回到「审阅成品」，不持久化。 */
  previewStep: PreviewStep;
  /** 无审阅 / 审阅修订：阅读偏好，持久化。 */
  reviewViewMode: ReviewViewMode;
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
  setPreviewStep: (step: PreviewStep) => void;
  setReviewViewMode: (mode: ReviewViewMode) => void;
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
      previewStep: "final",
      reviewViewMode: "clean",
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
      setPreviewStep: (previewStep) => set({ previewStep }),
      setReviewViewMode: (reviewViewMode) => set({ reviewViewMode }),
    }),
    {
      name: "workbench-ui",
      // 停在历史只读态会让下次打开工作区时误以为正文不可编辑，所以只持久化其余字段。
      partialize: ({ previewStep: _previewStep, ...rest }) => rest,
    },
  ),
);

export function positionKey(wid: string, unitId: string): string {
  return wid + "|" + unitId;
}
