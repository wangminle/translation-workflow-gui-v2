import { ChevronDown, ChevronRight, GitCompare, MessageSquare, ShieldAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { Block, GlossaryHit, QCResponse } from "../../api/types";
import { Badge, Tip } from "../../components/ui";
import { SegmentEditor } from "../../components/SegmentEditor";
import { logMetric } from "../../lib/metrics";
import { stepView, type PreviewStep, type ReviewViewMode } from "../../lib/stepDiff";
import { openGuards, openRedlines, type Marked } from "../../lib/text";
import { useT } from "../../i18n";
import { StepRichPreview } from "./StepRichPreview";

export type SaveState = "idle" | "dirty" | "saving" | "saved" | "error";

const NO_OVERLAYS: Marked[] = [];

export interface BlockRowProps {
  block: Block;
  active: boolean;
  readonly: boolean;
  reading: boolean;
  expanded: boolean;
  sentenceOpen: boolean;
  text: string;
  dirty: boolean;
  saveState: SaveState;
  qc?: QCResponse;
  glossary: GlossaryHit[];
  /** 右侧英文栏正在展示的步骤与呈现模式（见 StepHeaderBar）。 */
  previewStep: PreviewStep;
  reviewViewMode: ReviewViewMode;
  /** 章节级的复核 / 易读性说明原文。 */
  stepNotes?: Record<string, string>;
  /** 审阅修订摘要卡是否展开。 */
  cardOpen: boolean;
  onToggleCard: () => void;
  onSwitchReview: () => void;
  onSwitchClean: () => void;
  onActivate: () => void;
  onToggleExpand: () => void;
  onToggleSentence: () => void;
  onChange: (text: string) => void;
  onBlur: () => void;
  onOpenGuard: () => void;
  onOpenOpinions: () => void;
  onOpenPdf: () => void;
}

function buildMarks(
  block: Block,
  glossary: GlossaryHit[],
  activeGroup: number | null,
  text: string,
  active: boolean,
): Marked[] {
  const marks: Marked[] = [];
  const sameAsDisk = text === block.en;
  if (sameAsDisk) {
    for (const [start, end] of block.en_spans) {
      marks.push({ start, end, className: "human-change" });
    }
    for (const op of block.opinions) {
      if (op.severity !== "redline" || !op.problem_span) continue;
      const idx = block.en.indexOf(op.problem_span);
      if (idx >= 0) {
        marks.push({ start: idx, end: idx + op.problem_span.length, className: "redline" });
      }
    }
    for (const hit of active ? glossary : []) {
      const options = hit.expected.split(/[;,，；]/).map((x) => x.trim()).filter(Boolean);
      for (const option of options) {
        let from = 0;
        while (option && from < text.length) {
          const idx = text.toLowerCase().indexOf(option.toLowerCase(), from);
          if (idx < 0) break;
          marks.push({
            start: idx, end: idx + option.length,
            className: hit.applied ? "term-applied" : "term-missing",
          });
          from = idx + option.length;
        }
      }
    }
  }
  if (activeGroup !== null && block.groups[activeGroup]?.en_text) {
    const group = block.groups[activeGroup];
    const idx = text.indexOf(group.en_text);
    if (idx >= 0) {
      marks.push({ start: idx, end: idx + group.en_text.length, className: "group-active" });
    }
  }
  return marks;
}

export function BlockRow(props: BlockRowProps) {
  const t = useT();
  const {
    block, active, readonly, reading, expanded, sentenceOpen, text, dirty,
    saveState, qc, glossary, previewStep, reviewViewMode, stepNotes, cardOpen, onToggleCard,
    onSwitchReview, onSwitchClean,
    onActivate, onToggleExpand, onToggleSentence, onChange, onBlur, onOpenGuard, onOpenOpinions, onOpenPdf,
  } = props;
  const [activeGroup, setActiveGroup] = useState<number | null>(null);
  // WBS 3.11：质检告警的「忽略 / 保留」是真人决策，决定结果即一条 qc.dismiss_rate 样本。
  const [qcDecisions, setQcDecisions] = useState<Record<string, "dismiss" | "keep">>({});
  useEffect(() => { setQcDecisions({}); }, [qc]);
  const decideQc = (key: string, finding: { code: string; rule: string },
                    choice: "dismiss" | "keep") => {
    setQcDecisions((current) => ({ ...current, [key]: choice }));
    // 忽略记 100、保留记 0：平均值就是「检出告警里被驳回的比例」。
    logMetric("qc.dismiss_rate", choice === "dismiss" ? 100 : 0, {
      block_id: block.id, code: finding.code, rule: finding.rule, decision: choice,
    });
  };
  const marks = useMemo(
    () => buildMarks(block, glossary, activeGroup, text, active),
    [block, glossary, activeGroup, text, active],
  );
  const redlines = openRedlines(block);
  const guards = openGuards(block);
  const blocking = redlines.length + guards.length > 0;

  // 只在「审阅成品 + 无审阅 + 激活段 + 可写 + 对照模式」进入编辑器；Step 1～4 与审阅修订一律只读。
  const view = useMemo(() => stepView(block, previewStep, text), [block, previewStep, text]);
  const showEditor = previewStep === "final" && reviewViewMode === "clean" && active && !readonly && !reading;
  // 可写的审阅成品里，非激活段的标记不响应单击激活：否则第一下点击就把段落换成编辑器，
  // 双击永远落不到标记上。段落其余位置照常单击激活。
  const guardMarks = previewStep === "final" && reviewViewMode === "clean" && !readonly && !active;

  if (block.confirmed && !active && !expanded) {
    const summary = (view.text || block.en).slice(0, 120);
    return (
      <div
        className="flex cursor-pointer items-center gap-2 border-b border-[var(--line)] bg-[var(--surface-muted)] px-4 py-1.5 text-[12px] text-[var(--text-secondary)] hover:bg-[var(--surface-hover)]"
        onClick={onActivate}
        data-confirmed="true"
      >
        <span className="text-[var(--success-text)]">✓</span>
        <span className="shrink-0 font-medium text-[var(--text)]">{block.id}</span>
        <span className="truncate">{summary}</span>
        <span className="ml-auto shrink-0 text-[10px]"><Badge tone="green">{t("workspace.checked")}</Badge></span>
      </div>
    );
  }

  return (
    <div
      className="block-row scroll-thin"
      data-active={active ? "true" : "false"}
      data-confirmed={block.confirmed ? "true" : "false"}
      onClick={onActivate}
      id={"block-" + block.id}
    >
      <div className="cn-col" data-reading={reading ? "true" : "false"}>
        <div className="block-meta">
          <span>{block.id}</span>
          {block.kind === "title" ? <Badge tone="plain">标题</Badge> : null}
          {block.align_status === "pending" ? (
            <Badge tone="amber" title={block.align_reason ?? ""}>{t("workspace.alignPending")}</Badge>
          ) : null}
          {block.origin_page ? <button className="underline decoration-dotted" title="打开原书页码"
              onClick={(event) => { event.stopPropagation(); onActivate(); onOpenPdf(); }}>
              p.{block.origin_page}
            </button> : null}
        </div>
        <div className="serif">{block.cn}</div>
        {block.groups.length && block.kind !== "title" ? (
          <div className="sentence-badges">
            {block.groups.map((group, index) => (
              <span
                key={index}
                className="sentence-badge"
                onMouseEnter={() => setActiveGroup(index)}
                onMouseLeave={() => setActiveGroup(null)}
                title={group.cn_text + " / " + group.en_text}
              >
                S{group.cn_ids.join(",")} ↔ E{group.en_ids.join(",")} · {group.ratio}
              </span>
            ))}
          </div>
        ) : null}
        {sentenceOpen ? (
          <table className="sentence-table">
            <thead>
              <tr>
                <th>中文句</th>
                <th>{t("workspace.step3")}</th>
                <th>{t("workspace.step4")}</th>
                <th>意见</th>
                <th>应用状态</th>
              </tr>
            </thead>
            <tbody>
              {block.groups.length ? block.groups.map((group, index) => {
                const opinions = block.opinions.filter(
                  (op) => op.sent_no != null && group.en_ids.includes(op.sent_no),
                );
                return (
                  <tr key={index}>
                    <td>{group.cn_text}</td>
                    <td className="serif">{group.step3_en_text || group.en_text || "—"}</td>
                    <td className="serif">
                      {group.en_ids
                        .map((index) => block.en_sentences[index - 1] ?? "")
                        .join(" ")
                        .trim() || "—"}
                    </td>
                    <td>{opinions.map((op) => op.code || op.reason).join("；") || "—"}</td>
                    <td>
                      {opinions.length
                        ? opinions.map((op) => op.apply_result).join("；")
                        : "—"}
                    </td>
                  </tr>
                );
              }) : (
                <tr><td colSpan={5}>{t("workspace.alignPending")}</td></tr>
              )}
            </tbody>
          </table>
        ) : null}
      </div>

      <div className="en-col" data-reading={reading ? "true" : "false"}>
        <div className="block-meta">
          {block.confirmed ? <Badge tone="green">{t("status.confirmed")}</Badge> : null}
          {block.parked ? <Badge tone="amber">{t("status.parked")}</Badge> : null}
          {dirty ? <Badge tone="amber">{t("workspace.pendingSave")}</Badge> : null}
          {block.has_draft ? <Badge tone="purple">{t("workspace.draft")}</Badge> : null}
          <span className="ml-auto flex items-center gap-2">
            {block.opinions.length ? (
              <button className="inline-flex items-center gap-1 text-[10px] text-[var(--text-muted)] hover:text-[var(--text)]"
                onClick={(event) => { event.stopPropagation(); onActivate(); onOpenOpinions(); }}>
                <MessageSquare size={11} /> {block.opinions.length}
              </button>
            ) : null}
            {guards.length ? (
              <button className="inline-flex items-center gap-1 text-[10px] text-[var(--ai-text)]"
                onClick={(event) => { event.stopPropagation(); onActivate(); onOpenGuard(); }}>
                <ShieldAlert size={11} /> {t("workspace.guard")}
              </button>
            ) : null}
            {active ? (
              <button className="text-[10px] text-[var(--text-muted)] hover:text-[var(--text)]" onClick={(event) => {
                event.stopPropagation(); onToggleSentence();
              }}>S</button>
            ) : null}
            {showEditor ? (
              // 编辑态里双击留给编辑器原生选词；要看与 Step 4 的差异走这个入口或 Alt+V。
              <button type="button" className="step-view-diff" data-testid="step-view-diff"
                title={t("step.viewDiff") + " · Alt+V"}
                onClick={(event) => { event.stopPropagation(); onSwitchReview(); }}>
                <GitCompare size={11} aria-hidden="true" /> {t("step.viewDiff")}
              </button>
            ) : null}
          </span>
        </div>

        {showEditor ? (
          <SegmentEditor
            key={block.id}
            value={text}
            marks={marks}
            onChange={onChange}
            onBlur={onBlur}
            placeholder="编辑英文…"
          />
        ) : (
          <StepRichPreview
            block={block}
            view={view}
            mode={reviewViewMode}
            glossary={glossary}
            stepNotes={stepNotes}
            // 旧标记按审阅成品的字位计算，只在那一步里叠加，且只落在没有改动的文字上。
            overlays={previewStep === "final" ? marks : NO_OVERLAYS}
            guardMarks={guardMarks}
            cardOpen={cardOpen}
            onToggleCard={onToggleCard}
            onOpenOpinions={onOpenOpinions}
            onSwitchReview={onSwitchReview}
            onSwitchClean={onSwitchClean}
          />
        )}

        {active && qc && (qc.error_count > 0 || qc.warn_count > 0) ? (
          <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10px]">
            {qc.error_count ? <Badge tone="red">错误 {qc.error_count}</Badge> : null}
            {qc.warn_count ? <Badge tone="amber">警告 {qc.warn_count}</Badge> : null}
            {qc.findings.slice(0, 4).map((finding, index) => {
              const key = finding.code + ":" + (finding.span?.join("-") ?? "");
              const decision = qcDecisions[key];
              return (
                <span key={index} className="inline-flex items-center gap-1 text-[var(--text-secondary)]"
                  title={finding.suggestion}>
                  <span>{finding.code} {finding.message}</span>
                  {decision ? (
                    <Badge tone={decision === "dismiss" ? "amber" : "green"}>
                      {decision === "dismiss" ? t("qc.dismissed") : t("qc.kept")}
                    </Badge>
                  ) : (
                    <>
                      <button className="underline decoration-dotted"
                        onClick={(event) => {
                          event.stopPropagation();
                          decideQc(key, finding, "dismiss");
                        }}>{t("qc.dismiss")}</button>
                      <button className="underline decoration-dotted"
                        onClick={(event) => {
                          event.stopPropagation();
                          decideQc(key, finding, "keep");
                        }}>{t("qc.keep")}</button>
                    </>
                  )}
                </span>
              );
            })}
          </div>
        ) : null}

        {block.stale_reasons.length ? (
          <div className="mt-1.5 text-[10px] text-[var(--text-muted)]">
            {block.stale_reasons.join("；")}
          </div>
        ) : null}

        {active && (block.confirmed || block.has_draft) ? (
          <div className="mt-1.5 flex items-center gap-2 text-[10px] text-[var(--text-muted)]">
            <span>{saveState === "saving" ? t("workspace.saving") : saveState === "saved" ? t("workspace.saved") : null}</span>
            {block.confirmed && !block.has_draft ? (
              <button className="inline-flex items-center gap-0.5" onClick={(event) => {
                event.stopPropagation(); onToggleExpand();
              }}>
                <ChevronDown size={10} /> {t("workspace.checked")}
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className="row-gutter">
        {block.parked ? <span className="status-dot dot-amber" title={t("status.parked")} /> : null}
        {blocking ? <span className="status-dot dot-red" title={t("workspace.blockedHint")} /> : null}
        {block.confirmed ? <span className="status-dot dot-green" title={t("status.confirmed")} /> : null}
        {!block.parked && !blocking && !block.confirmed ? <span className="status-dot dot-gray" title={t("status.pending")} /> : null}
      </div>
    </div>
  );
}
