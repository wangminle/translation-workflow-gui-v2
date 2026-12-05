import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Block, StepKey } from "../../api/types";
import { stepView, type StepView } from "../../lib/stepDiff";
import { StepRichPreview } from "./StepRichPreview";

const STEP1 = "He went to the far market today.";
const STEP2 = "He went to the market today.";
const STEP3 = "He went to the bazaar today.";
const STEP4 = "He went to the bazaar.";

function snapshot(step: StepKey, en: string, extra: Partial<Block["steps"] extends undefined ? never : NonNullable<Block["steps"]>[StepKey]> = {}) {
  return {
    step, en, available: true, source: "jsonl" as const, output_version: "v1", model: "m", ts: "",
    notes: [], issues: [], related: [], ...extra,
  };
}

function makeBlock(overrides: Partial<Block> = {}): Block {
  return {
    id: "U15-P0002", seq: 2, kind: "body", cn: "中文", en_step3: STEP3, en: STEP4,
    en_spans: [], cn_sentences: [], en_sentences: [], groups: [], align_status: "ok",
    fingerprint: "fp", output_version: "v1", opinions: [], confirmed: false, parked: false,
    has_draft: false, draft_rev: 0, state: "generated", stale_reasons: [],
    steps: {
      step1: snapshot("step1", STEP1, { issues: [{ id: "V-1", level: "warn", detail: "句子过长" }] }),
      step2: snapshot("step2", STEP2, { notes: ["`U15-P0002`：删去 far 与 today 之外的冗词。"] }),
      step3: snapshot("step3", STEP3, { related: ["「bazaar」：集市一词统一为 bazaar。"] }),
      step4: snapshot("step4", STEP4),
    },
    ...overrides,
  };
}

function renderPreview(block: Block, step: Parameters<typeof stepView>[1], mode: "clean" | "review",
                       props: Partial<Parameters<typeof StepRichPreview>[0]> = {}, text?: string) {
  const view: StepView = stepView(block, step, text);
  const onSwitchReview = vi.fn(), onSwitchClean = vi.fn(), onOpenOpinions = vi.fn(), onToggleCard = vi.fn();
  const utils = render(
    <StepRichPreview block={block} view={view} mode={mode} cardOpen={false}
      onSwitchReview={onSwitchReview} onSwitchClean={onSwitchClean}
      onOpenOpinions={onOpenOpinions} onToggleCard={onToggleCard} {...props} />,
  );
  return { ...utils, view, onSwitchReview, onSwitchClean, onOpenOpinions, onToggleCard };
}

const previewText = (container: HTMLElement) => container.querySelector(".step-preview")?.textContent;

describe("StepRichPreview · 无审阅（模式 A）", () => {
  it("shows the step text verbatim with underlines only — no backgrounds, no strikethrough", () => {
    const block = makeBlock();
    const { container } = renderPreview(block, "step4", "clean");
    expect(previewText(container)).toBe(STEP4);
    expect(container.querySelector(".step-del")).toBeNull();
    expect(container.querySelector(".step-ins")).toBeNull();
    // Step 4 相对 Step 3 删掉了 today：只剩一个删除锚点。
    expect(container.querySelectorAll(".step-mark")).toHaveLength(0);
    expect(container.querySelector(".step-anchor")?.getAttribute("aria-label")).toBe("已删除：today");
  });

  it("marks wording changes with their category and keeps the paragraph intact", () => {
    const block = makeBlock();
    const { container } = renderPreview(block, "step3", "clean");
    expect(previewText(container)).toBe(STEP3);
    const marks = [...container.querySelectorAll<HTMLElement>(".step-mark")];
    expect(marks.map((mark) => [mark.dataset.mark, mark.textContent])).toEqual([["polish", "bazaar"]]);
    // 每个标记都有可读名称：颜色不是唯一线索。
    for (const mark of marks) expect(mark.getAttribute("title")).toContain("润色");
  });

  it("opens the popover on double-click or Enter and closes it on Escape, scroll, or a step change", () => {
    // 本段没有被章节说明点名：浮层给出「查看整章说明」的入口。
    const block = makeBlock({ steps: { step1: snapshot("step1", STEP1), step2: snapshot("step2", STEP2),
      step3: snapshot("step3", STEP3), step4: snapshot("step4", STEP4) } });
    const { container, rerender, view } = renderPreview(block, "step3", "clean",
      { stepNotes: { step3: "整章易读性说明：全章统一了集市的译名。" } });
    const mark = container.querySelector(".step-mark") as HTMLElement;
    fireEvent.doubleClick(mark);
    const popover = screen.getByTestId("step-popover");
    expect(popover.textContent).toContain("Step 2 → Step 3 差异与修改意见");
    expect(popover.querySelector(".step-del")?.textContent).toBe("market");
    expect(popover.querySelector(".step-ins")?.textContent).toBe("bazaar");
    // Step 2 / 3 的说明来自章节说明：本段没有被点名时给出入口。
    expect(screen.getByTestId("step-popover-notes").textContent).toContain("本段无单独文字注记");
    fireEvent.click(screen.getByTestId("step-popover-chapter"));
    expect(screen.getByTestId("step-popover").textContent).toContain("整章易读性说明");
    fireEvent.keyDown(popover, { key: "Escape" });
    expect(screen.queryByTestId("step-popover")).toBeNull();

    // jsdom 不排版：给片段一个可变的位置。列表为抵消行高变化做的微调滚动不挪动片段，浮层留着；真滚走才关。
    let top = 40;
    mark.getBoundingClientRect = () => ({ top, bottom: top + 18, height: 18 }) as DOMRect;
    fireEvent.keyDown(mark, { key: "Enter" });
    expect(screen.getByTestId("step-popover")).toBeTruthy();
    fireEvent.scroll(window);
    expect(screen.queryByTestId("step-popover")).toBeTruthy();
    top = 260;
    fireEvent.scroll(window);
    expect(screen.queryByTestId("step-popover")).toBeNull();

    fireEvent.doubleClick(mark);
    expect(screen.getByTestId("step-popover")).toBeTruthy();
    rerender(
      <StepRichPreview block={block} view={{ ...view, step: "step4" }} mode="clean" cardOpen={false} />,
    );
    expect(screen.queryByTestId("step-popover")).toBeNull();
  });

  it("hands over to 审阅修订 from the popover, and leaves review mode without a popover", () => {
    const block = makeBlock();
    const clean = renderPreview(block, "step3", "clean", { cardOpen: false });
    fireEvent.doubleClick(clean.container.querySelector(".step-mark") as HTMLElement);
    fireEvent.click(screen.getByTestId("step-popover-review"));
    expect(clean.onSwitchReview).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId("step-popover")).toBeNull();
    clean.unmount();

    // 审阅修订里旧文新文已经并排写在正文上，双击不再弹层（说明书只给无审阅模式定义了双击浮层）。
    const review = renderPreview(block, "step3", "review", { cardOpen: false });
    fireEvent.doubleClick(review.container.querySelector(".step-ins") as HTMLElement);
    expect(screen.queryByTestId("step-popover")).toBeNull();
    expect(review.onSwitchReview).not.toHaveBeenCalled();
  });

  it("lays old highlights only on text that carries no change mark", () => {
    const block = makeBlock();
    const { container } = renderPreview(block, "step3", "clean", {
      // 句组高亮横跨一处改动：改动处保留下划线，其余文字才上底色。
      overlays: [{ start: 0, end: 17, className: "group-active" }],
    });
    expect(previewText(container)).toBe(STEP3);
    const highlighted = [...container.querySelectorAll("[data-testid='step-overlay']")]
      .map((node) => node.textContent).join("");
    expect(highlighted).toBe("He went to the ");
    expect(container.querySelector("[data-testid='step-overlay']")?.className).toContain("group-active");
    expect(container.querySelector(".step-mark")?.textContent).toBe("bazaar");
  });
});

describe("StepRichPreview · 审阅修订（模式 B）", () => {
  it("renders the merged inline diff: old text struck through, new text highlighted", () => {
    const block = makeBlock();
    const { container } = renderPreview(block, "step3", "review", { cardOpen: false });
    expect([...container.querySelectorAll(".step-del")].map((node) => node.textContent)).toEqual(["market"]);
    expect([...container.querySelectorAll(".step-ins")].map((node) => node.textContent)).toEqual(["bazaar"]);
    expect(container.querySelector(".step-ins")?.getAttribute("data-term")).toBe("false");
    expect(container.querySelector(".step-anchor")).toBeNull();
    // 一处替换只产生一对红绿块，不会一词一红一绿。
    expect(container.querySelectorAll(".step-del")).toHaveLength(1);
  });

  it("flags a glossary change as a term block", () => {
    const block = makeBlock();
    const { container } = renderPreview(block, "step3", "review", {
      cardOpen: false,
      glossary: [{ term: "集市", expected: "bazaar", applied: true, block_ids: ["U15-P0002"], note: "", suspect_spelling: false }],
    });
    expect(container.querySelector(".step-ins")?.getAttribute("data-term")).toBe("true");
  });

  it("summarises each step in a collapsible card", () => {
    const block = makeBlock();
    const step2 = renderPreview(block, "step2", "review", { cardOpen: true });
    const card = screen.getByTestId("step-card");
    expect(card.getAttribute("data-open")).toBe("true");
    expect(card.textContent).toContain("复核说明");
    expect(card.textContent).toContain("`U15-P0002`：删去 far");
    step2.unmount();

    const step3 = renderPreview(block, "step3", "review", { cardOpen: true });
    expect(screen.getByTestId("step-card").textContent).toContain("相关注记");
    step3.unmount();

    const step4 = renderPreview(block, "step4", "review", { cardOpen: true });
    expect(screen.getByTestId("step-card").textContent).toContain("AI 初审意见");
    fireEvent.click(screen.getByTestId("step-card-opinions"));
    expect(step4.onOpenOpinions).toHaveBeenCalledTimes(1);
    step4.unmount();

    const final = renderPreview(block, "final", "review", { cardOpen: true }, "He went to the market.");
    const finalCard = screen.getByTestId("step-card");
    expect(finalCard.textContent).toContain("人工修订");
    expect(finalCard.textContent).toContain("bazaar");
    fireEvent.click(screen.getByTestId("step-card-clean"));
    expect(final.onSwitchClean).toHaveBeenCalledTimes(1);
    final.unmount();

    const step1 = renderPreview(block, "step1", "review", { cardOpen: true });
    expect(screen.getByTestId("step-card").textContent).toContain("质检告警");
    expect(screen.getByTestId("step-card").textContent).toContain("句子过长");
    step1.unmount();

    // 没有告警的 Step 1 没有可摘要的内容，不出卡片。
    const quiet = makeBlock({ steps: { step1: snapshot("step1", STEP1) } });
    const none = renderPreview(quiet, "step1", "review", { cardOpen: true });
    expect(screen.queryByTestId("step-card")).toBeNull();
    none.unmount();
  });

  it("keeps the card collapsed until asked, and toggles through the parent", () => {
    const block = makeBlock();
    const { container, onToggleCard } = renderPreview(block, "step3", "review", { cardOpen: false });
    expect(screen.getByTestId("step-card").getAttribute("data-open")).toBe("false");
    expect(container.textContent).not.toContain("相关注记");
    fireEvent.click(screen.getByTestId("step-card").querySelector(".step-card-head") as HTMLElement);
    expect(onToggleCard).toHaveBeenCalledTimes(1);
  });

  it("hides the summary card in 无审阅 mode", () => {
    renderPreview(makeBlock(), "step3", "clean", { cardOpen: true });
    expect(screen.queryByTestId("step-card")).toBeNull();
  });
});

describe("StepRichPreview · selection", () => {
  it("keeps the double-clicked span selected and the popover open across an unrelated re-render", () => {
    const block = makeBlock();
    const { container, rerender } = renderPreview(block, "step3", "clean");
    const mark = container.querySelector<HTMLElement>(".step-mark");
    if (!mark) throw new Error("没有渲染出改动标记");
    fireEvent.doubleClick(mark);
    expect(mark.dataset.selected).toBe("true");
    // 页面别处重渲染时行组件会换一份新的 block / view / 术语表对象：片段被重新生成，选中状态不能跟着丢。
    const fresh = { ...block };
    rerender(
      <StepRichPreview block={fresh} view={stepView(fresh, "step3")} mode="clean" cardOpen={false}
        glossary={[]} onSwitchReview={vi.fn()} onSwitchClean={vi.fn()} />,
    );
    expect(screen.getByTestId("step-popover")).toBeTruthy();
    expect(container.querySelector<HTMLElement>(".step-mark")?.dataset.selected).toBe("true");
  });
});

describe("StepRichPreview · popover content", () => {
  it("names 审阅成品 on the right of the arrow for a manual edit, not Step 4 twice", () => {
    const block = makeBlock();
    const { container } = renderPreview(block, "final", "clean", {}, "He went to the bazaar today.");
    fireEvent.doubleClick(container.querySelector<HTMLElement>(".step-mark") as HTMLElement);
    const title = screen.getByTestId("step-popover").textContent ?? "";
    expect(title).toContain("Step 4 → 审阅成品");
    expect(title).not.toContain("Step 4 → Step 4");
  });

  it("starts each popover fresh: chapter notes opened for one change stay closed for the next", () => {
    const block = makeBlock({
      steps: { step1: snapshot("step1", "The quick brown fox jumps over the lazy dog."),
               step2: snapshot("step2", "A quick brown fox leaps over a lazy cat.") },
    });
    const { container } = renderPreview(block, "step2", "clean", { stepNotes: { step2: "整章复核说明：全章统一了译名。" } });
    const [first, second] = container.querySelectorAll<HTMLElement>(".step-mark");
    fireEvent.doubleClick(first);
    fireEvent.click(screen.getByTestId("step-popover-chapter"));
    expect(screen.getByTestId("step-popover").textContent).toContain("整章复核说明");
    // 键盘用户不经过「点浮层外」这一步：直接在另一处改动上按回车，浮层换成那一处。
    fireEvent.keyDown(second, { key: "Enter" });
    expect(screen.getByTestId("step-popover").textContent).not.toContain("整章复核说明");
  });
});

describe("StepRichPreview · old highlights", () => {
  it("stacks every old highlight covering a piece of text instead of only the first one", () => {
    const block = makeBlock();
    // 正文与 Step 4 一致：没有改动片段，旧标记直接落在文字上。
    const { container } = renderPreview(block, "final", "clean", {
      overlays: [{ start: 0, end: STEP4.length, className: "human-change" },
                 { start: 11, end: 17, className: "group-active" }],
    }, STEP4);
    expect([...container.querySelectorAll<HTMLElement>("[data-testid='step-overlay']")]
      .map((node) => [node.className, node.textContent])).toEqual([
      ["human-change", "He went to "], ["human-change group-active", "the ba"], ["human-change", "zaar."],
    ]);
  });

  it("keeps a sentence highlight unbroken across a change mark", () => {
    const block = makeBlock();
    const { container } = renderPreview(block, "step3", "clean", {
      overlays: [{ start: 0, end: 17, className: "group-active" }],
    });
    // 改动片段 bazaar 保留下划线、仍是一个整体，同时带上句组底色。
    const mark = container.querySelector<HTMLElement>(".step-mark") as HTMLElement;
    expect(mark.textContent).toBe("bazaar");
    expect(mark.className.split(" ")).toEqual(["step-mark", "group-active"]);
    expect(container.querySelectorAll(".step-mark")).toHaveLength(1);
    expect([...container.querySelectorAll("[data-testid='step-overlay']")].map((node) => node.textContent).join(""))
      .toBe("He went to the ");
  });
});

describe("StepRichPreview · marks next to changes", () => {
  it("shows new text and an untouched redline side by side in review mode, both intact", () => {
    const redline = (span: string) => ({
      id: "r", block_id: "U15-P0002", e_id: "E1", code: "1", layer: 1, severity: "redline" as const, reason: "r", note: "",
      problem_span: span, before: "", after: "", apply_result: "pending" as const, requires_explicit: false, patch_rejected: false,
    });
    const block = makeBlock({ opinions: [redline("to the bazaar")] });
    // 审阅成品在 went 后面插了 very much：新文块紧挨着后面的红线片段，两者都完整呈现。
    const { container } = renderPreview(block, "final", "review", { cardOpen: false }, "He went very much to the bazaar.");
    expect(container.querySelector(".step-ins")?.textContent).toBe("very much");
    expect([...container.querySelectorAll<HTMLElement>(".step-mark")]
      .map((mark) => [mark.dataset.mark, mark.textContent])).toEqual([["redline", "to the bazaar"]]);
    expect(container.querySelector(".step-preview")?.textContent).toBe("He went very much to the bazaar.");
  });

  it("gives the new text priority and never loses a character when a mark starts before it", () => {
    const redline = (span: string) => ({
      id: "r", block_id: "U15-P0002", e_id: "E1", code: "1", layer: 1, severity: "redline" as const, reason: "r", note: "",
      problem_span: span, before: "", after: "", apply_result: "pending" as const, requires_explicit: false, patch_rejected: false,
    });
    const block = makeBlock({ opinions: [redline("went to the bazaar")] });
    const { container } = renderPreview(block, "final", "review", { cardOpen: false }, "He went to the bazaar and back.");
    // 红线从 went 一直延伸到 bazaar，新文 and back 插在它后面：两者都完整呈现。
    expect(container.querySelector(".step-ins")?.textContent).toBe("and back");
    expect(container.querySelector(".step-mark")?.textContent).toBe("went to the bazaar");
    expect(container.querySelector(".step-preview")?.textContent).toBe("He went to the bazaar and back.");
  });
});

describe("StepRichPreview · missing data", () => {
  it("shows plain text with a notice when there is no previous step to compare with", () => {
    const { container } = renderPreview(makeBlock(), "step1", "clean");
    expect(screen.getByTestId("step-no-base").textContent).toBe("缺少上一步基准，仅显示本步原文");
    expect(previewText(container)).toBe(STEP1);
    expect(container.querySelector(".step-mark")).toBeNull();
  });

  it("explains when the batch has no output for the step instead of rendering an empty box", () => {
    const block = makeBlock({ steps: { step3: snapshot("step3", STEP3), step4: snapshot("step4", STEP4) } });
    const { container } = renderPreview(block, "step2", "review", { cardOpen: true });
    expect(container.textContent).toContain("本批次未包含该步骤产物");
    expect(container.querySelector(".step-preview")).toBeNull();
    expect(screen.queryByTestId("step-card")).toBeNull();
  });

  it("keeps the text intact when an untouched redline overlaps itself in review mode", () => {
    const block = makeBlock({
      opinions: [
        { id: "a", block_id: "U15-P0002", e_id: "E1", code: "1", layer: 1, severity: "redline", reason: "a", note: "",
          problem_span: "went to", before: "", after: "", apply_result: "pending", requires_explicit: false,
          patch_rejected: false },
        { id: "b", block_id: "U15-P0002", e_id: "E1", code: "2", layer: 1, severity: "redline", reason: "b", note: "",
          problem_span: "to the bazaar", before: "", after: "", apply_result: "pending", requires_explicit: false,
          patch_rejected: false },
      ],
    });
    // 红线意见只在 Step 4 与审阅成品里挂载；Step 4 相对 Step 3 删掉了 today。
    const { container } = renderPreview(block, "step4", "review", { cardOpen: false });
    expect([...container.querySelectorAll(".step-del"), ...container.querySelectorAll(".step-ins")]
      .map((node) => node.textContent).join("")).toBe("today");
    // 两段红线在「to」上重叠：后一段不再单独成段，但正文一个字符都不能丢。
    expect(container.querySelector(".step-preview")?.textContent).toBe("He went to the bazaartoday.");
    const marks = [...container.querySelectorAll<HTMLElement>(".step-mark")];
    // 两条红线合起来仍覆盖「went to the bazaar」，中间没有被挖空。
    expect(marks.map((mark) => [mark.dataset.mark, mark.textContent])).toEqual([
      ["redline", "went to"], ["redline", " the bazaar"],
    ]);
    // 删掉的 today 原本在句号前面：删除块也必须排在句号前面，而不是被挤到段尾。
    const flow = [...container.querySelector(".step-preview")!.childNodes].map((node) => node.textContent);
    expect(flow.slice(-2)).toEqual(["today", "."]);
  });
});
