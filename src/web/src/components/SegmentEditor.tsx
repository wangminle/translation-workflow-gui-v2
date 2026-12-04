import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { markdown } from "@codemirror/lang-markdown";
import { EditorState, StateEffect, StateField, Transaction } from "@codemirror/state";
import { Decoration, DecorationSet, EditorView, keymap } from "@codemirror/view";
import { useEffect, useRef } from "react";
import type { Marked } from "../lib/text";

const setMarks = StateEffect.define<Marked[]>();

function markDecorations(text: string, marks: Marked[], length: number): DecorationSet {
  const ranges = [];
  for (const mark of marks) {
    const from = Math.max(0, Math.min(length, mark.start));
    const to = Math.max(0, Math.min(length, mark.end));
    if (to <= from) continue;
    ranges.push(Decoration.mark({ class: mark.className }).range(from, to));
  }
  return Decoration.set(ranges, true);
}

const markField = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(value, tr) {
    for (const effect of tr.effects) {
      if (effect.is(setMarks)) {
        return markDecorations(tr.state.doc.toString(), effect.value, tr.state.doc.length);
      }
    }
    if (tr.docChanged) {
      return value.map(tr.changes);
    }
    return value;
  },
  provide: (field) => EditorView.decorations.from(field),
});

const editorTheme = EditorView.theme({
  "&": { minHeight: "72px" },
  ".cm-scroller": { overflow: "visible" },
  ".cm-content": { caretColor: "var(--caret)" },
  "&.cm-focused": { outline: "none" },
});

export interface SegmentEditorProps {
  value: string;
  marks: Marked[];
  readOnly?: boolean;
  placeholder?: string;
  onChange: (value: string) => void;
  onFocus?: () => void;
  onBlur?: (value: string) => void;
  onReady?: (view: EditorView) => void;
}

export function SegmentEditor({
  value,
  marks,
  readOnly,
  placeholder,
  onChange,
  onFocus,
  onBlur,
  onReady,
}: SegmentEditorProps) {
  const host = useRef<HTMLDivElement | null>(null);
  const viewRef = useRef<EditorView | null>(null);
  const onChangeRef = useRef(onChange);
  const onFocusRef = useRef(onFocus);
  const onBlurRef = useRef(onBlur);
  onChangeRef.current = onChange;
  onFocusRef.current = onFocus;
  onBlurRef.current = onBlur;

  useEffect(() => {
    if (!host.current) return;
    (window as unknown as { __editorPerf?: number[] }).__editorPerf =
      (window as unknown as { __editorPerf?: number[] }).__editorPerf ?? [];
    const updateListener = EditorView.updateListener.of((update) => {
      if (update.docChanged) {
        const started = performance.now();
        onChangeRef.current(update.state.doc.toString());
        const bucket = (window as unknown as { __editorPerf?: number[] }).__editorPerf;
        if (bucket) {
          bucket.push(performance.now() - started);
          if (bucket.length > 2000) bucket.splice(0, bucket.length - 2000);
        }
      }
      if (update.focusChanged && update.view.hasFocus) {
        onFocusRef.current?.();
      }
    });
    const domHandlers = EditorView.domEventHandlers({
      blur: (event, view) => {
        onBlurRef.current?.(view.state.doc.toString());
        return false;
      },
    });
    const state = EditorState.create({
      doc: value,
      extensions: [
        history(),
        keymap.of([...defaultKeymap, ...historyKeymap]),
        markdown(),
        EditorView.lineWrapping,
        EditorView.editable.of(!readOnly),
        EditorState.readOnly.of(Boolean(readOnly)),
        editorTheme,
        markField,
        updateListener,
        domHandlers,
        EditorView.contentAttributes.of({
          "aria-label": "英文段落编辑器",
          "data-placeholder": placeholder ?? "",
          spellcheck: "true",
        }),
      ],
    });
    const view = new EditorView({ state, parent: host.current });
    viewRef.current = view;
    onReady?.(view);
    return () => {
      view.destroy();
      viewRef.current = null;
    };
    // 只在块切换（父组件用 key 控制）时重建实例
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    view.dispatch({ effects: setMarks.of(marks) });
  }, [marks]);

  useEffect(() => {
    const view = viewRef.current;
    if (!view) return;
    const current = view.state.doc.toString();
    if (current !== value && !view.hasFocus) {
      view.dispatch({
        changes: { from: 0, to: view.state.doc.length, insert: value },
        annotations: Transaction.addToHistory.of(false),
      });
    }
  }, [value]);

  return <div className="cm-host" ref={host} />;
}
