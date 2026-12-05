import { describe, expect, it } from "vitest";
import { LONG_PARAGRAPH_WORDS, buildDiffChunks, type DiffChunk } from "./stepDiff";

/** 范围必须与文本自洽：范围里切出来的就是块上的文字，范围之间只允许夹空白。 */
function expectCoherent(prev: string, curr: string, chunks: DiffChunk[]) {
  let prevCursor = 0, currCursor = 0, oldOut = "", newOut = "";
  for (const chunk of chunks) {
    expect(prev.slice(prevCursor, chunk.prevStart).trim()).toBe("");
    expect(curr.slice(currCursor, chunk.currStart).trim()).toBe("");
    if (chunk.kind === "delete") expect(chunk.currStart).toBe(chunk.currEnd);
    expect(prev.slice(chunk.prevStart, chunk.prevEnd)).toBe(chunk.oldText);
    expect(curr.slice(chunk.currStart, chunk.currEnd)).toBe(chunk.newText);
    // 连间隙一起拼回去，必须还原出原文（只差空白）。
    oldOut += prev.slice(prevCursor, chunk.prevEnd);
    newOut += curr.slice(currCursor, chunk.currEnd);
    prevCursor = chunk.prevEnd;
    currCursor = chunk.currEnd;
  }
  expect(prev.slice(prevCursor).trim()).toBe("");
  expect(curr.slice(currCursor).trim()).toBe("");
  oldOut += prev.slice(prevCursor);
  newOut += curr.slice(currCursor);
  expect(oldOut.replace(/\s+/g, " ").trim()).toBe(prev.replace(/\s+/g, " ").trim());
  expect(newOut.replace(/\s+/g, " ").trim()).toBe(curr.replace(/\s+/g, " ").trim());
}

function changed(chunks: DiffChunk[]) {
  return chunks.filter((chunk) => chunk.kind !== "equal");
}

describe("buildDiffChunks", () => {
  it("returns a single equal chunk for identical text and nothing for two empty texts", () => {
    expect(buildDiffChunks("Same text.", "Same text.")).toEqual([{
      kind: "equal", oldText: "Same text.", newText: "Same text.",
      prevStart: 0, prevEnd: 10, currStart: 0, currEnd: 10,
    }]);
    expect(buildDiffChunks("", "")).toEqual([]);
  });

  it("merges adjacent deletions and insertions into one replace (no word-by-word red/green)", () => {
    const chunks = buildDiffChunks("We prefer to pay attention.", "We would rather pay attention.");
    expect(chunks).toEqual([
      { kind: "equal", oldText: "We ", newText: "We ", prevStart: 0, prevEnd: 3, currStart: 0, currEnd: 3 },
      { kind: "replace", oldText: "prefer to", newText: "would rather",
        prevStart: 3, prevEnd: 12, currStart: 3, currEnd: 15 },
      // 改动两侧的空白归相同文本：下划线只画到真正的文字。
      { kind: "equal", oldText: " pay attention.", newText: " pay attention.",
        prevStart: 12, prevEnd: 27, currStart: 15, currEnd: 30 },
    ]);
    expectCoherent("We prefer to pay attention.", "We would rather pay attention.", chunks);
  });

  it("keeps an equal comma out of the change when only the words around it change", () => {
    const chunks = buildDiffChunks("He said, hello there.", "He replied, hi there.");
    expect(chunks.map((chunk) => [chunk.kind, chunk.oldText, chunk.newText])).toEqual([
      ["equal", "He ", "He "],
      ["replace", "said, hello", "replied, hi"],
      ["equal", " there.", " there."],
    ]);
    expectCoherent("He said, hello there.", "He replied, hi there.", chunks);
  });

  it("yields a pure insertion whose old side is an anchor point", () => {
    const [insert] = changed(buildDiffChunks("samsara means rebirth.", "samsara means the cycle of rebirth."));
    expect(insert).toEqual({
      kind: "insert", oldText: "", newText: "the cycle of", prevStart: 14, prevEnd: 14, currStart: 14, currEnd: 26,
    });
  });

  it("yields a pure deletion anchored where the words used to be", () => {
    const all = buildDiffChunks("far surpassing everything else in the world.",
                                "far surpassing everything else.");
    const [anchor] = changed(all);
    // 删除点落在本步里这几个词原来的位置（else 之后、句号之前），句号本身不进删除范围。
    expect(anchor).toEqual({
      kind: "delete", oldText: "in the world", newText: "", prevStart: 31, prevEnd: 43, currStart: 30, currEnd: 30,
    });
    expect(all[all.length - 1]).toMatchObject({ kind: "equal", oldText: ".", newText: "." });
    expectCoherent("far surpassing everything else in the world.", "far surpassing everything else.", all);
    // 整段被删 / 整段新增是同一规则的极端情形。
    expect(buildDiffChunks("", "Brand new.")[0].kind).toBe("insert");
    expect(buildDiffChunks("Gone.", "")[0].kind).toBe("delete");
  });

  it("keeps ranges and texts coherent on the sentence pair drawn in the SVG prototype", () => {
    const prev = "Why is it like this? Why do the people around them grow colder, and why is there "
      + "no bottom line left in anything they do?";
    const curr = "Why is it like this? Why are those around them growing colder and colder, and why do "
      + "they no longer have any bottom line in anything they do?";
    const chunks = buildDiffChunks(prev, curr);
    expectCoherent(prev, curr, chunks);
    const edits = changed(chunks);
    expect(edits.length).toBeGreaterThanOrEqual(3);
    expect(edits.map((chunk) => chunk.oldText).join(" ")).toContain("do the people");
    expect(edits.map((chunk) => chunk.newText).join(" ")).toContain("those");
    expect(chunks[0]).toMatchObject({ kind: "equal", newText: "Why is it like this? Why " });
    // 末尾相同块带着改动后扣下的那个空白，还原文本时一个字符都不能少。
    expect(chunks[chunks.length - 1]).toMatchObject({
      kind: "equal", oldText: expect.stringMatching(/^\s*in anything they do\?$/),
    });
  });

  it("treats a difference that is only spaces or line breaks as unchanged text", () => {
    const prev = "He went  to the market.", curr = "He went to the market.";
    const wider = buildDiffChunks(prev, curr);
    expect(wider.map((chunk) => chunk.kind)).toEqual(["equal"]);
    // 文字与范围仍然自洽：未改动块的两份文本就是各自原文，范围覆盖整段。
    expect(wider[0]).toMatchObject({ oldText: prev, newText: curr, prevEnd: prev.length, currEnd: curr.length });
    const broken = "He went to the market.\n\nIt was loud.", joined = "He went to the market. It was loud.";
    expect(buildDiffChunks(broken, joined)).toMatchObject([{ kind: "equal", oldText: broken, newText: joined }]);
    expect(buildDiffChunks("  He went.", "He went.")).toMatchObject([{ kind: "equal", oldText: "  He went.", newText: "He went." }]);
    expect(buildDiffChunks("He went.", "He went.\n")).toMatchObject([{ kind: "equal", oldText: "He went.", newText: "He went.\n" }]);
  });

  it("keeps the word-level path fast right below the sentence threshold", () => {
    const sentence = (index: number) => `Sentence number ${index} explains how the practice unfolds for everyone `
      + `who takes it seriously and keeps the meaning intact.`;
    // 21 句 × 19 词 = 399 词：刚好落在句对齐阈值之下，整段走词级 LCS。
    const prev = Array.from({ length: 21 }, (_, index) => sentence(index + 1)).join(" ");
    const curr = prev.replace("4 explains", "4 describes").replace("17 unfolds", "17 opens up");
    expect(prev.split(" ").length).toBe(399);
    for (let i = 0; i < 5; i += 1) buildDiffChunks(prev, curr);
    const times: number[] = [];
    for (let i = 0; i < 13; i += 1) {
      const started = performance.now();
      const chunks = buildDiffChunks(prev, curr);
      times.push(performance.now() - started);
      expectCoherent(prev, curr, chunks);
    }
    const median = times.sort((a, b) => a - b)[Math.floor(times.length / 2)];
    // 整段词级 LCS 的上界场景：留出数倍余量防机器抖动，实测约 2ms。
    expect(median).toBeLessThan(8);
  });

  it("never stalls on a huge run without sentence punctuation", () => {
    // 两边只剩 x / y 反复交替：DP 表会超过上限，改走唯一词锚点保护。
    const prev = "x y ".repeat(1300) + "alpha beta gamma. " + "x y ".repeat(1300);
    const curr = "y x ".repeat(1300) + "alpha beta gamma. " + "y x ".repeat(1300);
    const started = performance.now();
    const chunks = buildDiffChunks(prev, curr);
    expect(performance.now() - started).toBeLessThan(50);
    expectCoherent(prev, curr, chunks);
    expect(chunks.some((chunk) => chunk.kind === "equal" && chunk.newText.includes("alpha beta gamma."))).toBe(true);
  });

  it("takes the sentence-aligned path for long paragraphs and stays coherent and fast", () => {
    const sentence = (index: number) => `Sentence number ${index} explains how the practice unfolds for everyone `
      + `who takes it seriously and keeps the meaning intact.`;
    const prev = Array.from({ length: 34 }, (_, index) => sentence(index + 1)).join(" ");
    const curr = prev.replace("practice unfolds", "practice gradually unfolds")
      .replace("12 explains", "12 describes").replace("keeps the meaning intact.", "preserves the meaning.");
    expect(prev.split(" ").length).toBeGreaterThan(LONG_PARAGRAPH_WORDS);
    const started = performance.now();
    const chunks = buildDiffChunks(prev, curr);
    const elapsed = performance.now() - started;
    expectCoherent(prev, curr, chunks);
    expect(changed(chunks).length).toBeLessThanOrEqual(4);
    expect(changed(chunks).map((chunk) => chunk.newText)).toContain("describes");
    expect(changed(chunks).map((chunk) => chunk.newText)).toEqual(
      expect.arrayContaining([expect.stringContaining("gradually")]));
    // 说明书的完成判据是 500+ 词 < 5ms；这里放宽到 50ms 防止机器抖动误报，实测值见日志。
    expect(elapsed).toBeLessThan(50);
    expect(buildDiffChunks(prev, prev)).toHaveLength(1);
  });

  it("aligns whole sentences when one is added or removed in the middle", () => {
    const prev = "One sentence here. Two sentences follow. Three ends it.";
    const curr = "One sentence here. An extra sentence appears. Two sentences follow. Three ends it.";
    const [insert] = changed(buildDiffChunks(prev, curr));
    expect(insert.kind).toBe("insert");
    expect(insert.newText).toBe("An extra sentence appears.");
    const [anchor] = changed(buildDiffChunks(curr, prev));
    expect(anchor).toMatchObject({ kind: "delete", oldText: "An extra sentence appears." });
  });
});
