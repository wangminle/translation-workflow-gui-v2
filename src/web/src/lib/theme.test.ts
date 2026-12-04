import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  THEME_STORAGE_KEY,
  __resetThemeForTest,
  getTheme,
  initTheme,
  isThemeComposing,
  parseTheme,
  setTheme,
  toggleTheme,
} from "./theme";

describe("theme", () => {
  beforeEach(() => {
    window.localStorage.clear();
    document.head.innerHTML = '<meta name="color-scheme" content="light" />';
    __resetThemeForTest();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("whitelists only light and night", () => {
    expect(parseTheme("light")).toBe("light");
    expect(parseTheme("night")).toBe("night");
    expect(parseTheme("dark")).toBe("light");
    expect(parseTheme("system")).toBe("light");
    expect(parseTheme("")).toBe("light");
    expect(parseTheme(null)).toBe("light");
    expect(parseTheme(undefined)).toBe("light");
    expect(parseTheme(123)).toBe("light");
  });

  it("initialises to light by default and syncs data-theme and color-scheme", () => {
    expect(initTheme()).toBe("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(document.documentElement.style.colorScheme).toBe("light");
    expect(document.querySelector('meta[name="color-scheme"]')?.getAttribute("content")).toBe("light");
  });

  it("restores valid stored preference on init and ignores invalid values", () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, "night");
    expect(initTheme()).toBe("night");
    expect(document.documentElement.getAttribute("data-theme")).toBe("night");
    expect(document.documentElement.style.colorScheme).toBe("dark");
    expect(document.querySelector('meta[name="color-scheme"]')?.getAttribute("content")).toBe("dark");

    window.localStorage.setItem(THEME_STORAGE_KEY, "legacy-dark");
    expect(initTheme()).toBe("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
  });

  it("falls back to light when storage read throws", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("SecurityError");
    });
    expect(initTheme()).toBe("light");
    expect(getTheme()).toBe("light");
  });

  it("persists to workbench-theme without touching workbench-ui", () => {
    window.localStorage.setItem("workbench-ui", JSON.stringify({ state: { lang: "zh" } }));
    initTheme();
    toggleTheme();
    expect(getTheme()).toBe("night");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("night");
    expect(window.localStorage.getItem("workbench-ui")).toBe(JSON.stringify({ state: { lang: "zh" } }));
  });

  it("still switches theme in current tab when storage write throws", () => {
    initTheme();
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    expect(() => setTheme("night")).not.toThrow();
    expect(getTheme()).toBe("night");
    expect(document.documentElement.getAttribute("data-theme")).toBe("night");
  });

  it("defers theme switch until compositionend during active IME input and applies the last choice", () => {
    initTheme();
    const input = document.createElement("input");
    document.body.appendChild(input);
    input.focus();

    input.dispatchEvent(new Event("compositionstart", { bubbles: true }));
    expect(isThemeComposing()).toBe(true);
    toggleTheme(); // light -> night (pending)
    expect(getTheme()).toBe("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();

    input.dispatchEvent(new Event("compositionend", { bubbles: true }));
    expect(isThemeComposing()).toBe(false);
    expect(getTheme()).toBe("night");
    expect(document.documentElement.getAttribute("data-theme")).toBe("night");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("night");

    // Multiple clicks during composition: applies the last selection on compositionend
    input.dispatchEvent(new Event("compositionstart", { bubbles: true }));
    toggleTheme(); // night -> light
    toggleTheme(); // light -> night
    toggleTheme(); // night -> light
    expect(getTheme()).toBe("night");
    input.dispatchEvent(new Event("compositionend", { bubbles: true }));
    expect(getTheme()).toBe("light");
    expect(document.documentElement.getAttribute("data-theme")).toBe("light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");

    input.remove();
  });

  it("BUG-139: recovers immediately when composing editor unmounts without compositionend", () => {
    initTheme();
    const editor = document.createElement("div");
    editor.setAttribute("contenteditable", "true");
    editor.tabIndex = 0;
    document.body.appendChild(editor);
    editor.focus();

    editor.dispatchEvent(new Event("compositionstart", { bubbles: true }));
    expect(isThemeComposing()).toBe(true);

    // Simulate SPA route change / virtual scroll unmounting editor with no compositionend
    editor.remove();
    expect(isThemeComposing()).toBe(false);

    toggleTheme();
    expect(getTheme()).toBe("night");
    expect(document.documentElement.getAttribute("data-theme")).toBe("night");
  });

  it("applies the pending theme when the composing editor unmounts without compositionend", () => {
    initTheme();
    const editor = document.createElement("div");
    editor.contentEditable = "true";
    editor.tabIndex = 0;
    document.body.appendChild(editor);
    editor.focus();
    editor.dispatchEvent(new Event("compositionstart", { bubbles: true }));

    toggleTheme();
    expect(getTheme()).toBe("light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBeNull();
    editor.remove();

    expect(isThemeComposing()).toBe(false);
    expect(getTheme()).toBe("night");
    expect(document.documentElement.getAttribute("data-theme")).toBe("night");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("night");
  });

  it("keeps the current tab theme when a BFCache page is restored", () => {
    initTheme();
    setTheme("night");
    window.localStorage.setItem(THEME_STORAGE_KEY, "light");
    const event = new Event("pageshow");
    Object.defineProperty(event, "persisted", { value: true });

    window.dispatchEvent(event);

    expect(getTheme()).toBe("night");
    expect(document.documentElement.getAttribute("data-theme")).toBe("night");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
  });

  it("BUG-139: resets composition on popstate, focusout, and window blur", () => {
    initTheme();
    const input = document.createElement("input");
    document.body.appendChild(input);
    input.focus();

    // popstate (browser back/forward while composing)
    input.dispatchEvent(new Event("compositionstart", { bubbles: true }));
    window.dispatchEvent(new PopStateEvent("popstate"));
    expect(isThemeComposing()).toBe(false);
    toggleTheme();
    expect(getTheme()).toBe("night");

    // focusout flushes pending choice
    input.focus();
    input.dispatchEvent(new Event("compositionstart", { bubbles: true }));
    toggleTheme();
    expect(getTheme()).toBe("night");
    input.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
    expect(isThemeComposing()).toBe(false);
    expect(getTheme()).toBe("light");

    // window blur flushes pending choice
    input.focus();
    input.dispatchEvent(new Event("compositionstart", { bubbles: true }));
    toggleTheme();
    expect(getTheme()).toBe("light");
    window.dispatchEvent(new Event("blur"));
    expect(isThemeComposing()).toBe(false);
    expect(getTheme()).toBe("night");

    input.remove();
  });
});
