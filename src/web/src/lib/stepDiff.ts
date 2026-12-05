/**
 * 步骤可视化的纯函数：词级 Diff 归并、长段按句加速、下划线语义分色与意见挂载。
 *
 * 不依赖 React，便于单测全量覆盖。上一步 → 本步的比较固定为相邻两步。
 */
import type { Block, BlockStepSnapshot, GlossaryHit, Opinion, StepKey } from "../api/types";

export type PreviewStep = StepKey | "final";
export type ReviewViewMode = "clean" | "review";
export const STEP_ORDER: PreviewStep[] = ["step1", "step2", "step3", "step4", "final"];
/** 超过这个英文词数就先按句子对齐，再只对有差异的句子做词级 LCS。 */
export const LONG_PARAGRAPH_WORDS = 400;

export type ChunkKind = "equal" | "replace" | "insert" | "delete";
export interface DiffChunk {
  kind: ChunkKind;
  /** 上一步的文字；insert 时为空串。 */
  oldText: string;
  /** 本步的文字；delete 时为空串（纯删除锚点）。 */
  newText: string;
  /** 两个版本里的起止位置；行尾空白不进范围，下划线只画到真正的文字。 */
  prevStart: number;
  prevEnd: number;
  currStart: number;
  currEnd: number;
}

interface Token { text: string; start: number }
interface Op { type: "eq" | "del" | "ins"; old?: Token; next?: Token }

// 词、单个标点、空白各自成 token：标点或空白的变化只影响它自己，不会把整句话拖进改动。
const TOKENS = /\p{L}+|\p{N}+|[^\s\p{L}\p{N}]|\s+/gu;
// 「长段」按英文词数计。
const WORD_COUNT = /\S+/g;
// 句界：句末标点（可带后引号 / 括号）连同其后的空白。缩写被切开只影响效率，不影响结果。
const SENTENCES = /[\s\S]*?[.!?…]+["'”’)\]]*\s*|[\s\S]+$/g;

function tokens(text: string, base: number, pattern: RegExp): Token[] {
  const out: Token[] = [];
  for (const match of text.matchAll(pattern)) {
    out.push({ text: match[0], start: base + (match.index ?? 0) });
  }
  return out;
}

function countTexts(list: Token[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const token of list) counts.set(token.text, (counts.get(token.text) ?? 0) + 1);
  return counts;
}

/** 只在一边出现的 token 不可能被匹配：先摘出去，DP 只算两边都有的。 */
function sharedIndexes(list: Token[], other: Map<string, number>): number[] {
  const kept: number[] = [];
  list.forEach((token, index) => { if (other.has(token.text)) kept.push(index); });
  return kept;
}

// DP 表的格子数上限：超过就只按唯一词对齐，任何输入都不会卡住。
const MAX_DP_CELLS = 1_500_000;

/** 最长公共子序列的编辑脚本；同一处连续的 del / ins 由调用方归并。 */
function lcs(a: Token[], b: Token[]): Op[] {
  const ops: Op[] = [];
  // 两头相同的部分直接对齐，只有中间进 DP；这不改变最长公共子序列的长度。
  let head = 0;
  while (head < a.length && head < b.length && a[head].text === b[head].text) {
    ops.push({ type: "eq", old: a[head], next: b[head] });
    head += 1;
  }
  let endA = a.length, endB = b.length;
  const tail: Op[] = [];
  while (endA > head && endB > head && a[endA - 1].text === b[endB - 1].text) {
    endA -= 1;
    endB -= 1;
    tail.push({ type: "eq", old: a[endA], next: b[endB] });
  }
  ops.push(...diffCore(a.slice(head, endA), b.slice(head, endB)), ...tail.reverse());
  return ops;
}

function diffCore(a: Token[], b: Token[]): Op[] {
  const keptA = sharedIndexes(a, countTexts(b)), keptB = sharedIndexes(b, countTexts(a));
  const n = keptA.length, m = keptB.length;
  if (n * m > MAX_DP_CELLS) return anchorsOnly(a, b);
  // 词形换成整数再比较，DP 内层循环不碰字符串。
  const ids = new Map<string, number>();
  const idOf = (token: Token) => {
    let id = ids.get(token.text);
    if (id === undefined) {
      id = ids.size;
      ids.set(token.text, id);
    }
    return id;
  };
  const idA = Int32Array.from(keptA, (index) => idOf(a[index]));
  const idB = Int32Array.from(keptB, (index) => idOf(b[index]));
  const width = m + 1;
  const table = new Uint16Array((n + 1) * width);
  for (let i = n - 1; i >= 0; i -= 1) {
    const row = i * width, below = row + width, ai = idA[i];
    for (let j = m - 1; j >= 0; j -= 1) {
      const down = table[below + j], right = table[row + j + 1];
      table[row + j] = ai === idB[j] ? table[below + j + 1] + 1 : down >= right ? down : right;
    }
  }
  // 回溯；被摘掉的 token 在它那一侧的下一条 op 之前补回，顺序不变。
  const ops: Op[] = [];
  let ia = 0, ib = 0, i = 0, j = 0;
  const dropA = (limit: number) => {
    for (; ia < limit; ia += 1) ops.push({ type: "del", old: a[ia] });
  };
  const dropB = (limit: number) => {
    for (; ib < limit; ib += 1) ops.push({ type: "ins", next: b[ib] });
  };
  while (i < n && j < m) {
    if (idA[i] === idB[j]) {
      dropA(keptA[i]);
      dropB(keptB[j]);
      ops.push({ type: "eq", old: a[keptA[i]], next: b[keptB[j]] });
      ia = keptA[i] + 1;
      ib = keptB[j] + 1;
      i += 1;
      j += 1;
    } else if (table[(i + 1) * width + j] >= table[i * width + j + 1]) {
      dropA(keptA[i]);
      ops.push({ type: "del", old: a[keptA[i]] });
      ia = keptA[i] + 1;
      i += 1;
    } else {
      dropB(keptB[j]);
      ops.push({ type: "ins", next: b[keptB[j]] });
      ib = keptB[j] + 1;
      j += 1;
    }
  }
  dropA(a.length);
  dropB(b.length);
  return ops;
}

/** 超大输入的保护：只拿两边各只出现一次的词做锚点（按位置求最长递增），不做 DP。 */
function anchorsOnly(a: Token[], b: Token[]): Op[] {
  const countsA = countTexts(a), countsB = countTexts(b);
  const solo = new Map<string, number>();
  b.forEach((token, index) => {
    if (countsA.get(token.text) === 1 && countsB.get(token.text) === 1) solo.set(token.text, index);
  });
  const pairs: [number, number][] = [];
  a.forEach((token, index) => {
    const match = solo.get(token.text);
    if (match !== undefined) pairs.push([index, match]);
  });
  const tails: number[] = [], before: number[] = [];
  pairs.forEach(([, j], k) => {
    let low = 0, high = tails.length;
    while (low < high) {
      const mid = (low + high) >> 1;
      if (pairs[tails[mid]][1] < j) low = mid + 1;
      else high = mid;
    }
    before[k] = low > 0 ? tails[low - 1] : -1;
    tails[low] = k;
  });
  const chain: number[] = [];
  for (let k = tails[tails.length - 1] ?? -1; k >= 0; k = before[k]) chain.push(k);
  const ops: Op[] = [];
  let ia = 0, ib = 0;
  for (let c = chain.length - 1; c >= 0; c -= 1) {
    const [i, j] = pairs[chain[c]];
    for (; ia < i; ia += 1) ops.push({ type: "del", old: a[ia] });
    for (; ib < j; ib += 1) ops.push({ type: "ins", next: b[ib] });
    ops.push({ type: "eq", old: a[i], next: b[j] });
    ia = i + 1;
    ib = j + 1;
  }
  for (; ia < a.length; ia += 1) ops.push({ type: "del", old: a[ia] });
  for (; ib < b.length; ib += 1) ops.push({ type: "ins", next: b[ib] });
  return ops;
}

/** 长段：先按句子对齐，一串有差异的句子里按顺序配对做词级 LCS，多出来的整句增删。 */
function sentenceAligned(prev: string, curr: string): Op[] {
  const out: Op[] = [];
  let olds: Token[] = [], news: Token[] = [];
  const flush = () => {
    const pairs = Math.min(olds.length, news.length);
    for (let k = 0; k < pairs; k += 1) {
      out.push(...lcs(tokens(olds[k].text, olds[k].start, TOKENS),
                      tokens(news[k].text, news[k].start, TOKENS)));
    }
    for (let k = pairs; k < olds.length; k += 1) {
      for (const token of tokens(olds[k].text, olds[k].start, TOKENS)) out.push({ type: "del", old: token });
    }
    for (let k = pairs; k < news.length; k += 1) {
      for (const token of tokens(news[k].text, news[k].start, TOKENS)) out.push({ type: "ins", next: token });
    }
    olds = [];
    news = [];
  };
  for (const op of lcs(tokens(prev, 0, SENTENCES), tokens(curr, 0, SENTENCES))) {
    if (op.type === "eq") {
      flush();
      out.push(op);
    } else if (op.type === "del") {
      olds.push(op.old as Token);
    } else {
      news.push(op.next as Token);
    }
  }
  flush();
  return out;
}

// 只有空白或标点的相同片段：夹在两处改动之间时并入同一个改动块，避免一词一红一绿。
const SEPARATOR_ONLY = /^[\s\p{P}\p{S}]*$/u;

const tokenEnd = (token?: Token) => (token?.start ?? 0) + (token?.text.length ?? 0);

/** 两端的空白不进范围：下划线只画到真正的文字。 */
function trimRange(text: string, from: number, to: number): [number, number] {
  let start = from, stop = to;
  while (start < stop && /\s/.test(text[start])) start += 1;
  while (stop > start && /\s/.test(text[stop - 1])) stop -= 1;
  return [start, stop];
}

// 改动块只记范围，文字一律从原文切片得到，范围与文字因此永远自洽。
function toChunks(prev: string, curr: string, ops: Op[]): DiffChunk[] {
  const chunks: DiffChunk[] = [];
  let oldFrom = -1, oldTo = -1, newFrom = -1, newTo = -1, oldCursor = 0, newCursor = 0;
  let held: Op[] = [];
  const take = (op: Op) => {
    if (op.old) {
      if (oldFrom < 0) oldFrom = op.old.start;
      oldTo = tokenEnd(op.old);
    }
    if (op.next) {
      if (newFrom < 0) newFrom = op.next.start;
      newTo = tokenEnd(op.next);
    }
  };
  // 未改动文字按范围接续：与前一段未改动文字相邻就并进去，两份文本始终是各自原文的切片。
  const pushEqualRange = (oldText: string, newText: string, prevStart: number, prevEnd: number,
                          currStart: number, currEnd: number) => {
    const last = chunks[chunks.length - 1];
    if (last && last.kind === "equal") {
      last.oldText += oldText;
      last.newText += newText;
      last.prevEnd = prevEnd;
      last.currEnd = currEnd;
    } else {
      chunks.push({ kind: "equal", oldText, newText, prevStart, prevEnd, currStart, currEnd });
    }
    oldCursor = prevEnd;
    newCursor = currEnd;
  };
  const pushEqual = (op: Op) => pushEqualRange(op.old?.text ?? "", op.next?.text ?? "",
    op.old?.start ?? oldCursor, tokenEnd(op.old), op.next?.start ?? newCursor, tokenEnd(op.next));
  // 连续的 del 与 ins 归并成一个改动块：delete 锚定在本步里它原来的位置。
  const close = () => {
    if (oldFrom >= 0 || newFrom >= 0) {
      const [prevStart, prevEnd] = oldFrom < 0 ? [oldCursor, oldCursor] : trimRange(prev, oldFrom, oldTo);
      const [currStart, currEnd] = newFrom < 0 ? [newCursor, newCursor] : trimRange(curr, newFrom, newTo);
      const oldBody = prev.slice(prevStart, prevEnd), newBody = curr.slice(currStart, currEnd);
      if (!oldBody && !newBody) {
        // 只差空格或换行：不算改动，不留删除锚点，也不计入改动处数。
        pushEqualRange(oldFrom < 0 ? "" : prev.slice(oldFrom, oldTo), newFrom < 0 ? "" : curr.slice(newFrom, newTo),
          oldFrom < 0 ? oldCursor : oldFrom, oldFrom < 0 ? oldCursor : oldTo,
          newFrom < 0 ? newCursor : newFrom, newFrom < 0 ? newCursor : newTo);
      } else {
        chunks.push({
          kind: oldBody && newBody ? "replace" : newBody ? "insert" : "delete",
          oldText: oldBody, newText: newBody,
          prevStart, prevEnd, currStart, currEnd,
        });
      }
    }
    oldFrom = newFrom = -1;
  };
  for (const op of ops) {
    if (op.type === "eq") {
      if (SEPARATOR_ONLY.test(op.next?.text ?? "") && (oldFrom >= 0 || newFrom >= 0)) {
        held.push(op);
        continue;
      }
      close();
      held.forEach(pushEqual);
      held = [];
      pushEqual(op);
      continue;
    }
    // 扣住的分隔符两侧都是改动：并入同一个改动块。
    held.forEach(take);
    held = [];
    take(op);
    oldCursor = Math.max(oldCursor, op.type === "del" ? tokenEnd(op.old) : oldCursor);
    newCursor = Math.max(newCursor, op.type === "ins" ? tokenEnd(op.next) : newCursor);
  }
  close();
  held.forEach(pushEqual);
  return chunks;
}

/** 上一步 → 本步的结构化改动块：equal / replace / insert / delete，按本步位置升序。 */
export function buildDiffChunks(prevText: string, currText: string): DiffChunk[] {
  const prev = prevText ?? "", curr = currText ?? "";
  if (prev === curr) {
    return prev ? [{
      kind: "equal", oldText: prev, newText: curr,
      prevStart: 0, prevEnd: prev.length, currStart: 0, currEnd: curr.length,
    }] : [];
  }
  const count = (text: string) => (text.match(WORD_COUNT) ?? []).length;
  return toChunks(prev, curr, Math.max(count(prev), count(curr)) > LONG_PARAGRAPH_WORDS
    ? sentenceAligned(prev, curr) : lcs(tokens(prev, 0, TOKENS), tokens(curr, 0, TOKENS)));
}
export type MarkKind = "polish" | "term" | "style" | "redline" | "delete-anchor";

/** 一处改动的展示属性：下划线类别与挂上来的未决 Step 4 意见。 */
export interface ChangeSpan {
  chunk: DiffChunk;
  mark: MarkKind;
  opinions: Opinion[];
}

/** 某一步要展示的文本：本步正文、上一步基准，以及是否有基准可比。 */
export interface StepView {
  step: PreviewStep;
  text: string;
  prevText: string;
  /** Step 1 是起点、旧批次缺上一步时没有基准：只显示本步原文，不做标注。 */
  hasBase: boolean;
  snapshot?: BlockStepSnapshot;
}

export function prevStepOf(step: PreviewStep): PreviewStep | null {
  const index = STEP_ORDER.indexOf(step);
  return index > 0 ? STEP_ORDER[index - 1] : null;
}

function snapshotText(block: Block, step: StepKey): string {
  // 装配结果没有 steps 时，Step 3 / 4 仍可退回块上既有的字段。
  const fallback = step === "step3" ? block.en_step3 : step === "step4" ? block.en : "";
  return block.steps?.[step]?.en || fallback;
}

/** 本步要展示的文本。审阅成品：有草稿按草稿，否则按磁盘 Step 4。 */
export function stepView(block: Block, step: PreviewStep, draftText?: string): StepView {
  if (step === "final") {
    return { step, text: draftText ?? block.en, prevText: snapshotText(block, "step4"), hasBase: true };
  }
  const previous = prevStepOf(step);
  const prevText = previous && previous !== "final" ? snapshotText(block, previous) : "";
  return {
    step, text: snapshotText(block, step), prevText, hasBase: Boolean(prevText),
    snapshot: block.steps?.[step],
  };
}

export function blockHasStep(block: Block, step: PreviewStep): boolean {
  return step === "final" || Boolean(snapshotText(block, step));
}

/** 单元里至少有一块有这一步的产物；缺步的标签据此置灰。 */
export function unitHasStep(unit: { blocks: Block[]; available_steps?: StepKey[] },
                            step: PreviewStep): boolean {
  if (step === "final") return true;
  // 后端回传了可用步骤就以它为准；回传为空（快照装配失败后的降级结果）时退回按块判断，
  // Step 3 / 4 仍能用块上既有的字段展示，不至于连它们也不可点。
  if (unit.available_steps?.length) return unit.available_steps.includes(step);
  return unit.blocks.some((block) => blockHasStep(block, step));
}

/** 未决意见：没有裁决，或裁决不是同意 / 不同意（存疑、部分采纳仍算未决）。 */
export function isOpenOpinion(op: Opinion): boolean {
  return !op.decision || !["accept", "reject"].includes(op.decision.action);
}

/** 词句在文本里的某一次出现是否落进 [start, end)。 */
function overlapsSpan(text: string, start: number, end: number, needle: string): boolean {
  if (!needle) return false;
  for (let from = 0; ; from += 1) {
    const at = text.indexOf(needle, from);
    if (at < 0) return false;
    if (at < end && at + needle.length > start) return true;
    from = at;
  }
}

// 句号 / E 编号用的近似切句（与借句弹窗同一口径），只用于标签与意见定位。
const SENTENCE_SPLIT = /[^.!?…]+[.!?…]+(?:["'”’)\]]+)?\s*|[^.!?…]+$/g;
/** offset 落在第几句（从 1 起）。 */
export function sentenceNoAt(text: string, offset: number): number {
  let index = 1;
  for (const match of text.matchAll(SENTENCE_SPLIT)) {
    if ((match.index ?? 0) + match[0].length > offset) return index;
    index += 1;
  }
  return Math.max(1, index - 1);
}

// 一次替换两边各不少于这么多词且没有任何共同词，视为句式重组而不是润色。
const RECAST_WORDS = 6;
const MIN_TERM_CHARS = 4;

function isRecast(chunk: DiffChunk): boolean {
  if (chunk.kind !== "replace") return false;
  const oldWords = new Set((chunk.oldText.toLowerCase().match(/[a-z']+/g)) ?? []);
  const fresh = (chunk.newText.toLowerCase().match(/[a-z']+/g)) ?? [];
  return oldWords.size >= RECAST_WORDS && fresh.length >= RECAST_WORDS
    && fresh.every((word) => !oldWords.has(word));
}

function termOptions(hit: GlossaryHit): string[] {
  return hit.expected.split(/[;,，；]/).map((word) => word.trim()).filter((word) => word.length >= MIN_TERM_CHARS);
}

/** 术语按整词匹配：mind 命中 Mind / mind's / mind-set，但不命中 remind。 */
function termPattern(word: string): RegExp {
  // 术语以字母或数字起止时才在那一侧要求词边界；不用后行断言，旧版 Safari 不支持。
  const wordChar = "\\p{L}\\p{N}_";
  const head = /^[\p{L}\p{N}_]/u.test(word) ? `(?:^|[^${wordChar}])` : "";
  const tail = /[\p{L}\p{N}_]$/u.test(word) ? `(?![${wordChar}])` : "";
  return new RegExp(head + word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + tail, "iu");
}

/**
 * 给每处改动定下划线类别并挂意见。优先级：未决红线 > 术语 > 句式 / 人工改稿 / 一般意见 > 润色。
 * Step 4 与审阅成品才挂 AI 意见；Step 2 / 3 的说明是整段级的，由弹层直接取 snapshot.notes。
 */
export function buildChangeSpans(block: Block, view: StepView, glossary: GlossaryHit[] = []): ChangeSpan[] {
  return classifyChunks(block, view, view.hasBase ? buildDiffChunks(view.prevText, view.text) : [], glossary);
}

/** 已经算好改动块时的分类入口；审阅修订模式要用同一批改动块画行内 Diff，避免重算。 */
export function classifyChunks(block: Block, view: StepView, chunks: DiffChunk[],
                               glossary: GlossaryHit[] = []): ChangeSpan[] {
  if (!view.hasBase) return [];
  const aiStep = view.step === "step4" || view.step === "final";
  const pending = aiStep ? block.opinions.filter(isOpenOpinion) : [];
  const redlines = pending.filter((op) => op.severity === "redline" || op.patch_rejected);
  const termPatterns = glossary.filter((hit) => hit.block_ids.includes(block.id))
    .flatMap((hit) => termOptions(hit).map(termPattern));
  const hits = (ops: Opinion[], chunk: DiffChunk) => ops.filter((op) => {
    if (overlapsSpan(view.text, chunk.currStart, chunk.currEnd, op.problem_span)
      || overlapsSpan(view.prevText, chunk.prevStart, chunk.prevEnd, op.problem_span)) return true;
    // 没给定位片段的意见按句号归属。
    return !op.problem_span && op.sent_no != null && sentenceNoAt(view.text, chunk.currStart) === op.sent_no;
  });
  const spans: ChangeSpan[] = [];
  for (const chunk of chunks) {
    if (chunk.kind === "equal") continue;
    if (chunk.kind === "delete") {
      // 纯删除也挂意见：按被删掉的旧文在上一步原文里的位置匹配。
      spans.push({ chunk, mark: "delete-anchor", opinions: hits(pending, chunk) });
      continue;
    }
    const both = chunk.oldText + " " + chunk.newText;
    const isTerm = termPatterns.some((pattern) => pattern.test(both));
    const matched = hits(pending, chunk);
    const mark: MarkKind = hits(redlines, chunk).length ? "redline"
      : isTerm ? "term"
        : view.step === "final" || matched.length || isRecast(chunk) ? "style"
          : "polish";
    spans.push({ chunk, mark, opinions: matched });
  }
  // 正文没动、但未决红线指着的词句仍然要看得见：按原位置补成「未改动」的红线片段。
  // 这条红线指着的范围里已被别的片段盖住的部分跳过（红线片段顺便把意见并进去），没盖住的补上。
  const addRedline = (op: Opinion, from: number, to: number) => {
    const text = view.text.slice(from, to);
    const prevAt = Math.max(0, view.prevText.indexOf(text));
    spans.push({
      chunk: { kind: "equal", oldText: text, newText: text,
               prevStart: prevAt, prevEnd: prevAt + text.length, currStart: from, currEnd: to },
      mark: "redline", opinions: [op],
    });
  };
  for (const op of redlines) {
    if (!op.problem_span) continue;
    for (let at = view.text.indexOf(op.problem_span); at >= 0;
         at = view.text.indexOf(op.problem_span, at + 1)) {
      const end = at + op.problem_span.length;
      const covers = spans.filter((span) => at < span.chunk.currEnd && end > span.chunk.currStart)
        .sort((a, b) => a.chunk.currStart - b.chunk.currStart);
      let cursor = at;
      for (const span of covers) {
        if (span.mark === "redline" && !span.opinions.includes(op)) span.opinions.push(op);
        if (span.chunk.currStart > cursor) addRedline(op, cursor, span.chunk.currStart);
        cursor = Math.max(cursor, span.chunk.currEnd);
      }
      if (cursor < end) addRedline(op, cursor, end);
    }
  }
  return spans.sort((a, b) => a.chunk.currStart - b.chunk.currStart);
}

/** 改动处数与大致改动字数；未改动的红线片段不计入。 */
export function countChanges(spans: ChangeSpan[]): { count: number; chars: number } {
  let count = 0, chars = 0;
  for (const { chunk } of spans) {
    if (chunk.kind === "equal") continue;
    count += 1;
    chars += chunk.oldText.length + chunk.newText.length;
  }
  return { count, chars };
}
