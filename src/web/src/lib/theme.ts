import { useSyncExternalStore } from "react";

export type Theme = "light" | "night";

export const THEME_STORAGE_KEY = "workbench-theme";

let currentTheme: Theme = "light";
let composing = false;
let composingTarget: Element | null = null;
let pendingTheme: Theme | null = null;
let imeBound = false;
const listeners = new Set<() => void>();

export function parseTheme(raw: unknown): Theme {
  return raw === "night" ? "night" : "light";
}

export function readStoredTheme(): Theme {
  try {
    const raw = window.localStorage.getItem(THEME_STORAGE_KEY);
    return parseTheme(raw);
  } catch {
    return "light";
  }
}

export function writeStoredTheme(theme: Theme): boolean {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    return true;
  } catch {
    return false;
  }
}

export function applyThemeToDom(theme: Theme): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.setAttribute("data-theme", theme);
  const scheme = theme === "night" ? "dark" : "light";
  root.style.colorScheme = scheme;
  const meta = document.querySelector('meta[name="color-scheme"]');
  if (meta) meta.setAttribute("content", scheme);
}

function notify(): void {
  for (const listener of listeners) listener();
}

function commitTheme(theme: Theme): void {
  const next = parseTheme(theme);
  currentTheme = next;
  applyThemeToDom(next);
  writeStoredTheme(next);
  notify();
}

function finishComposition(): void {
  composing = false;
  composingTarget = null;
  if (pendingTheme !== null) {
    const next = pendingTheme;
    pendingTheme = null;
    commitTheme(next);
  }
}

function handleCompositionStart(event: Event): void {
  composing = true;
  composingTarget = event.target instanceof Element ? event.target : null;
}

function handleFocusOut(event: FocusEvent): void {
  if (!composing) return;
  if (!composingTarget) {
    finishComposition();
    return;
  }
  const target = event.target instanceof Node ? event.target : null;
  if (!composingTarget.isConnected || !target || target === composingTarget || composingTarget.contains(target)) {
    finishComposition();
  }
}

function isTargetStillActive(target: Element): boolean {
  if (!target.isConnected) return false;
  if (typeof document === "undefined") return false;
  const active = document.activeElement;
  if (!active || active === document.body || active === document.documentElement) {
    return false;
  }
  return active === target || target.contains(active) || active.contains(target);
}

function reconcileComposingState(): boolean {
  if (!composing) return false;
  if (composingTarget) {
    if (!isTargetStillActive(composingTarget)) {
      finishComposition();
      return false;
    }
    return true;
  }
  if (typeof document !== "undefined") {
    const active = document.activeElement;
    if (!active || active === document.body || active === document.documentElement) {
      finishComposition();
      return false;
    }
  }
  return true;
}

function handlePageShow(event: PageTransitionEvent): void {
  finishComposition();
  if (event.persisted) {
    applyThemeToDom(currentTheme);
    notify();
  }
}

export function ensureImeListeners(): void {
  if (imeBound || typeof document === "undefined") return;
  document.addEventListener("compositionstart", handleCompositionStart, true);
  document.addEventListener("compositionend", finishComposition, true);
  document.addEventListener("focusout", handleFocusOut, true);
  if (typeof window !== "undefined") {
    window.addEventListener("blur", finishComposition);
    window.addEventListener("popstate", finishComposition);
    window.addEventListener("pagehide", finishComposition);
    window.addEventListener("pageshow", handlePageShow);
  }
  imeBound = true;
}

export function initTheme(): Theme {
  ensureImeListeners();
  const stored = readStoredTheme();
  currentTheme = stored;
  composing = false;
  composingTarget = null;
  pendingTheme = null;
  applyThemeToDom(stored);
  notify();
  return stored;
}

export function getTheme(): Theme {
  return currentTheme;
}

export function isThemeComposing(): boolean {
  return reconcileComposingState();
}

export function setTheme(theme: Theme): void {
  ensureImeListeners();
  const next = parseTheme(theme);
  if (reconcileComposingState()) {
    pendingTheme = next;
    return;
  }
  pendingTheme = null;
  commitTheme(next);
}

export function toggleTheme(): void {
  ensureImeListeners();
  const stillComposing = reconcileComposingState();
  const base = stillComposing && pendingTheme !== null ? pendingTheme : currentTheme;
  setTheme(base === "night" ? "light" : "night");
}

export function subscribeTheme(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useTheme(): Theme {
  return useSyncExternalStore(subscribeTheme, getTheme, () => "light");
}

/** 仅供单元测试重置内部状态。 */
export function __resetThemeForTest(): void {
  composing = false;
  composingTarget = null;
  pendingTheme = null;
  currentTheme = "light";
  if (typeof document !== "undefined") {
    applyThemeToDom("light");
  }
  notify();
}
