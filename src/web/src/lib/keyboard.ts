import type { PreviewStep } from "./stepDiff";

export function isTypingTarget(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null;
  if (!element) return false;
  if (typeof element.closest !== "function") return false;
  return Boolean(element.closest("input, textarea, select, [contenteditable='true'], .cm-editor"));
}

export function isEditorTarget(target: EventTarget | null): boolean {
  const element = target as HTMLElement | null;
  if (!element || typeof element.closest !== "function") return false;
  return Boolean(element.closest(".cm-editor"));
}

export interface ShortcutEventLike {
  isComposing?: boolean;
  keyCode?: number;
  target: EventTarget | null;
}

export function shouldSuspendShortcut(event: ShortcutEventLike): boolean {
  return Boolean(event.isComposing || event.keyCode === 229 || isTypingTarget(event.target));
}

export type StepShortcut = { kind: "step"; step: PreviewStep } | { kind: "mode" };

// 物理键码 → 五档步骤。不用 event.key：macOS 上 Option+数字会打出特殊字符。
const STEP_CODES: Record<string, PreviewStep> = {
  Digit1: "step1", Digit2: "step2", Digit3: "step3", Digit4: "step4", Digit5: "final",
};

/**
 * Alt+1～5 选步骤、Alt+V 切换呈现模式；不是步骤快捷键时返回 null。
 *
 * 组字期间一律不触发。普通输入框与批注框里保留系统行为（macOS 上 Option+V 会打出 √），
 * 只有正文编辑器例外：改稿途中一键看差异是这个功能的本意。
 */
export function stepShortcut(event: {
  altKey: boolean; ctrlKey: boolean; metaKey: boolean; shiftKey: boolean; code: string;
  isComposing?: boolean; keyCode?: number; target?: EventTarget | null;
}): StepShortcut | null {
  if (event.isComposing || event.keyCode === 229) return null;
  if (isTypingTarget(event.target ?? null) && !isEditorTarget(event.target ?? null)) return null;
  if (!event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return null;
  if (STEP_CODES[event.code]) return { kind: "step", step: STEP_CODES[event.code] };
  return event.code === "KeyV" ? { kind: "mode" } : null;
}
