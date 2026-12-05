import * as Popover from "@radix-ui/react-popover";
import { X } from "lucide-react";
import { useMemo, useState } from "react";
import type { Block } from "../../api/types";
import { fill, useT } from "../../i18n";
import { sentenceNoAt, type ChangeSpan, type StepView } from "../../lib/stepDiff";

/** 双击选中的那处改动：数据 + 被双击的元素（浮层贴着它弹出）+ 它在正文里的位置。 */
export interface PopoverPick {
  span: ChangeSpan;
  element: HTMLElement;
  /** 页面重渲染会重新生成片段对象，选中的那一片段按位置来认，不然选中底色会丢。 */
  key: string;
}

const STEP_LABEL = { step1: "Step 1", step2: "Step 2", step3: "Step 3", step4: "Step 4" } as const;

export function StepDiffPopover({ pick, view, block, stepNotes, onClose, onSwitchReview }: {
  pick: PopoverPick;
  view: StepView;
  block: Block;
  /** 章节级说明原文：本段没有被点名时可以就地展开。 */
  stepNotes?: Record<string, string>;
  onClose: () => void;
  /** 有这个入口才显示「切到审阅修订」；已经在审阅修订里时不传。 */
  onSwitchReview?: () => void;
}) {
  const t = useT();
  const [notesOpen, setNotesOpen] = useState(false);
  const { span, element } = pick;
  const { chunk } = span;
  // Radix 的锚点只认引用：包一层指向被双击元素的对象，浮层就贴着它定位。
  const anchorRef = useMemo(() => ({ current: element }), [element]);
  // 审阅成品这一侧写「审阅成品」，不能沿用对比基准的 Step 4。
  const stepLabel = view.step === "final" ? t("step.tab.final") : STEP_LABEL[view.step];
  const previous = view.step === "final" ? "Step 4" : "Step " + (Number(view.step.slice(-1)) - 1);
  const unchanged = chunk.kind === "equal";
  const snapshot = view.snapshot;
  const notes = view.step === "step2" || view.step === "step3" ? snapshot?.notes ?? [] : [];
  const related = view.step === "step2" || view.step === "step3" ? snapshot?.related ?? [] : [];
  const chapter = view.step === "step2" || view.step === "step3" ? stepNotes?.[view.step] : undefined;
  const meta = block.id + " · " + fill(t("step.popover.sentence"), { no: sentenceNoAt(view.text, chunk.currStart) });

  return (
    <Popover.Root open onOpenChange={(open) => { if (!open) onClose(); }}>
      <Popover.Anchor virtualRef={anchorRef} />
      <Popover.Portal>
        <Popover.Content className="step-popover scroll-thin" sideOffset={8} collisionPadding={8}
          data-testid="step-popover"
          // 浮层走 Portal，点击仍会沿 React 组件树冒泡到所在行的 onActivate：在浮层里操作不该激活或切换段落。
          onClick={(event) => event.stopPropagation()}
          onCloseAutoFocus={(event) => {
            // 锚点是虚拟元素，Radix 找不到可回焦的目标：把焦点交还给被双击的片段。
            event.preventDefault();
            element.focus?.();
          }}>
          <div className="step-popover-head">
            <span className={"badge " + (span.mark === "redline" ? "badge-red" : span.mark === "term" ? "badge-teal"
              : span.mark === "style" ? "badge-amber" : span.mark === "polish" ? "badge-blue" : "badge-plain")}>
              {t("step.mark." + span.mark)}
            </span>
            <span className="step-popover-title">
              {unchanged ? t("step.popover.opinions")
                : fill(t("step.popover.title"), { prev: previous, step: stepLabel })}
            </span>
            <Popover.Close asChild>
              <button type="button" className="btn btn-ghost btn-sm step-popover-close"
                aria-label={t("step.popover.close")} data-testid="step-popover-close">
                <X size={14} />
              </button>
            </Popover.Close>
          </div>
          <div className="step-popover-meta">{meta}</div>

          {!unchanged ? (
            <div className="step-diff" data-testid="step-popover-diff">
              <span className="step-diff-label">{t("step.popover.prev")}</span>
              <span className="step-diff-text">
                {chunk.oldText ? <span className="step-del">{chunk.oldText}</span>
                  : <span className="step-card-empty">—</span>}
              </span>
              <span className="step-diff-label">{t("step.popover.curr")}</span>
              <span className="step-diff-text">
                {chunk.newText ? <span className="step-ins" data-term={span.mark === "term" ? "true" : "false"}>
                    {chunk.newText}
                  </span>
                  : <span className="step-card-empty">{t("step.popover.deleted")}</span>}
              </span>
            </div>
          ) : (
            <div className="step-diff" data-testid="step-popover-diff">
              <span className="step-diff-label">{t("step.popover.curr")}</span>
              <span className="step-diff-text">
                <span className="step-mark" data-mark="redline">{chunk.newText}</span>
              </span>
            </div>
          )}

          {span.opinions.length ? (
            <div className="step-popover-section" data-testid="step-popover-opinions">
              <div className="step-popover-section-title">{t("step.popover.opinions")}</div>
              <ul className="step-popover-list">
                {span.opinions.map((op) => (
                  <li key={op.id}>
                    {op.code ? <span className="font-mono text-[10px] text-[var(--text-muted)]">{op.code} </span> : null}
                    {op.reason || op.note || "—"}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {view.step === "step2" || view.step === "step3" ? (
            <div className="step-popover-section" data-testid="step-popover-notes">
              <div className="step-popover-section-title">{t("step.popover.notes")}</div>
              {notes.length || related.length ? (
                <>
                  {notes.length ? <ul className="step-popover-list">{notes.map((note, index) => <li key={"n" + index}>{note}</li>)}</ul> : null}
                  {related.length ? (
                    <>
                      <div className="mt-1 text-[10px] text-[var(--text-muted)]">{t("step.card.related")}</div>
                      <ul className="step-popover-list">{related.map((note, index) => <li key={"r" + index}>{note}</li>)}</ul>
                    </>
                  ) : null}
                </>
              ) : <div className="step-card-empty">{t("step.popover.noNotes")}</div>}
              {chapter ? (
                <>
                  <button type="button" className="step-card-link" data-testid="step-popover-chapter"
                    onClick={() => setNotesOpen((value) => !value)}>
                    {notesOpen ? t("step.popover.hideNotes") : t("step.popover.chapterNotes")}
                  </button>
                  {notesOpen ? <div className="step-card-body">{chapter}</div> : null}
                </>
              ) : <div className="mt-1 text-[10px] text-[var(--text-muted)]">{t("step.popover.noNotesAtAll")}</div>}
            </div>
          ) : null}

          {snapshot?.issues.length ? (
            <div className="step-popover-section" data-testid="step-popover-issues">
              <div className="step-popover-section-title">{t("step.issues")}</div>
              <ul className="step-popover-list">
                {snapshot.issues.map((issue, index) => (
                  <li key={issue.id || index}>
                    <span className="font-mono text-[10px] text-[var(--text-muted)]">{issue.level} </span>{issue.detail}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {snapshot ? (
            <div className="step-popover-meta">
              {t("step.source." + snapshot.source)}
              {snapshot.model ? " · " + snapshot.model : ""}
              {snapshot.output_version ? " · " + snapshot.output_version : ""}
            </div>
          ) : null}

          {onSwitchReview ? (
            <div className="step-popover-foot">
              <button type="button" className="step-card-link" style={{ marginLeft: 0 }}
                data-testid="step-popover-review" onClick={() => { onClose(); onSwitchReview(); }}>
                {t("step.popover.toReview")}
              </button>
            </div>
          ) : null}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
