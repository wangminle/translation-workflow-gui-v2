import { beforeEach, describe, expect, it } from "vitest";
import { useUi } from "./ui";

const saved = () => JSON.parse(window.localStorage.getItem("workbench-ui") ?? "{}").state as Record<string, unknown>;

describe("ui store", () => {
  beforeEach(() => {
    window.localStorage.clear();
    useUi.setState({ previewStep: "final", reviewViewMode: "clean" });
  });

  it("opens on 审阅成品 in 无审阅", () => {
    expect(useUi.getState().previewStep).toBe("final");
    expect(useUi.getState().reviewViewMode).toBe("clean");
  });

  it("remembers the view mode across sessions but always reopens on 审阅成品", () => {
    useUi.getState().setPreviewStep("step3");
    useUi.getState().setReviewViewMode("review");
    expect(useUi.getState().previewStep).toBe("step3");
    expect(saved().reviewViewMode).toBe("review");
    // 停在历史只读态会让下次打开时误以为正文不可编辑：这个字段不进持久化。
    expect("previewStep" in saved()).toBe(false);
  });

  it("keeps the other persisted settings intact", () => {
    useUi.getState().setMode("reading");
    useUi.getState().setFilter("redline");
    expect(saved().mode).toBe("reading");
    expect(saved().filter).toBe("redline");
    expect(Object.keys(saved()).sort()).toEqual(
      ["dailyTarget", "drawerOpen", "filter", "focus", "inspectorTab", "lang", "lastUnits",
        "lastWorkspace", "mode", "positions", "reviewViewMode"]);
  });
});
