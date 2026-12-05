import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { StepKey } from "../../api/types";
import { TooltipProvider } from "../../components/ui";
import { StepHeaderBar, stepHintKey } from "./StepHeaderBar";

function renderBar(props: Partial<Parameters<typeof StepHeaderBar>[0]> = {}) {
  const onSelectStep = vi.fn(), onSwitchMode = vi.fn();
  const utils = render(
    <TooltipProvider>
      <StepHeaderBar step="final" mode="clean" writable={false}
        onSelectStep={onSelectStep} onSwitchMode={onSwitchMode} {...props} />
    </TooltipProvider>,
  );
  return { ...utils, onSelectStep, onSwitchMode };
}

const FULL = { blocks: [], available_steps: ["step1", "step2", "step3", "step4"] as StepKey[] };
const LEGACY = { blocks: [], available_steps: ["step3", "step4"] as StepKey[] };
const TAB_IDS = ["step-tab-step1", "step-tab-step2", "step-tab-step3", "step-tab-step4", "step-tab-final"];

describe("StepHeaderBar", () => {
  it("shows five step tabs with 审阅成品 selected and 无审阅 pressed by default", () => {
    renderBar({ unit: FULL });
    const tabs = screen.getAllByRole("tab");
    expect(tabs.map((tab) => tab.id || tab.getAttribute("data-testid"))).toEqual(TAB_IDS);
    // 对齐确认版原型：标签只写序号，步骤全名放在无障碍名称与悬停提示里。
    expect(tabs.map((tab) => tab.textContent)).toEqual(["Step 1", "Step 2", "Step 3", "Step 4", "审阅成品"]);
    expect(screen.getByTestId("step-tab-step3").getAttribute("aria-label")).toBe("Step 3 易读性");
    expect(screen.getByTestId("step-tab-step3").getAttribute("title")).toBe("Step 3 易读性");
    expect(screen.getByTestId("step-tab-final").getAttribute("aria-selected")).toBe("true");
    expect(screen.getByTestId("step-tab-final").className).toContain("step-tab-final");
    for (const id of TAB_IDS.slice(0, 4)) expect(screen.getByTestId(id).getAttribute("aria-selected")).toBe("false");
    expect(screen.getByTestId("step-mode-clean").getAttribute("aria-pressed")).toBe("true");
    expect(screen.getByTestId("step-mode-review").getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByTestId("step-mode-clean").textContent).toBe("无审阅");
    expect(screen.getByTestId("step-mode-review").textContent).toBe("审阅修订");
    expect(screen.getByText("中文源文")).toBeTruthy();
    // 竖线把历史步骤与审阅成品隔开。
    expect(document.querySelector(".step-tab-divider")).toBeTruthy();
  });

  it("greys out steps the batch never produced and explains why on focus", async () => {
    renderBar({ step: "step3", unit: LEGACY });
    const step1 = screen.getByTestId("step-tab-step1"), step2 = screen.getByTestId("step-tab-step2");
    expect((step1 as HTMLButtonElement).disabled).toBe(true);
    expect((step2 as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId("step-tab-step3") as HTMLButtonElement).disabled).toBe(false);
    // 禁用的按钮收不到悬停，外面包的那一层承接提示。
    fireEvent.focus(step1.parentElement as HTMLElement);
    expect(await screen.findByText("本批次未包含该步骤产物")).toBeTruthy();
  });

  it("reports the picked step and the requested view mode, and ignores disabled steps", () => {
    const { onSelectStep, onSwitchMode } = renderBar({ unit: LEGACY });
    fireEvent.click(screen.getByTestId("step-tab-step2"));
    expect(onSelectStep).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId("step-tab-step3"));
    expect(onSelectStep).toHaveBeenCalledWith("step3");
    fireEvent.click(screen.getByTestId("step-tab-final"));
    expect(onSelectStep).toHaveBeenCalledWith("final");
    fireEvent.click(screen.getByTestId("step-mode-review"));
    expect(onSwitchMode).toHaveBeenCalledWith("review");
    fireEvent.click(screen.getByTestId("step-mode-clean"));
    expect(onSwitchMode).toHaveBeenCalledWith("clean");
  });

  it("moves through the enabled steps with arrow keys and wraps around", () => {
    const { onSelectStep } = renderBar({ step: "step3", unit: LEGACY });
    fireEvent.keyDown(screen.getByTestId("step-tab-step3"), { key: "ArrowLeft" });
    expect(onSelectStep).toHaveBeenLastCalledWith("final");
    fireEvent.keyDown(screen.getByTestId("step-tab-step3"), { key: "ArrowRight" });
    expect(onSelectStep).toHaveBeenLastCalledWith("step4");
    fireEvent.keyDown(screen.getByTestId("step-tab-step3"), { key: "Home" });
    expect(onSelectStep).toHaveBeenLastCalledWith("step3");
    fireEvent.keyDown(screen.getByTestId("step-tab-step3"), { key: "End" });
    expect(onSelectStep).toHaveBeenLastCalledWith("final");
    // 不是方向键的按键不交给步骤切换。
    expect(onSelectStep).toHaveBeenCalledTimes(4);
    fireEvent.keyDown(screen.getByTestId("step-tab-step3"), { key: "j" });
    expect(onSelectStep).toHaveBeenCalledTimes(4);
  });

  it("names the comparison context in the hint bar, matching the spec's three examples", () => {
    const { rerender } = renderBar({ step: "step3", mode: "clean", unit: FULL, writable: false });
    expect(screen.getByTestId("step-hint").textContent).toContain(
      "当前视图：Step 3 易读性（历史快照只读） · 对比上一步 Step 2 · 仅以下划线标注改动");
    rerender(
      <TooltipProvider>
        <StepHeaderBar step="step3" mode="review" unit={FULL} writable={false}
          onSelectStep={vi.fn()} onSwitchMode={vi.fn()} />
      </TooltipProvider>,
    );
    expect(screen.getByTestId("step-hint").textContent).toContain(
      "修订比对：Step 2（复核） → Step 3（易读性） · 删除线为上一步旧文，绿底为本步新文");
    rerender(
      <TooltipProvider>
        <StepHeaderBar step="final" mode="clean" unit={FULL} writable
          onSelectStep={vi.fn()} onSwitchMode={vi.fn()} />
      </TooltipProvider>,
    );
    expect(screen.getByTestId("step-hint").textContent).toContain("当前视图：审阅成品（可编辑草稿） · 对比基准：Step 4");
    // 快捷键只画键帽，免得把左边的对比关系挤成省略号；完整说明放在悬停提示里。
    const keys = document.querySelector<HTMLElement>(".step-hint-keys");
    expect(keys?.textContent).toBe("Alt+1–5Alt+V");
    expect(keys?.getAttribute("title")).toBe("Alt+1–5 切换步骤 · Alt+V 切换呈现");
    expect(screen.getByTestId("step-hint").textContent).toContain("对比基准：Step 4Alt+1–5");
  });

  it("says when the previous step is missing, or the final text is read-only", () => {
    renderBar({ step: "step3", unit: LEGACY });
    expect(screen.getByTestId("step-hint").textContent).toContain("缺少上一步基准，仅显示本步原文");
    cleanupAndRender({ step: "final", mode: "review", unit: FULL, writable: true });
    expect(screen.getByTestId("step-hint").textContent).toContain("修订比对：Step 4（AI 初审） → 审阅成品（人工改稿）");
    cleanupAndRender({ step: "final", mode: "clean", unit: FULL, writable: false });
    expect(screen.getByTestId("step-hint").textContent).toContain("审阅成品（只读）");
    cleanupAndRender({ step: "step1", unit: FULL });
    expect(screen.getByTestId("step-hint").textContent).toContain("缺少上一步基准");
  });

  it("stepHintKey covers every combination", () => {
    expect(stepHintKey("step2", "clean", true, true)).toBe("step.hint.clean");
    expect(stepHintKey("step2", "clean", false, true)).toBe("step.hint.cleanNoBase");
    expect(stepHintKey("step2", "review", true, false)).toBe("step.hint.review");
    expect(stepHintKey("step2", "review", false, false)).toBe("step.hint.reviewNoBase");
    expect(stepHintKey("final", "clean", true, true)).toBe("step.hint.finalWritable");
    expect(stepHintKey("final", "clean", true, false)).toBe("step.hint.finalReadonly");
    expect(stepHintKey("final", "review", true, true)).toBe("step.hint.finalReview");
  });
});

function cleanupAndRender(props: Partial<Parameters<typeof StepHeaderBar>[0]>) {
  document.body.innerHTML = "";
  renderBar(props);
}
