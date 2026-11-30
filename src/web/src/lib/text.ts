import type { Block, Opinion, SentenceGroup } from "../api/types";

export type Span = [number, number];
export interface Marked {
  start: number;
  end: number;
  className: string;
}

export function clampSpans(spans: Span[], length: number): Span[] {
  return (spans || [])
    .map((s) => [Math.max(0, Math.min(length, s[0])), Math.max(0, Math.min(length, s[1]))] as Span)
    .filter((s) => s[1] > s[0]);
}

export function mergeSpans(spans: Span[]): Span[] {
  const sorted = [...spans].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const out: Span[] = [];
  for (const [s, e] of sorted) {
    if (out.length && s <= out[out.length - 1][1]) {
      out[out.length - 1][1] = Math.max(out[out.length - 1][1], e);
    } else {
      out.push([s, e]);
    }
  }
  return out;
}

export function segmentWithMarks(text: string, marks: Marked[]) {
  const cuts = new Set<number>([0, text.length]);
  for (const mark of marks) {
    cuts.add(mark.start);
    cuts.add(mark.end);
  }
  const points = Array.from(cuts).sort((a, b) => a - b);
  const out: { text: string; className: string; start: number; end: number }[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const start = points[i];
    const end = points[i + 1];
    if (end <= start) continue;
    const classes = marks
      .filter((m) => m.start <= start && m.end >= end)
      .map((m) => m.className)
      .join(" ");
    out.push({ text: text.slice(start, end), className: classes, start, end });
  }
  return out;
}

export function findSpan(text: string, needle: string): Span | null {
  if (!needle) return null;
  const idx = text.indexOf(needle);
  if (idx < 0) return null;
  return [idx, idx + needle.length];
}

export function redlineSpans(block: Block): Span[] {
  const spans: Span[] = [];
  for (const op of block.opinions) {
    if (op.severity !== "redline") continue;
    const span = findSpan(block.en, op.problem_span);
    if (span) spans.push(span);
  }
  return mergeSpans(spans);
}

export function opinionSpans(block: Block, severity: "redline" | "normal" | "hint"): Span[] {
  const spans: Span[] = [];
  for (const op of block.opinions) {
    if (op.severity !== severity) continue;
    const span = findSpan(block.en, op.problem_span);
    if (span) spans.push(span);
  }
  return mergeSpans(spans);
}

export function groupRange(block: Block, group: SentenceGroup): Span | null {
  return findSpan(block.en, group.en_text || "");
}

export function wordDiff(oldText: string, newText: string) {
  const oldWords = oldText.match(/\S+\s*/g) ?? [];
  const newWords = newText.match(/\S+\s*/g) ?? [];
  const dp: number[][] = Array.from({ length: oldWords.length + 1 }, () =>
    new Array(newWords.length + 1).fill(0),
  );
  for (let i = oldWords.length - 1; i >= 0; i--) {
    for (let j = newWords.length - 1; j >= 0; j--) {
      dp[i][j] = oldWords[i] === newWords[j]
        ? dp[i + 1][j + 1] + 1
        : Math.max(dp[i + 1][j], dp[i][j + 1]);
    }
  }
  const out: { type: "eq" | "del" | "ins"; text: string }[] = [];
  let i = 0;
  let j = 0;
  while (i < oldWords.length && j < newWords.length) {
    if (oldWords[i] === newWords[j]) {
      out.push({ type: "eq", text: oldWords[i] });
      i++;
      j++;
    } else if (dp[i + 1][j] >= dp[i][j + 1]) {
      out.push({ type: "del", text: oldWords[i] });
      i++;
    } else {
      out.push({ type: "ins", text: newWords[j] });
      j++;
    }
  }
  while (i < oldWords.length) out.push({ type: "del", text: oldWords[i++] });
  while (j < newWords.length) out.push({ type: "ins", text: newWords[j++] });
  return out;
}

export function openRedlines(block: Block): Opinion[] {
  return block.opinions.filter(
    (op) => op.severity === "redline" && (!op.decision || !["accept", "reject"].includes(op.decision.action)),
  );
}

export function openGuards(block: Block): Opinion[] {
  return block.opinions.filter(
    (op) => op.apply_result === "guard_rejected" &&
      (!op.decision || !["accept", "reject"].includes(op.decision.action)),
  );
}

export function blockStatusText(block: Block): string {
  if (block.state === "blocked") return "status.blocked";
  if (block.state === "parked") return "status.parked";
  if (block.state === "confirmed") return "status.confirmed";
  return "status.pending";
}

export function isBlocked(block: Block): boolean {
  return block.state === "blocked" || block.state === "parked";
}

export function isStale(block: Block): boolean {
  return block.stale_reasons.length > 0 && !block.confirmed;
}
