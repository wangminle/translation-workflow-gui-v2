import { Fragment, useRef, type KeyboardEvent } from "react";
import type { UnitWorkspace } from "../../api/types";
import { Tip } from "../../components/ui";
import { fill, useT } from "../../i18n";
import { STEP_ORDER, prevStepOf, unitHasStep, type PreviewStep, type ReviewViewMode } from "../../lib/stepDiff";

export interface StepHeaderBarProps {
  /** 实际展示的步骤：所选步骤在本单元没有产物时已回退到审阅成品。 */
  step: PreviewStep;
  mode: ReviewViewMode;
  unit?: Pick<UnitWorkspace, "blocks" | "available_steps">;
  /** 审阅成品此刻能否编辑（非只读工作区）。 */
  writable: boolean;
  onSelectStep: (step: PreviewStep) => void;
  onSwitchMode: (mode: ReviewViewMode) => void;
}

/** 提示条里只写步骤序号，名称另起一格。 */
const SHORT = { step1: "Step 1", step2: "Step 2", step3: "Step 3", step4: "Step 4", final: "Step 4" } as const;

/** 提示条用哪句话：步骤、呈现模式、有没有上一步可比、能否编辑共同决定。 */
export function stepHintKey(step: PreviewStep, mode: ReviewViewMode, hasBase: boolean, writable: boolean): string {
  if (step === "final") {
    if (mode === "review") return "step.hint.finalReview";
    return writable ? "step.hint.finalWritable" : "step.hint.finalReadonly";
  }
  if (mode === "review") return hasBase ? "step.hint.review" : "step.hint.reviewNoBase";
  return hasBase ? "step.hint.clean" : "step.hint.cleanNoBase";
}

export function StepHeaderBar({ step, mode, unit, writable, onSelectStep, onSwitchMode }: StepHeaderBarProps) {
  const t = useT();
  const tabs = useRef<(HTMLElement | null)[]>([]);
  const available = (key: PreviewStep) => key === "final" || Boolean(unit && unitHasStep(unit, key));
  const previous = prevStepOf(step);
  const hasBase = step === "final" || Boolean(previous && previous !== "final" && available(previous));
  // 审阅修订那句话把名称另写在括号里，步骤处只留序号；无审阅那句直接写全名。
  const hint = fill(t(stepHintKey(step, mode, hasBase, writable)), {
    step: mode === "review" && step !== "final" ? SHORT[step] : t("step.tab." + step),
    prev: previous ? SHORT[previous] : "",
    prevName: previous ? t("step.name." + previous) : "",
    stepName: t("step.name." + step),
  });
  // 快捷键只画键帽，完整说明放在悬停提示里：写成一句话会把左边的对比关系挤成省略号。
  const keyHint = fill(t("step.hint.keys"), { stepKeys: "Alt+1–5", modeKey: "Alt+V" });

  const onKeyDown = (event: KeyboardEvent) => {
    const delta = event.key === "ArrowRight" ? 1 : event.key === "ArrowLeft" ? -1 : 0;
    if (!delta && event.key !== "Home" && event.key !== "End") return;
    event.preventDefault();
    event.stopPropagation();
    const enabled = STEP_ORDER.filter(available);
    if (!enabled.length) return;
    const at = enabled.indexOf(step);
    const next = event.key === "Home" ? enabled[0]
      : event.key === "End" ? enabled[enabled.length - 1]
        : enabled[(at + delta + enabled.length) % enabled.length] ?? enabled[0];
    onSelectStep(next);
    tabs.current[STEP_ORDER.indexOf(next)]?.focus();
  };

  return (
    <div className="step-bar scroll-thin" data-step={step} data-mode={mode} data-testid="step-bar">
      <div className="step-bar-left">{t("step.cnSource")}</div>
      <div className="step-bar-main">
        <div className="step-tabs" role="tablist" aria-label={t("step.a11y.tabs")} onKeyDown={onKeyDown}>
          {STEP_ORDER.map((key, index) => {
            const selected = key === step, ready = available(key);
            const tab = (
              <button
                key={key}
                type="button"
                role="tab"
                data-step={key}
                data-testid={"step-tab-" + key}
                ref={(element) => { tabs.current[index] = element; }}
                aria-selected={selected ? "true" : "false"}
                tabIndex={selected || !ready ? 0 : -1}
                disabled={!ready}
                // 对齐确认版原型：标签只写序号（审阅成品写全名），步骤全名放在无障碍名称与悬停提示里。
                aria-label={t("step.tab." + key)}
                title={t("step.tab." + key)}
                className={"step-tab" + (key === "final" ? " step-tab-final" : "")}
                onClick={() => { if (ready) onSelectStep(key); }}
              >
                {key === "final" ? t("step.tab.final") : SHORT[key]}
              </button>
            );
            return (
              <Fragment key={key}>
                {key === "final" ? <span className="step-tab-divider" aria-hidden="true" /> : null}
                {ready ? tab : (
                  // 禁用的按钮收不到悬停，外面包一层承接提示。
                  <Tip label={t("step.missing")}>
                    <span className="inline-flex" tabIndex={0}>
                      {tab}
                    </span>
                  </Tip>
                )}
              </Fragment>
            );
          })}
        </div>
        <div className="step-segment" role="group" aria-label={t("step.a11y.mode")}>
          {(["clean", "review"] as const).map((key) => (
            <button
              key={key}
              type="button"
              className="step-segment-btn"
              data-mode={key}
              data-active={mode === key ? "true" : "false"}
              data-testid={"step-mode-" + key}
              aria-pressed={mode === key ? "true" : "false"}
              onClick={() => onSwitchMode(key)}
            >
              {t("step.mode." + key)}
            </button>
          ))}
        </div>
        <div className="step-hint" data-testid="step-hint">
          <span className="step-hint-text" title={hint}>{hint}</span>
          <span className="step-hint-keys" title={keyHint} aria-label={keyHint}>
            <kbd>Alt+1–5</kbd>
            <kbd>Alt+V</kbd>
          </span>
        </div>
      </div>
    </div>
  );
}
