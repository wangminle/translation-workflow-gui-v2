import { describe, expect, it } from "vitest";
import type { Block, GlossaryHit, Opinion, StepKey } from "../api/types";
import {
  buildChangeSpans, blockHasStep, countChanges, prevStepOf, sentenceNoAt, stepView, unitHasStep,
} from "./stepDiff";

const STEP1 = "Why do the people around them grow colder, and why is there no bottom line left?";
const STEP2 = "Why do the people around them grow colder, and why is there no bottom line in anything?";
const STEP3 = "Why are those around them growing colder and colder, and why do they no longer have any bottom line?";
const STEP4 = "Why do those around them grow colder and colder, and why do they no longer have any bottom line?";

function snapshot(step: StepKey, en: string) {
  return {
    step, en, available: true, source: "jsonl" as const, output_version: "v1", model: "m", ts: "",
    notes: [], issues: [], related: [],
  };
}

function makeBlock(overrides: Partial<Block> = {}): Block {
  return {
    id: "U15-P0002", seq: 2, kind: "body", cn: "中文", en_step3: STEP3, en: STEP4,
    en_spans: [], cn_sentences: [], en_sentences: [], groups: [], align_status: "ok",
    fingerprint: "fp", output_version: "v1", opinions: [], confirmed: false, parked: false,
    has_draft: false, draft_rev: 0, state: "generated", stale_reasons: [],
    steps: {
      step1: snapshot("step1", STEP1), step2: snapshot("step2", STEP2),
      step3: snapshot("step3", STEP3), step4: snapshot("step4", STEP4),
    },
    ...overrides,
  };
}

function makeOpinion(overrides: Partial<Opinion> = {}): Opinion {
  return {
    id: "O1", block_id: "U15-P0002", sent_no: 1, e_id: "E1", code: "C1", layer: 1, severity: "normal",
    reason: "", note: "", problem_span: "", before: "", after: "", apply_result: "pending",
    requires_explicit: false, patch_rejected: false, ...overrides,
  };
}

/** 只留某一步的两份文本，便于逐条验证分类规则。 */
function pair(step: StepKey, prevEn: string, en: string, block: Partial<Block> = {}) {
  const made = makeBlock(block);
  made.steps = { [step]: snapshot(step, en) };
  return { block: made, view: stepView({ ...made, steps: { ...prevOf(step, prevEn), [step]: snapshot(step, en) } }, step) };
}

function prevOf(step: StepKey, prevEn: string) {
  const previous = prevStepOf(step);
  return previous && previous !== "final" ? { [previous]: snapshot(previous as StepKey, prevEn) } : {};
}

const marksOf = (block: Block, view: ReturnType<typeof stepView>, glossary: GlossaryHit[] = []) =>
  buildChangeSpans(block, view, glossary).map((span) => [span.mark, span.chunk.oldText, span.chunk.newText]);

describe("stepView / blockHasStep / unitHasStep", () => {
  it("compares each step with the step right before it; Step 1 has no base", () => {
    const block = makeBlock();
    expect(prevStepOf("step1")).toBeNull();
    expect(prevStepOf("final")).toBe("step4");
    expect(stepView(block, "step1")).toMatchObject({ text: STEP1, prevText: "", hasBase: false });
    expect(stepView(block, "step2")).toMatchObject({ text: STEP2, prevText: STEP1, hasBase: true });
    expect(stepView(block, "step3")).toMatchObject({ text: STEP3, prevText: STEP2, hasBase: true });
    expect(stepView(block, "step4")).toMatchObject({ text: STEP4, prevText: STEP3, hasBase: true });
  });

  it("shows the draft for 审阅成品 when one exists, otherwise the disk Step 4", () => {
    const block = makeBlock({ en: STEP4 });
    expect(stepView(block, "final")).toMatchObject({ text: STEP4, prevText: STEP4, hasBase: true });
    expect(stepView(block, "final", "Draft text.")).toMatchObject({ text: "Draft text.", prevText: STEP4 });
  });

  it("falls back to the legacy block fields and reports a missing base", () => {
    const legacy = makeBlock({ steps: { step3: snapshot("step3", STEP3), step4: snapshot("step4", STEP4) } });
    expect(stepView(legacy, "step3")).toMatchObject({ text: STEP3, prevText: "", hasBase: false });
    expect(stepView(legacy, "step2")).toMatchObject({ text: "", prevText: "", hasBase: false });
    const bare = makeBlock({ steps: undefined });
    expect(stepView(bare, "step3").text).toBe(STEP3);
    expect(stepView(bare, "final").prevText).toBe(STEP4);
  });

  it("greys out a step tab from available_steps, or from the blocks when the field is absent", () => {
    const block = makeBlock();
    const legacy = makeBlock({ steps: { step3: snapshot("step3", STEP3), step4: snapshot("step4", STEP4) } });
    expect(blockHasStep(block, "step2")).toBe(true);
    expect(blockHasStep(legacy, "step1")).toBe(false);
    expect(blockHasStep(legacy, "final")).toBe(true);
    expect(unitHasStep({ blocks: [block, legacy], available_steps: ["step3", "step4"] }, "step2")).toBe(false);
    expect(unitHasStep({ blocks: [block, legacy], available_steps: ["step3", "step4"] }, "step4")).toBe(true);
    expect(unitHasStep({ blocks: [legacy] }, "step2")).toBe(false);
    expect(unitHasStep({ blocks: [block, legacy] }, "step2")).toBe(true);
    expect(unitHasStep({ blocks: [] }, "final")).toBe(true);
  });

  it("keeps Step 3 / 4 clickable when the backend degrades to an empty step list", () => {
    // 快照装配失败时后端回传 available_steps 为空、块上没有 steps，但 Step 3 / 4 的既有字段还在。
    const degraded = makeBlock({ steps: {} });
    const unit = { blocks: [degraded], available_steps: [] as StepKey[] };
    expect(unitHasStep(unit, "step3")).toBe(true);
    expect(unitHasStep(unit, "step4")).toBe(true);
    expect(unitHasStep(unit, "step1")).toBe(false);
    expect(unitHasStep(unit, "step2")).toBe(false);
    expect(blockHasStep(degraded, "step3")).toBe(true);
  });
});

describe("sentenceNoAt", () => {
  it("numbers sentences from 1 using the same split as the opinion dialog", () => {
    const text = "One sentence. Two follows! Is this third?";
    expect(sentenceNoAt(text, 0)).toBe(1);
    expect(sentenceNoAt(text, text.indexOf("Two"))).toBe(2);
    expect(sentenceNoAt(text, text.indexOf("Is"))).toBe(3);
    expect(sentenceNoAt(text, text.length - 1)).toBe(3);
  });
});

describe("buildChangeSpans", () => {
  it("marks nothing when the step has no base to compare with", () => {
    const block = makeBlock();
    expect(buildChangeSpans(block, stepView(block, "step1"))).toEqual([]);
    const legacy = makeBlock({ steps: { step3: snapshot("step3", STEP3) } });
    expect(buildChangeSpans(legacy, stepView(legacy, "step3"))).toEqual([]);
  });

  it("marks an ordinary wording change as polish and a deletion as a delete anchor", () => {
    const { block, view } = pair("step2", "He went to the market today.", "He went to the bazaar.");
    expect(marksOf(block, view)).toEqual([["polish", "market today", "bazaar"]]);
    const gone = pair("step3", "He went to the market today.", "He went to the market.");
    expect(marksOf(gone.block, gone.view)).toEqual([["delete-anchor", "today", ""]]);
  });

  it("marks a change touching a glossary term as term, unless an open redline covers it", () => {
    const { block, view } = pair("step2", "He went to the market.", "He went to the bazaar.");
    const hit: GlossaryHit = {
      term: "集市", expected: "bazaar", applied: true, block_ids: [block.id], note: "", suspect_spelling: false,
    };
    expect(marksOf(block, view, [hit])).toEqual([["term", "market", "bazaar"]]);
    // 别的块的词条不算；不足 4 个字符的选项也不算，避免 a / the 之类的误报。
    expect(marksOf(block, view, [{ ...hit, block_ids: ["U15-P0001"] }])).toEqual([["polish", "market", "bazaar"]]);
    expect(marksOf(block, view, [{ ...hit, expected: "to" }])).toEqual([["polish", "market", "bazaar"]]);

    const red = makeOpinion({ severity: "redline", problem_span: "bazaar" });
    const redBlock = makeBlock({ ...block, opinions: [red] });
    const redView = { ...view, step: "step4" as const };
    expect(marksOf(redBlock, redView, [hit])).toEqual([["redline", "market", "bazaar"]]);
  });

  it("attaches the opinions pointing at deleted text to the delete anchor", () => {
    const opinion = makeOpinion({ problem_span: "today" });
    const { block, view } = pair("step4", "He went to the market today.", "He went to the market.", { opinions: [opinion] });
    const [span] = buildChangeSpans(block, view);
    expect(span.mark).toBe("delete-anchor");
    expect(span.opinions).toEqual([opinion]);
  });

  it("draws no anchor and counts no change where only spaces or line breaks differ", () => {
    const { block, view } = pair("step4", "He went to the market.  It was loud.", "He went to the market. It was loud.");
    const spans = buildChangeSpans(block, view);
    expect(spans).toEqual([]);
    expect(countChanges(spans)).toEqual({ count: 0, chars: 0 });
  });

  it("matches glossary terms as whole words only", () => {
    const hit: GlossaryHit = {
      term: "心", expected: "mind", applied: true, block_ids: ["U15-P0002"], note: "", suspect_spelling: false,
    };
    // remind / remember 里都含有 mind，但都不是这个词。
    const inside = pair("step2", "Please remind me.", "Please remember me.");
    expect(marksOf(inside.block, inside.view, [hit])).toEqual([["polish", "remind", "remember"]]);
    const whole = pair("step2", "Mind matters.", "Soul matters.");
    expect(marksOf(whole.block, whole.view, [hit])).toEqual([["term", "Mind", "Soul"]]);
    // 所有格与连字符变体仍算这个词。
    expect(marksOf(pair("step2", "the mind's eye.", "the soul's eye.").block,
      pair("step2", "the mind's eye.", "the soul's eye.").view, [hit])[0][0]).toBe("term");
    expect(marksOf(pair("step2", "an open mind-set.", "an open mindset.").block,
      pair("step2", "an open mind-set.", "an open mindset.").view, [hit])[0][0]).toBe("term");
  });

  it("marks a recast sentence as style even on Step 2 / 3", () => {
    const { block, view } = pair("step2", "A man who lived next door was very kind.",
                                 "Our friendly neighbour resided in an adjacent house.");
    expect(marksOf(block, view)).toEqual([["style", "A man who lived next door was very kind",
                                           "Our friendly neighbour resided in an adjacent house"]]);
  });

  it("attaches open Step 4 opinions to the change they point at, never on Step 2 / 3", () => {
    const opinion = makeOpinion({ problem_span: "bazaar" });
    const base = { opinions: [opinion] };
    const step3 = pair("step3", "He went to the market.", "He went to the bazaar.", base);
    expect(marksOf(step3.block, step3.view)).toEqual([["polish", "market", "bazaar"]]);
    expect(buildChangeSpans(step3.block, step3.view)[0].opinions).toEqual([]);

    const step4 = pair("step4", "He went to the market.", "He went to the bazaar.", base);
    const [span] = buildChangeSpans(step4.block, step4.view);
    expect(span.mark).toBe("style");
    expect(span.opinions).toEqual([opinion]);
    // 已经拒绝的意见不再挂载。
    const decided = makeOpinion({ problem_span: "bazaar", decision: {
      id: "D1", block_id: "U15-P0002", opinion_id: "O1", action: "reject", note: "", actor: "me",
      created_at: "",
    } });
    const rejected = pair("step4", "He went to the market.", "He went to the bazaar.", { opinions: [decided] });
    expect(marksOf(rejected.block, rejected.view)).toEqual([["polish", "market", "bazaar"]]);
  });

  it("attaches an opinion by sentence number when it carries no locating span", () => {
    const first = makeOpinion({ id: "O1", sent_no: 1 });
    const second = makeOpinion({ id: "O2", sent_no: 2 });
    const { block, view } = pair("step4", "He went to the market. It was loud.",
                                 "He went to the bazaar. It was very loud.", { opinions: [first, second] });
    const spans = buildChangeSpans(block, view);
    expect(spans.map((span) => [span.chunk.newText, span.opinions.map((op) => op.id)])).toEqual([
      ["bazaar", ["O1"]], ["very", ["O2"]],
    ]);
  });

  it("marks every manual change on 审阅成品 as style", () => {
    const block = makeBlock({
      en: "He went to the market.", steps: { step4: snapshot("step4", "He went to the market.") },
    });
    const view = stepView(block, "final", "He went to the bazaar today.");
    expect(marksOf(block, view)).toEqual([["style", "market", "bazaar today"]]);
  });

  it("keeps an untouched open redline visible where it sits, without counting it as a change", () => {
    const redline = makeOpinion({ id: "R1", severity: "redline", problem_span: "loud" });
    const { block, view } = pair("step4", "He went to the market. It was loud.",
                                 "He went to the bazaar. It was loud.", { opinions: [redline] });
    const spans = buildChangeSpans(block, view);
    // 第二处「loud」没改动，仍是红线意见指着的地方：按原位置补成未改动的红线片段。
    expect(spans.map((span) => [span.mark, span.chunk.kind, span.chunk.newText, span.chunk.currStart]))
      .toEqual([["polish", "replace", "bazaar", 15], ["redline", "equal", "loud", 30]]);
    expect(spans[1].opinions).toEqual([redline]);
    expect(countChanges(spans)).toEqual({ count: 1, chars: 12 });
    // 已经裁决过的红线不再出现。
    const decided = makeOpinion({
      id: "R2", severity: "redline", problem_span: "loud",
      decision: { id: "D", block_id: "U15-P0002", opinion_id: "R2", action: "accept", note: "", actor: "me", created_at: "" },
    });
    const closed = pair("step4", "He went to the market. It was loud.", "He went to the bazaar. It was loud.",
                        { opinions: [decided] });
    expect(marksOf(closed.block, closed.view)).toEqual([["polish", "market", "bazaar"]]);
    expect(countChanges([])).toEqual({ count: 0, chars: 0 });
  });
});
