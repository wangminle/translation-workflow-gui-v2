import { describe, expect, it } from "vitest";
import type { Block } from "../api/types";
import {
  clampSpans, findSpan, groupRange, mergeSpans, openGuards, openRedlines,
  segmentWithMarks, wordDiff,
} from "./text";

const block: Block = {
  id: "U01-P0002", seq: 1, kind: "body", cn: "中文", en: "The quick brown fox.",
  en_step3: "A quick brown fox.", en_spans: [[4, 9]], cn_sentences: ["中文"],
  en_sentences: ["The quick brown fox."],
  groups: [{ cn_ids: [1], en_ids: [1], cn_text: "中文", en_text: "The quick brown fox.", status: "exact", ratio: "1:1" }],
  align_status: "ok", origin_page: 3, fingerprint: "fp", output_version: "ov",
  opinions: [
    { id: "o1", block_id: "U01-P0002", e_id: "E1", code: "1.1.1", layer: 1, severity: "redline",
      reason: "", note: "", problem_span: "quick", before: "", after: "", apply_result: "applied",
      requires_explicit: true, patch_rejected: false },
    { id: "o2", block_id: "U01-P0002", e_id: "E1", code: "1.1.3", layer: 1, severity: "redline",
      reason: "", note: "", problem_span: "brown", before: "", after: "", apply_result: "guard_rejected",
      requires_explicit: true, patch_rejected: true },
  ],
  confirmed: false, parked: false, has_draft: false, draft_rev: 0, state: "blocked", stale_reasons: [],
};

describe("span utilities", () => {
  it("merges overlapping spans", () => {
    expect(mergeSpans([[1, 3], [2, 5], [8, 9]])).toEqual([[1, 5], [8, 9]]);
  });
  it("clamps out of range spans", () => {
    expect(clampSpans([[-2, 3], [4, 99]], 10)).toEqual([[0, 3], [4, 10]]);
  });
  it("finds only real substrings", () => {
    expect(findSpan("abc def", "def")).toEqual([4, 7]);
    expect(findSpan("abc", "zzz")).toBeNull();
  });
  it("segments text with class marks", () => {
    const segments = segmentWithMarks("abcdef", [{ start: 1, end: 3, className: "redline" }]);
    expect(segments.map((s) => s.text).join("")).toBe("abcdef");
    expect(segments.find((s) => s.className === "redline")?.text).toBe("bc");
  });
  it("builds redline spans from opinions", () => {
    expect(redlineSpansOf(block)).toEqual([[4, 9], [10, 15]]);
  });
  it("opens only undecided redlines and guards", () => {
    expect(openRedlines(block)).toHaveLength(2);
    expect(openGuards(block)).toHaveLength(1);
  });
  it("computes a group range", () => {
    expect(groupRange(block, block.groups[0])).toEqual([0, 20]);
  });
});

function redlineSpansOf(value: Block) {
  return value.opinions
    .filter((op) => op.severity === "redline")
    .map((op) => findSpan(value.en, op.problem_span))
    .filter(Boolean);
}

describe("wordDiff", () => {
  it("marks deleted and inserted words", () => {
    const tokens = wordDiff("The quick fox", "The slow fox");
    expect(tokens.some((t) => t.type === "del" && t.text.includes("quick"))).toBe(true);
    expect(tokens.some((t) => t.type === "ins" && t.text.includes("slow"))).toBe(true);
  });
  it("returns equality for identical text", () => {
    expect(wordDiff("same text", "same text").every((t) => t.type === "eq")).toBe(true);
  });
});
