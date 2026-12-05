import { describe, expect, it } from "vitest";
import { isEditorTarget, shouldSuspendShortcut, stepShortcut } from "./keyboard";

describe("keyboard shortcut suspension", () => {
  it("suspends during IME composition", () => {
    expect(shouldSuspendShortcut({ isComposing: true, keyCode: 65, target: null })).toBe(true);
  });
  it("suspends the legacy IME keyCode 229", () => {
    expect(shouldSuspendShortcut({ isComposing: false, keyCode: 229, target: null })).toBe(true);
  });
  it("suspends inside inputs and CodeMirror", () => {
    const input = document.createElement("input");
    expect(shouldSuspendShortcut({ target: input, keyCode: 65 })).toBe(true);
    const editor = document.createElement("div");
    editor.className = "cm-editor";
    const inner = document.createElement("span");
    editor.appendChild(inner);
    expect(shouldSuspendShortcut({ target: inner, keyCode: 65 })).toBe(true);
  });
  it("allows single-key shortcuts on the page background", () => {
    const div = document.createElement("div");
    expect(shouldSuspendShortcut({ target: div, keyCode: 74 })).toBe(false);
  });
  it("distinguishes the editor from other inputs for Cmd+Enter", () => {
    const input = document.createElement("input");
    expect(isEditorTarget(input)).toBe(false);
    const editor = document.createElement("div");
    editor.className = "cm-editor";
    const child = document.createElement("div");
    editor.appendChild(child);
    expect(isEditorTarget(child)).toBe(true);
  });
});

describe("step shortcuts", () => {
  const keys = (overrides: Partial<Parameters<typeof stepShortcut>[0]>) => ({
    altKey: true, ctrlKey: false, metaKey: false, shiftKey: false, code: "", ...overrides,
  });

  it("maps Alt+1～5 to the five steps and Alt+V to the view mode by physical key code", () => {
    expect(stepShortcut(keys({ code: "Digit1" }))).toEqual({ kind: "step", step: "step1" });
    expect(stepShortcut(keys({ code: "Digit2" }))).toEqual({ kind: "step", step: "step2" });
    expect(stepShortcut(keys({ code: "Digit3" }))).toEqual({ kind: "step", step: "step3" });
    expect(stepShortcut(keys({ code: "Digit4" }))).toEqual({ kind: "step", step: "step4" });
    expect(stepShortcut(keys({ code: "Digit5" }))).toEqual({ kind: "step", step: "final" });
    expect(stepShortcut(keys({ code: "KeyV" }))).toEqual({ kind: "mode" });
  });

  it("ignores other keys, missing Alt, and extra modifiers", () => {
    expect(stepShortcut(keys({ code: "KeyP" }))).toBeNull();
    expect(stepShortcut(keys({ code: "Digit6" }))).toBeNull();
    expect(stepShortcut(keys({ code: "Digit3", altKey: false }))).toBeNull();
    expect(stepShortcut(keys({ code: "Digit3", ctrlKey: true }))).toBeNull();
    expect(stepShortcut(keys({ code: "Digit3", metaKey: true }))).toBeNull();
    expect(stepShortcut(keys({ code: "KeyV", shiftKey: true }))).toBeNull();
  });

  it("works inside the paragraph editor but not in ordinary inputs or while composing", () => {
    const editor = document.createElement("div");
    editor.className = "cm-editor";
    const content = document.createElement("div");
    content.setAttribute("contenteditable", "true");
    editor.appendChild(content);
    const input = document.createElement("input");
    document.body.append(editor, input);
    try {
      const press = (target: EventTarget | null, code: string, extra: object = {}) => stepShortcut(keys({ code, target, ...extra }));
      // 正文编辑器里：改稿途中一键看差异。
      expect(press(content, "KeyV")).toEqual({ kind: "mode" });
      expect(press(editor, "Digit3")).toEqual({ kind: "step", step: "step3" });
      // 页面上其它位置同样可用。
      expect(press(document.body, "Digit5")).toEqual({ kind: "step", step: "final" });
      // 普通输入框 / 批注框：保留系统行为，不抢按键。
      expect(press(input, "KeyV")).toBeNull();
      expect(press(input, "Digit3")).toBeNull();
      const textarea = document.createElement("textarea");
      document.body.appendChild(textarea);
      expect(press(textarea, "Digit3")).toBeNull();
      // 组字期间：无论焦点在哪都不触发（isComposing 与旧式 keyCode 229 两种形态）。
      expect(press(content, "Digit3", { isComposing: true })).toBeNull();
      expect(press(content, "KeyV", { keyCode: 229 })).toBeNull();
      expect(press(document.body, "Digit3", { isComposing: true })).toBeNull();
      // 通用保护的口径不变：编辑器里的普通按键仍然不交给页面快捷键。
      expect(shouldSuspendShortcut({ isComposing: false, keyCode: 18, target: content })).toBe(true);
      expect(shouldSuspendShortcut({ isComposing: true, keyCode: 229, target: document.body })).toBe(true);
    } finally {
      editor.remove();
      input.remove();
    }
  });
});
