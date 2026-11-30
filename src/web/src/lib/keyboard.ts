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
