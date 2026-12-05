import { beforeAll, describe, expect, it } from "vitest";
import { readSource } from "../test/readSource";

let css = "";

type Rgb = [number, number, number];

function blockOf(selector: string): string {
  const start = css.indexOf(selector + " {");
  expect(start, `theme.css 里找不到 ${selector}`).toBeGreaterThan(-1);
  let depth = 0;
  for (let index = css.indexOf("{", start); index < css.length; index += 1) {
    if (css[index] === "{") depth += 1;
    if (css[index] === "}" && (depth -= 1) === 0) return css.slice(start, index);
  }
  throw new Error(`${selector} 的大括号没有闭合`);
}

function variablesOf(block: string): Map<string, string> {
  const out = new Map<string, string>();
  for (const match of block.matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)) out.set(match[1], match[2].trim());
  return out;
}

let light: Map<string, string>, night: Map<string, string>;

beforeAll(async () => {
  css = await readSource("src/theme.css");
  light = variablesOf(blockOf(":root"));
  night = variablesOf(blockOf(':root[data-theme="night"]'));
});

function resolve(name: string, theme: Map<string, string>): string {
  const value = theme.get(name) ?? light.get(name);
  expect(value, `缺少变量 --${name}`).toBeTruthy();
  const reference = /^var\(--([\w-]+)\)$/.exec(value as string);
  return reference ? resolve(reference[1], theme) : (value as string).replace(/\s+/g, " ");
}

/** 颜色 → 线性亮度；半透明色先压在底色上再算（悬停微亮、描边都按实际看到的颜色算）。 */
function luminance(color: string, base?: Rgb): number {
  const hex = /^#([0-9a-f]{6})$/i.exec(color);
  const functional = /^rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:\s*[,/]\s*([\d.]+))?\s*\)$/.exec(color);
  let rgb: Rgb;
  if (hex) {
    rgb = [0, 2, 4].map((at) => parseInt(hex[1].slice(at, at + 2), 16)) as Rgb;
  } else if (functional) {
    const alpha = functional[4] === undefined ? 1 : Number(functional[4]);
    rgb = [1, 2, 3].map((at) => {
      const channel = Number(functional[at]);
      return base && alpha < 1 ? Math.round(channel * alpha + base[Number(at) - 1] * (1 - alpha)) : channel;
    }) as Rgb;
  } else {
    throw new Error(`无法解析颜色：${color}`);
  }
  const [r, g, b] = rgb.map((channel) => {
    const scaled = channel / 255;
    return scaled <= 0.03928 ? scaled / 12.92 : ((scaled + 0.055) / 1.055) ** 2.4;
  }) as Rgb;
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(fore: string, back: string, theme: Map<string, string>): number {
  const backRgb: Rgb = ((/^#([0-9a-f]{6})$/i.exec(back) as RegExpExecArray)[1].match(/../g) as string[])
    .map((pair) => parseInt(pair, 16)) as Rgb;
  const a = luminance(fore, backRgb), b = luminance(back);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

function ratio(fore: string, back: string, theme: Map<string, string>): number {
  return contrast(resolve(fore, theme), resolve(back, theme), theme);
}

const themes: [string, () => Map<string, string>][] = [["light", () => light], ["night", () => night]];

describe("step palette (theme.css)", () => {
  it("defines every step variable in both themes so nothing leaks across skins", async () => {
    const names = [...light.keys()].filter((name) => name.startsWith("step-"));
    expect(names.length).toBeGreaterThan(30);
    for (const name of names) {
      expect(night.has(name), `靛墨夜读缺少 --${name}`).toBe(true);
    }
    // 两套皮肤的主色必须真的不同，而不是复制粘贴了同一份。
    expect(resolve("step-polish", light)).not.toBe(resolve("step-polish", night));
    expect(resolve("step-style", light)).not.toBe(resolve("step-style", night));
    // 下划线语义色两两可区分。
    for (const [, themeOf] of themes) {
      const theme = themeOf();
      const marks = ["step-polish", "step-term", "step-style", "step-redline"].map((name) => resolve(name, theme));
      expect(new Set(marks).size).toBe(4);
    }
  });

  it.each(themes)("%s: four underline kinds stay visible on both plain and confirmed rows", (_name, themeOf) => {
    const theme = themeOf();
    for (const mark of ["step-polish", "step-term", "step-style", "step-redline", "step-anchor"]) {
      expect(ratio(mark, "surface", theme), `${mark} 对正文底色`).toBeGreaterThanOrEqual(3);
      expect(ratio(mark, "surface-muted", theme), `${mark} 对已确认行底色`).toBeGreaterThanOrEqual(3);
    }
  });

  it.each(themes)("%s: inline delete / insert blocks and tabs meet 4.5:1 for text", (_name, themeOf) => {
    const theme = themeOf();
    for (const [fore, back] of [
      ["step-del-text", "step-del-bg"],
      ["step-ins-text", "step-ins-bg"],
      ["step-ins-term-text", "step-ins-term-bg"],
      ["step-tab-active-text", "step-tab-active-bg"],
      ["step-tab-final-text", "step-tab-final-bg"],
      ["step-tab-final-tint-text", "step-tab-final-tint-bg"],
      ["step-segment-active-text", "step-segment-active-bg"],
      ["step-tab-text", "step-bar-bg"],
      ["step-tab-disabled-text", "step-bar-bg"],
      ["step-hint-text", "step-hint-bg"],
      ["step-card-text", "step-card-bg"],
      ["text", "step-popover-bg"],
    ]) {
      expect(ratio(fore, back, theme), `${fore} 对 ${back}`).toBeGreaterThanOrEqual(4.5);
    }
  });

  it.each(themes)("%s: hover is a faint tint, never a solid block", (_name, themeOf) => {
    const theme = themeOf();
    const raw = (theme.get("step-hover-bg") as string).match(/^rgba\(([\d.]+),\s*([\d.]+),\s*([\d.]+),\s*([\d.]+)\)$/);
    expect(raw).toBeTruthy();
    expect(Number(raw![4])).toBeGreaterThan(0);
    expect(Number(raw![4])).toBeLessThanOrEqual(0.15);
    // 叠在正文底色上之后仍然很淡：说明书给的两个取值浅色约 1.13 倍、夜读约 1.28 倍，
    // 都远低于任何一条下划线的 3 倍，悬停只是一层微亮而不是色块。
    const base = resolve("surface", theme);
    const tinted = luminance(resolve("step-hover-bg", theme),
      ((/^#([0-9a-f]{6})$/i.exec(base) as RegExpExecArray)[1].match(/../g) as string[])
        .map((pair) => parseInt(pair, 16)) as Rgb);
    const flat = luminance(base);
    expect((Math.max(tinted, flat) + 0.05) / (Math.min(tinted, flat) + 0.05)).toBeLessThan(1.35);
  });

  it("ships the styles for every class the step components use", () => {
    for (const selector of [
      ".step-bar", ".step-bar-left", ".step-tabs", ".step-tab", ".step-tab-final[aria-selected=\"true\"]",
      ".step-tab:disabled",
      ".step-segment", ".step-segment-btn", ".step-hint", ".step-hint-keys",
      '.step-mark[data-mark="polish"]', '.step-mark[data-mark="term"]', '.step-mark[data-mark="style"]',
      '.step-mark[data-mark="redline"]', ".step-anchor", ".step-del", ".step-ins", ".step-card",
      ".step-popover", ".step-view-diff",
    ]) {
      expect(css.includes(selector + " {") || css.includes(selector + ","), `缺少样式 ${selector}`).toBe(true);
    }
    // 线型各不相同：实线 / 虚线 / 点线 / 波浪。
    expect(css).toMatch(/\.step-mark\[data-mark="polish"\] \{[^}]*text-decoration-style: solid/);
    expect(css).toMatch(/\.step-mark\[data-mark="term"\] \{[^}]*text-decoration-style: dashed/);
    expect(css).toMatch(/\.step-mark\[data-mark="style"\] \{[^}]*text-decoration-style: dotted/);
    expect(css).toMatch(/\.step-mark\[data-mark="redline"\] \{[^}]*text-decoration-style: wavy/);
    expect(css).toMatch(/\.step-del \{[^}]*text-decoration: line-through/);
    expect(css).toMatch(/\.step-anchor::after \{[^}]*border-top: 5px solid var\(--step-anchor\)/);
    // 窄屏下控制条随双栏一起堆叠；减弱动效偏好下不做过渡与淡入。
    expect(css).toMatch(/@media \(max-width: 980px\)[\s\S]*\.step-bar \{ grid-template-columns: 1fr; \}/);
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\)[\s\S]*\.step-popover \{ animation: none; \}/);
  });
});
