import { describe, expect, it } from "vitest";
import { fill, translate } from "./i18n";
import { readSource } from "./test/readSource";

const samples = ["app.title", "workspace.confirm", "inspector.opinions", "wizard.start", "checkup.title"];

/** 直接读源码取出某个词典里的全部键，用来核对中英文案是否一一对应。 */
function keysOf(source: string, language: "zh" | "en"): string[] {
  const start = source.indexOf(language === "zh" ? "const zh" : "const en");
  const end = source.indexOf("\n};", start);
  const block = source.slice(start, end);
  return [...block.matchAll(/^\s*"([\w.]+)"\s*:/gm)].map((match) => match[1]);
}

describe("i18n", () => {
  it("has zh and en for every sampled key", () => {
    for (const key of samples) {
      expect(translate("zh", key)).not.toBe(key);
      expect(translate("en", key)).not.toBe(key);
    }
  });
  it("falls back to the key for unknown entries", () => {
    expect(translate("zh", "nope.key")).toBe("nope.key");
  });

  it("defines every step.* key in both zh and en with the same placeholders", async () => {
    const source = await readSource("src/i18n.ts");
    const zh = keysOf(source, "zh"), en = keysOf(source, "en");
    const stepZh = zh.filter((key) => key.startsWith("step.")), stepEn = en.filter((key) => key.startsWith("step."));
    expect(stepZh.length).toBeGreaterThan(60);
    expect([...stepZh].sort()).toEqual([...stepEn].sort());
    // 同一词条没有重复定义（重复的话后一条会悄悄覆盖前一条）。
    expect(new Set(zh).size).toBe(zh.length);
    expect(new Set(en).size).toBe(en.length);
    for (const key of stepZh) {
      const pattern = new RegExp(`"${key.replace(/\./g, "\\.")}":\\s*"([^"]*)"`, "g");
      const [zhText, enText] = [...source.matchAll(pattern)].map((match) => match[1]);
      expect(zhText, key).toBeTruthy();
      expect(enText, key).toBeTruthy();
      expect(enText, `${key} 的英文仍是中文`).not.toMatch(/[\u4e00-\u9fff]/);
      expect(zhText.match(/\{\w+\}/g) ?? [], `${key} 的占位符`).toEqual(enText.match(/\{\w+\}/g) ?? []);
    }
  });

  it("names the five steps and both view modes without falling back to raw keys", () => {
    for (const key of ["step.tab.step1", "step.tab.step2", "step.tab.step3", "step.tab.step4", "step.tab.final",
      "step.mode.clean", "step.mode.review", "step.missing", "step.noBase", "step.viewDiff"]) {
      expect(translate("zh", key)).not.toBe(key);
      expect(translate("en", key)).not.toBe(key);
    }
    expect(translate("zh", "step.missing")).toBe("本批次未包含该步骤产物");
    expect(translate("zh", "step.noBase")).toBe("缺少上一步基准，仅显示本步原文");
  });

  it("fills placeholders and leaves unknown ones untouched", () => {
    expect(fill("修订比对：{prev}（{prevName}） → {step}", { prev: "Step 2", prevName: "复核", step: "Step 3" }))
      .toBe("修订比对：Step 2（复核） → Step 3");
    expect(fill("{count} 处", { count: 7 })).toBe("7 处");
    expect(fill("{a} {missing}", { a: "x" })).toBe("x {missing}");
  });
});
