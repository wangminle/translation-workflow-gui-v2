import { describe, expect, it } from "vitest";
import { isEditorTarget, shouldSuspendShortcut } from "./keyboard";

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
