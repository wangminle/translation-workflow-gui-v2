import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Block, StepKey } from "../../api/types";
import { logMetric } from "../../lib/metrics";
import { BlockRow } from "./BlockRow";

vi.mock("../../lib/metrics", () => ({ logMetric: vi.fn() }));

const block: Block = {
  id: "U01-P0002", seq: 1, kind: "body", cn: "第一段中文。",
  en: "The quick brown fox jumps.", en_step3: "A quick brown fox jumps.",
  en_spans: [], cn_sentences: ["第一段中文。"], en_sentences: ["The quick brown fox jumps."],
  groups: [{ cn_ids: [1], en_ids: [1], cn_text: "第一段中文。",
             en_text: "The quick brown fox jumps.", status: "exact", ratio: "1:1" }],
  align_status: "ok", origin_page: 2, fingerprint: "fp", output_version: "ov",
  opinions: [
    { id: "o1", block_id: "U01-P0002", e_id: "E1", code: "1.1.1", layer: 1, severity: "redline",
      reason: "1.1.1 原意完整性", note: "note", problem_span: "quick", before: "", after: "",
      apply_result: "applied", requires_explicit: true, patch_rejected: false },
  ],
  confirmed: false, parked: false, has_draft: false, draft_rev: 0, state: "blocked", stale_reasons: ["锁住：1 条红线意见未决定"],
  // Step 3 → Step 4 只把 A 改成 The：正好是一处替换、一处下划线。
  steps: {
    step1: snapshot("step1", "A quick brown fox jumped."),
    step2: snapshot("step2", "A quick brown fox jumps."),
    step3: snapshot("step3", "A quick brown fox jumps."),
    step4: snapshot("step4", "The quick brown fox jumps."),
  },
};

function snapshot(step: StepKey, en: string) {
  return {
    step, en, available: true, source: "jsonl" as const, output_version: "v1", model: "m", ts: "",
    notes: [], issues: [], related: [],
  };
}

function renderRow(overrides: Partial<Block> = {}, props: Partial<Parameters<typeof BlockRow>[0]> = {}) {
  return render(
    <BlockRow
      block={{ ...block, ...overrides }}
      active={false}
      readonly={false}
      reading={false}
      expanded={false}
      sentenceOpen={false}
      text={block.en}
      dirty={false}
      saveState="idle"
      glossary={[]}
      previewStep="final"
      reviewViewMode="clean"
      cardOpen={false}
      onToggleCard={vi.fn()}
      onSwitchReview={vi.fn()}
      onSwitchClean={vi.fn()}
      onActivate={vi.fn()}
      onToggleExpand={vi.fn()}
      onToggleSentence={vi.fn()}
      onChange={vi.fn()}
      onBlur={vi.fn()}
      onOpenGuard={vi.fn()}
      onOpenOpinions={vi.fn()}
      onOpenPdf={vi.fn()}
      {...props}
    />,
  );
}

describe("BlockRow", () => {
  it("test_i13_exposes_status_as_text_not_colour_only", () => {
    renderRow({ confirmed: true, state: "confirmed" });
    expect(screen.getByText("已确认")).toBeTruthy();
    const status = screen.getByText("✓");
    expect(status).toBeTruthy();
  });

  it("collapses confirmed blocks into a single summary line", () => {
    const { container } = renderRow({ confirmed: true, state: "confirmed" });
    expect(container.querySelector(".block-row")).toBeNull();
    expect(container.textContent).toContain("U01-P0002");
  });

  it("shows alignment pending and guard badges with text", () => {
    renderRow({ align_status: "pending", align_reason: "无句组证据" });
    expect(screen.getByText("句级对齐待核验")).toBeTruthy();
  });

  it("renders sentence group badges and five-column table when opened", () => {
    renderRow({}, { sentenceOpen: true });
    expect(screen.getByText(/S1 ↔ E1/)).toBeTruthy();
    expect(screen.getByText("中文句")).toBeTruthy();
  });

  it("shows current text in the Step4 column, not Step3 again", () => {
    renderRow({
      en_sentences: ["The current edited sentence."],
      groups: [{ cn_ids: [1], en_ids: [1], cn_text: "第一段中文。",
                 en_text: "The step three sentence.", status: "exact", ratio: "1:1" }],
    }, { sentenceOpen: true });
    const table = document.querySelector(".sentence-table") as HTMLTableElement;
    const row = table.querySelectorAll("tbody tr")[0];
    const cells = row.querySelectorAll("td");
    expect(cells[1].textContent).toContain("The step three sentence.");
    expect(cells[2].textContent).toContain("The current edited sentence.");
  });

  it("test_i13_every_coloured_indicator_has_text_or_accessible_label", () => {
    const { container } = renderRow({
      has_draft: true, parked: true, align_status: "pending", align_reason: "句级对齐待核验",
      stale_reasons: ["因草稿修改导致原确认失效"],
    }, {
      active: true, readonly: true, dirty: true,
      qc: { findings: [{ code: "QC-1", message: "术语不一致", severity: "error", suggestion: "改用术语表译名" }],
            error_count: 1, warn_count: 0, blocked: false, elapsed_ms: 1 } as never,
    });
    // 状态文字都必须直接可见。
    for (const label of ["草稿", "等待答复", "有未同步修改", "句级对齐待核验", "因草稿修改导致原确认失效", "错误 1", "QC-1"]) {
      expect(container.textContent).toContain(label);
    }
    // 通用规则：所有带颜色的指示元素都必须有可见文字或 title / aria-label。
    const indicators = container.querySelectorAll(
      ".badge, .sentence-badge, .term-applied, .term-missing, [data-confirmed]");
    expect(indicators.length).toBeGreaterThan(3);
    indicators.forEach((el) => {
      const accessible = el.textContent?.trim() || el.getAttribute("title") || el.getAttribute("aria-label");
      expect(accessible).toBeTruthy();
    });
  });

  it("does not mount an editor while inactive", () => {
    const { container } = renderRow();
    expect(container.querySelector(".cm-editor")).toBeNull();
  });

  it("mounts the editor only for 审阅成品 + 无审阅 + 激活段 + 可写 + 对照模式", () => {
    const cases: [Partial<Parameters<typeof BlockRow>[0]>, boolean][] = [
      [{ active: true }, true],
      [{ active: true, previewStep: "step3" }, false],
      [{ active: true, previewStep: "step4" }, false],
      [{ active: true, reviewViewMode: "review" }, false],
      [{ active: true, reading: true }, false],
      [{ active: true, readonly: true }, false],
      [{}, false],
    ];
    for (const [props, editable] of cases) {
      const { container, unmount } = renderRow({}, props);
      expect(Boolean(container.querySelector(".cm-editor")), JSON.stringify(props)).toBe(editable);
      unmount();
    }
  });

  it("never mounts an editor on Step 1–4, whatever the mode", () => {
    for (const previewStep of ["step1", "step2", "step3", "step4"] as const) {
      for (const reviewViewMode of ["clean", "review"] as const) {
        const onChange = vi.fn();
        const { container, unmount } = renderRow({}, { active: true, previewStep, reviewViewMode, onChange });
        expect(container.querySelector(".cm-editor")).toBeNull();
        expect(container.querySelector("[contenteditable='true']")).toBeNull();
        unmount();
      }
    }
  });

  it("offers 查看差异 only while editing and switches to 审阅修订", () => {
    const onSwitchReview = vi.fn();
    const editing = renderRow({}, { active: true, onSwitchReview });
    fireEvent.click(screen.getByTestId("step-view-diff"));
    expect(onSwitchReview).toHaveBeenCalledTimes(1);
    editing.unmount();
    // 编辑态不拦截双击：正文里没有任何标记片段，双击只会选词。
    expect(editing.container.querySelector(".step-mark")).toBeNull();

    const readonlyView = renderRow({}, { active: true, previewStep: "step4" });
    expect(readonlyView.queryByTestId("step-view-diff")).toBeNull();
  });

  it("underlines a change against the previous step and opens the popover on double-click", () => {
    const { container } = renderRow({}, { active: true, previewStep: "step4" });
    const mark = container.querySelector(".step-mark") as HTMLElement;
    expect(mark.textContent).toBe("The");
    expect(mark.dataset.mark).toBe("polish");
    // 无审阅：没有底色块、没有删除线，正文一字不差。
    expect(container.querySelector(".step-del")).toBeNull();
    expect(container.querySelector(".step-preview")?.textContent).toBe("The quick brown fox jumps.");

    fireEvent.doubleClick(mark);
    const popover = screen.getByTestId("step-popover");
    expect(popover.textContent).toContain("U01-P0002");
    expect(popover.querySelector(".step-del")?.textContent).toBe("A");
    expect(popover.querySelector(".step-ins")?.textContent).toBe("The");
    expect(mark.dataset.selected).toBe("true");

    fireEvent.keyDown(popover, { key: "Escape" });
    expect(screen.queryByTestId("step-popover")).toBeNull();
  });

  it("closes the popover on outside click and offers the way into 审阅修订", async () => {
    const onSwitchReview = vi.fn();
    const { container } = renderRow({}, { active: true, previewStep: "step4", onSwitchReview });
    const mark = container.querySelector(".step-mark") as HTMLElement;
    fireEvent.doubleClick(mark);
    fireEvent.click(screen.getByTestId("step-popover-review"));
    expect(onSwitchReview).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("step-popover")).toBeNull();

    fireEvent.doubleClick(mark);
    // 浮层的外点监听在下一拍才挂上（Radix 的防误关设计），这里也等一拍再点外面。
    await new Promise((resolve) => setTimeout(resolve, 1));
    fireEvent.pointerDown(document.body);
    fireEvent.click(document.body);
    expect(screen.queryByTestId("step-popover")).toBeNull();
  });

  it("does not activate the block when clicking inside the popover", () => {
    const onActivate = vi.fn();
    const { container } = renderRow({}, { active: false, onActivate });
    // 审阅成品里正文没动、但有一条未决红线指着 quick：点一下这行本该激活它，浮层里的点击不算。
    const mark = container.querySelector<HTMLElement>('.step-mark[data-mark="redline"]');
    if (!mark) throw new Error("没有渲染出红线标记");
    fireEvent.doubleClick(mark);
    const popover = screen.getByTestId("step-popover");
    fireEvent.click(popover);
    fireEvent.click(screen.getByTestId("step-popover-close"));
    expect(onActivate).not.toHaveBeenCalled();
  });

  it("shows a pure deletion as a labelled bottom-edge anchor", () => {
    const { container } = renderRow({
      steps: {
        step3: snapshot("step3", "far surpassing everything else in the world."),
        step4: snapshot("step4", "far surpassing everything else."),
      },
    }, { active: true, previewStep: "step4" });
    const anchor = container.querySelector(".step-anchor") as HTMLElement;
    expect(anchor).toBeTruthy();
    // 零正文占位：锚点自己不含文字，删掉的内容放进无障碍名称里。
    expect(anchor.textContent).toBe("");
    expect(anchor.getAttribute("aria-label")).toContain("in the world");
    expect(container.querySelector(".step-preview")?.textContent).toBe("far surpassing everything else.");
    expect(container.querySelector(".step-del")).toBeNull();

    fireEvent.doubleClick(anchor);
    expect(screen.getByTestId("step-popover").textContent).toContain("此处删去");
  });

  it("renders 审阅修订 as inline strikethrough diff with a collapsible summary card", () => {
    const onToggleCard = vi.fn();
    const { container, rerender } = renderRow({}, {
      active: false, previewStep: "step4", reviewViewMode: "review", cardOpen: false, onToggleCard,
    });
    expect(container.querySelector(".step-del")?.textContent).toBe("A");
    expect(container.querySelector(".step-ins")?.textContent).toBe("The");
    // 正文没动的未决红线在行内 Diff 里照样看得见；其余文字没有下划线片段。
    expect(container.querySelector(".step-mark")?.textContent).toBe("quick");
    expect(container.querySelector(".step-mark")?.getAttribute("data-mark")).toBe("redline");
    expect(container.querySelectorAll(".step-mark")).toHaveLength(1);
    const card = screen.getByTestId("step-card");
    expect(card.getAttribute("data-open")).toBe("false");
    expect(screen.queryByTestId("step-card-body")).toBeNull();
    fireEvent.click(card.querySelector(".step-card-head") as HTMLElement);
    expect(onToggleCard).toHaveBeenCalledTimes(1);

    rerender(
      <BlockRow
        block={block} active readonly={false} reading={false} expanded={false} sentenceOpen={false}
        text={block.en} dirty={false} saveState="idle" glossary={[]}
        previewStep="step4" reviewViewMode="review" cardOpen
        onToggleCard={vi.fn()} onSwitchReview={vi.fn()} onSwitchClean={vi.fn()}
        onActivate={vi.fn()} onToggleExpand={vi.fn()} onToggleSentence={vi.fn()} onChange={vi.fn()}
        onBlur={vi.fn()} onOpenGuard={vi.fn()} onOpenOpinions={vi.fn()} onOpenPdf={vi.fn()} />,
    );
    expect(screen.getByTestId("step-card").getAttribute("data-open")).toBe("true");
    expect(screen.getByTestId("step-card").textContent).toContain("AI 初审意见");
  });

  it("keeps marks on non-active 审阅成品 rows for double-click instead of activating on click", () => {
    const onActivate = vi.fn();
    // 磁盘稿与 Step 4 相同：唯一的标记是正文没动的未决红线。
    const { container } = renderRow({}, { active: false, previewStep: "final", onActivate });
    const mark = container.querySelector(".step-mark") as HTMLElement;
    expect(mark.dataset.mark).toBe("redline");
    // 点标记不激活段落，否则第一下就把这一段换成编辑器，双击永远到不了标记上。
    fireEvent.click(mark);
    expect(onActivate).not.toHaveBeenCalled();
    // 点其余文字照常激活。
    fireEvent.click(container.querySelector(".cn-col") as HTMLElement);
    expect(onActivate).toHaveBeenCalledTimes(1);
    fireEvent.doubleClick(mark);
    expect(screen.getByTestId("step-popover").textContent).toContain("1.1.1 原意完整性");
  });

  it("shows a notice when the step has no previous step to compare with", () => {
    const { container } = renderRow({}, { active: true, previewStep: "step1" });
    expect(screen.getByTestId("step-no-base").textContent).toBe("缺少上一步基准，仅显示本步原文");
    expect(container.querySelector(".step-mark")).toBeNull();
    expect(container.querySelector(".step-preview")?.textContent).toBe("A quick brown fox jumped.");
  });

  it("says so when the batch has no output for the selected step", () => {
    const { container } = renderRow({ steps: undefined }, { active: true, previewStep: "step2" });
    expect(container.textContent).toContain("本批次未包含该步骤产物");
    expect(container.querySelector(".cm-editor")).toBeNull();
  });

  it("logs qc.dismiss_rate when the reviewer ignores or keeps a finding", () => {
    vi.mocked(logMetric).mockClear();
    const qc = {
      findings: [
        { code: "Q010", level: "warn" as const, message: "术语未落实",
          span: [0, 4] as [number, number], before: "", suggestion: "改用术语", rule: "Q010" },
        { code: "Q014", level: "warn" as const, message: "段末缺少句末标点",
          span: [10, 12] as [number, number], before: "", suggestion: "补标点", rule: "Q014" },
      ],
      error_count: 0, warn_count: 2, blocked: false, elapsed_ms: 1,
    };
    renderRow({}, { active: true, qc });
    fireEvent.click(screen.getAllByText("忽略")[0]);
    expect(logMetric).toHaveBeenCalledWith("qc.dismiss_rate", 100,
      expect.objectContaining({ code: "Q010", decision: "dismiss" }));
    expect(screen.getByText("已忽略")).toBeTruthy();
    fireEvent.click(screen.getByText("保留"));
    expect(logMetric).toHaveBeenCalledWith("qc.dismiss_rate", 0,
      expect.objectContaining({ code: "Q014", decision: "keep" }));
    expect(screen.getByText("已保留")).toBeTruthy();
  });
});
