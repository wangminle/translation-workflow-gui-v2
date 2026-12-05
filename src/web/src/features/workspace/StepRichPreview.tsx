import { ChevronDown, ChevronRight } from "lucide-react";
import { useEffect, useMemo, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import type { Block, GlossaryHit } from "../../api/types";
import { Button } from "../../components/ui";
import { fill, useT } from "../../i18n";
import type { Marked } from "../../lib/text";
import {
  blockHasStep, buildDiffChunks, classifyChunks, countChanges, isOpenOpinion,
  type ChangeSpan, type DiffChunk, type ReviewViewMode, type StepView,
} from "../../lib/stepDiff";
import { StepDiffPopover, type PopoverPick } from "./StepDiffPopover";

export interface StepRichPreviewProps {
  block: Block;
  view: StepView;
  mode: ReviewViewMode;
  glossary?: GlossaryHit[];
  /** 章节级说明原文，摘要卡与浮层按需展开。 */
  stepNotes?: Record<string, string>;
  /** 句组高亮、术语标记这类旧标记；只落在没有改动的文字上（句组高亮例外，改动片段也带上）。 */
  overlays?: Marked[];
  /** 审阅成品 + 无审阅 + 可写时的非激活段：点标记不激活段落，留给双击弹层。 */
  guardMarks?: boolean;
  cardOpen?: boolean;
  onToggleCard?: () => void;
  onOpenOpinions?: () => void;
  onSwitchReview?: () => void;
  onSwitchClean?: () => void;
}

/** 正文里一段带范围的标记（下划线片段 / 新文）。 */
interface RenderRange { start: number; end: number; role: "mark" | "ins"; span: ChangeSpan }
/** 插在某个位置、本身不占正文字位的标记（删除锚点 / 旧文）。 */
interface RenderMarker { at: number; role: "anchor" | "del"; span: ChangeSpan; text: string }
type Item =
  | { kind: "text"; text: string; className?: string }
  | { kind: "range"; range: RenderRange; text: string; overlay?: string }
  | { kind: "marker"; marker: RenderMarker; text: string };

/**
 * 把正文切成渲染用的最小片段并合并相邻同类项。
 * 拼回去必须与原文一字不差：标记各成一段，其余文字按旧标记的边界再切。
 */
function layoutItems(text: string, ranges: RenderRange[], markers: RenderMarker[], overlays: Marked[]): Item[] {
  const edges = new Set<number>([0, text.length]);
  const kept: RenderRange[] = [];
  const byStart = (a: RenderRange, b: RenderRange) => a.start - b.start;
  const take = (range: RenderRange) => {
    kept.push(range);
    edges.add(range.start);
    edges.add(range.end);
  };
  // 行内 Diff 的新文先占位；「未改动的红线」这类附加标记只能用剩下不重叠的部分，
  // 与新文或彼此重叠时被切成几段而不是整段丢掉（红线问题不会因为旁边改过一个词就消失）。
  for (const range of ranges.filter((item) => item.role === "ins").sort(byStart)) {
    const last = kept[kept.length - 1];
    if (range.end <= range.start || (last && range.start < last.end)) continue;
    take(range);
  }
  for (const mark of ranges.filter((item) => item.role === "mark").sort(byStart)) {
    let from = mark.start;
    for (const used of kept) {
      if (used.end <= from || mark.end <= from) continue;
      if (used.start >= mark.end) break;
      if (used.start > from) take({ ...mark, start: from, end: used.start });
      from = Math.max(from, used.end);
    }
    if (from < mark.end) take({ ...mark, start: from });
  }
  // 句组高亮盖到的改动片段整个带上句组底色：按小片段逐段判断会把它从句组边界处切成两半。
  const grouped = new Set(kept.filter((range) => range.role === "mark"
    && overlays.some((mark) => mark.className === "group-active" && mark.start < range.end && range.start < mark.end)));
  const clamp = (value: number) => Math.max(0, Math.min(text.length, value));
  for (const mark of overlays) {
    if (mark.end <= mark.start) continue;
    edges.add(clamp(mark.start));
    edges.add(clamp(mark.end));
  }
  // 落在某段范围正中的标记点不单独画，免得把一段拆散。
  const pending = markers
    .filter((marker) => !kept.some((range) => range.start < marker.at && marker.at < range.end))
    .sort((a, b) => a.at - b.at);
  // 标记点的位置也要成为切分边界，它才会落在正确的字之前（比如删掉的词在句号前面）。
  for (const marker of pending) edges.add(marker.at);
  const items: Item[] = [];
  let next = 0;
  const flushMarkers = (position: number) => {
    while (next < pending.length && pending[next].at <= position) {
      items.push({ kind: "marker", marker: pending[next], text: pending[next].text });
      next += 1;
    }
  };
  const sorted = [...edges].sort((a, b) => a - b);
  for (let index = 0; index + 1 < sorted.length; index += 1) {
    const start = sorted[index], end = sorted[index + 1];
    flushMarkers(start);
    // 同一段文字可能同时落在多个旧标记里（句组高亮叠在人工改稿上）：类名全部叠加，而不是只取第一个。
    const covers = overlays.filter((mark) => mark.start <= start && end <= mark.end);
    const range = kept.find((item) => item.start <= start && end <= item.end);
    if (range) {
      // 改动片段保留下划线；其余旧标记仍只落在没改动的文字上。
      items.push({ kind: "range", range, text: text.slice(start, end),
        overlay: grouped.has(range) ? "group-active" : undefined });
      continue;
    }
    items.push({
      kind: "text", text: text.slice(start, end),
      className: [...new Set(covers.map((mark) => mark.className))].join(" ") || undefined,
    });
  }
  flushMarkers(text.length);
  const merged: Item[] = [];
  for (const item of items) {
    const last = merged[merged.length - 1];
    if (last?.kind === "text" && item.kind === "text" && last.className === item.className) last.text += item.text;
    else if (last?.kind === "range" && item.kind === "range" && last.range === item.range
             && last.overlay === item.overlay) last.text += item.text;
    else merged.push({ ...item });
  }
  return merged;
}

// 空数组的固定引用：作为默认值时不会每次渲染都换一个新数组，白算一遍排版。
const NO_OVERLAYS: Marked[] = [];

const spanKey = (span: ChangeSpan) => span.mark + ":" + span.chunk.currStart + ":" + span.chunk.currEnd;

const markTitle = (t: (key: string) => string, span: ChangeSpan) => span.mark === "delete-anchor"
  ? fill(t("step.anchor.title"), { text: span.chunk.oldText })
  : t("step.mark." + span.mark) + " · " + t("step.markHint." + span.mark);

export function StepRichPreview({
  block, view, mode, glossary = [], stepNotes, overlays = NO_OVERLAYS, guardMarks = false,
  cardOpen = false, onToggleCard, onOpenOpinions, onSwitchReview, onSwitchClean,
}: StepRichPreviewProps) {
  const t = useT();
  const chunks = useMemo<DiffChunk[]>(
    () => (view.hasBase ? buildDiffChunks(view.prevText, view.text) : []),
    [view.hasBase, view.prevText, view.text]);
  const spans = useMemo<ChangeSpan[]>(
    () => classifyChunks(block, view, chunks, glossary), [block, view, chunks, glossary]);
  const [pick, setPick] = useState<PopoverPick | null>(null);
  // 换了步骤、模式或正文，浮层指着的那处改动已经不在了。
  useEffect(() => { setPick(null); }, [view.step, mode, view.text, view.prevText]);
  // 正文一滚就关：浮层贴着文字定位，滚走以后再留着会指错地方。
  // 只认片段真的离开了原位：虚拟列表为了抵消行高变化（摘要卡展开、质检结果晚到）做的微调滚动不算，
  // 否则双击之后浮层会自己关掉。
  useEffect(() => {
    if (!pick) return;
    const element = pick.element;
    const origin = element.getBoundingClientRect().top;
    const onScroll = (event: Event) => {
      const target = event.target as Element | null;
      if (target && typeof target.closest === "function" && target.closest(".step-popover")) return;
      if (Math.abs(element.getBoundingClientRect().top - origin) > 2) setPick(null);
    };
    window.addEventListener("scroll", onScroll, true);
    return () => window.removeEventListener("scroll", onScroll, true);
  }, [pick]);

  const text = view.text;
  const items = useMemo<Item[]>(() => {
    const ranges: RenderRange[] = [], markers: RenderMarker[] = [];
    if (mode === "clean") {
      for (const span of spans) {
        if (span.chunk.kind === "delete") markers.push({ at: span.chunk.currStart, role: "anchor", span, text: "" });
        else ranges.push({ start: span.chunk.currStart, end: span.chunk.currEnd, role: "mark", span });
      }
    } else {
      for (const chunk of chunks) {
        const span = spans.find((item) => item.chunk === chunk);
        if (!span) continue;
        if (chunk.oldText) markers.push({ at: chunk.currStart, role: "del", span, text: chunk.oldText });
        if (chunk.newText) ranges.push({ start: chunk.currStart, end: chunk.currEnd, role: "ins", span });
      }
      // 正文没动的未决红线在行内 Diff 里同样要看得见。
      for (const span of spans) {
        if (span.chunk.kind === "equal") {
          ranges.push({ start: span.chunk.currStart, end: span.chunk.currEnd, role: "mark", span });
        }
      }
    }
    return layoutItems(text, ranges, markers, overlays);
  }, [text, spans, chunks, mode, overlays]);

  const openWith = (span: ChangeSpan, element: HTMLElement) =>
    setPick({ span, element, key: spanKey(span) });
  // 编辑态之外的审阅成品：点标记不激活段落，否则单击就会把它换成编辑器，双击永远到不了。
  const onClick = (event: MouseEvent) => { if (guardMarks) event.stopPropagation(); };
  const onDoubleClick = (span: ChangeSpan) => (event: MouseEvent<HTMLElement>) => {
    event.stopPropagation();
    openWith(span, event.currentTarget);
  };
  const onKeyDown = (span: ChangeSpan) => (event: KeyboardEvent<HTMLElement>) => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    event.stopPropagation();
    openWith(span, event.currentTarget);
  };
  // 下划线片段与删除锚点共用的可交互属性：双击或回车 / 空格打开浮层。
  const interactive = (span: ChangeSpan) => ({
    role: "button" as const, tabIndex: 0, onClick, onKeyDown: onKeyDown(span), onDoubleClick: onDoubleClick(span),
    "data-selected": pick?.key === spanKey(span) ? "true" : "false",
  });

  const nodes = items.map((item, index): ReactNode => {
    if (item.kind === "marker") {
      const { span } = item.marker;
      if (item.marker.role === "del") {
        return <del key={index} className="step-del" data-testid="step-del">{item.text}</del>;
      }
      return (
        <span key={index} {...interactive(span)} className="step-anchor" draggable={false}
          data-testid="step-anchor"
          title={markTitle(t, span)} aria-label={markTitle(t, span)} />
      );
    }
    if (item.kind === "range") {
      const { span, role } = item.range;
      if (role === "ins") {
        return (
          <ins key={index} className="step-ins" data-testid="step-ins"
            data-term={span.mark === "term" ? "true" : "false"}>{item.text}</ins>
        );
      }
      return (
        <span key={index} {...interactive(span)} className={"step-mark" + (item.overlay ? " " + item.overlay : "")}
          data-mark={span.mark} data-testid="step-mark" title={markTitle(t, span)}>{item.text}</span>
      );
    }
    return item.className
      ? <span key={index} className={item.className} data-testid="step-overlay">{item.text}</span>
      : item.text;
  });

  const showCard = mode === "review" && blockHasStep(block, view.step);
  return (
    <div data-testid="step-rich-preview" data-mode={mode} data-step={view.step}>
      {!blockHasStep(block, view.step) ? (
        <div className="serif step-card-empty">{t("step.missing")}</div>
      ) : (
        <>
          {view.hasBase ? null : (
            <div className="mb-1 text-[10px] text-[var(--text-muted)]" data-testid="step-no-base">{t("step.noBase")}</div>
          )}
          <div className="serif whitespace-pre-wrap step-preview">{nodes}</div>
        </>
      )}
      {showCard ? (
        <SummaryCard block={block} view={view} spans={spans} stepNotes={stepNotes} open={cardOpen}
          onToggle={onToggleCard} onOpenOpinions={onOpenOpinions} onSwitchClean={onSwitchClean} />
      ) : null}
      {pick ? (
        // 按选中片段重建：换一处改动时，上一处展开过的整章说明不留在新浮层里。
        <StepDiffPopover key={pick.key} pick={pick} view={view} block={block} stepNotes={stepNotes}
          onClose={() => setPick(null)}
          onSwitchReview={mode === "clean" && onSwitchReview
            ? () => { setPick(null); onSwitchReview(); } : undefined} />
      ) : null}
    </div>
  );
}

/** 审阅修订模式下的段落级调整说明摘要卡：激活段默认展开，其余段折叠成一行。 */
function SummaryCard({ block, view, spans, stepNotes, open, onToggle, onOpenOpinions, onSwitchClean }: {
  block: Block;
  view: StepView;
  spans: ChangeSpan[];
  stepNotes?: Record<string, string>;
  open: boolean;
  onToggle?: () => void;
  onOpenOpinions?: () => void;
  onSwitchClean?: () => void;
}) {
  const t = useT();
  const [chapterOpen, setChapterOpen] = useState(false);
  const { count, chars } = countChanges(spans);
  const snapshot = view.snapshot;
  const step = view.step;
  const withNotes = step === "step2" || step === "step3";
  const notes = withNotes ? snapshot?.notes ?? [] : [];
  const related = withNotes ? snapshot?.related ?? [] : [];
  const chapter = withNotes ? stepNotes?.[step] : undefined;
  const opinions = step === "step4" ? block.opinions : [];
  const openCount = opinions.filter(isOpenOpinion).length;
  const edits = spans.filter((span) => span.chunk.kind !== "equal").slice(0, 6);
  const issues = snapshot?.issues ?? [];

  if (step === "step1" && !issues.length) return null;
  const label = withNotes
    ? t("step.card." + step) + " · " + (count ? fill(t("step.card.changes"), { count }) : t("step.card.noChanges"))
    : step === "step4"
      ? t("step.card.step4") + " · " + fill(t("step.card.opinionCount"), { open: openCount, total: opinions.length })
      : step === "final"
        ? t("step.card.final") + " · " + (count ? fill(t("step.card.charCount"), { count, chars }) : t("step.card.noChanges"))
        : t("step.issues");

  return (
    <div className="step-card" data-testid="step-card" data-open={open ? "true" : "false"}>
      <button type="button" className="step-card-head" aria-expanded={open ? "true" : "false"}
        onClick={(event) => { event.stopPropagation(); onToggle?.(); }}>
        {open ? <ChevronDown size={12} aria-hidden="true" /> : <ChevronRight size={12} aria-hidden="true" />}
        <span className="step-card-head-label">{label}</span>
      </button>
      {open ? (
        <div className="step-card-body">
          {withNotes ? (
            <>
              {notes.length || related.length ? (
                <>
                  {notes.length ? (
                    <ul className="step-popover-list">
                      {notes.map((note, index) => <li key={"n" + index}>{note}</li>)}
                    </ul>
                  ) : null}
                  {related.length ? (
                    <>
                      <div className="mt-1 text-[10px] text-[var(--text-muted)]">{t("step.card.related")}</div>
                      <ul className="step-popover-list">
                        {related.map((note, index) => <li key={"r" + index}>{note}</li>)}
                      </ul>
                    </>
                  ) : null}
                </>
              ) : <div className="step-card-empty">{t("step.popover.noNotes")}</div>}
              {chapter ? (
                <>
                  <button type="button" className="step-card-link" data-testid="step-card-chapter"
                    onClick={() => setChapterOpen((value) => !value)}>
                    {chapterOpen ? t("step.popover.hideNotes") : t("step.popover.chapterNotes")}
                  </button>
                  {chapterOpen ? <div className="step-card mt-1">{chapter}</div> : null}
                </>
              ) : <div className="mt-1 text-[10px] text-[var(--text-muted)]">{t("step.popover.noNotesAtAll")}</div>}
            </>
          ) : null}
          {step === "step4" ? (
            <>
              {opinions.length ? (
                <ul className="step-popover-list">
                  {opinions.slice(0, 6).map((op) => (
                    <li key={op.id}>
                      {isOpenOpinion(op) ? null : <span className="mr-1 text-[var(--text-muted)]">{t("inspector.decided")}</span>}
                      {op.code ? <span className="font-mono text-[10px] text-[var(--text-muted)]">{op.code} </span> : null}
                      {op.reason || op.note || "—"}
                    </li>
                  ))}
                </ul>
              ) : <div className="step-card-empty">{t("inspector.noOpinions")}</div>}
              {onOpenOpinions ? (
                <Button size="sm" variant="ghost" data-testid="step-card-opinions"
                  onClick={(event) => { event.stopPropagation(); onOpenOpinions(); }}>
                  {t("step.card.openOpinions")}
                </Button>
              ) : null}
            </>
          ) : null}
          {step === "final" ? (
            <>
              {edits.length ? (
                <ul className="step-popover-list">
                  {edits.map((span, index) => (
                    <li key={index}>
                      {span.chunk.oldText ? <del className="step-del">{span.chunk.oldText}</del> : null}
                      {span.chunk.oldText && span.chunk.newText ? " → " : ""}
                      {span.chunk.newText ? <ins className="step-ins">{span.chunk.newText}</ins> : null}
                    </li>
                  ))}
                </ul>
              ) : <div className="step-card-empty">{t("step.card.noChanges")}</div>}
              {onSwitchClean ? (
                <Button size="sm" variant="ghost" data-testid="step-card-clean"
                  onClick={(event) => { event.stopPropagation(); onSwitchClean(); }}>
                  {t("step.popover.toClean")}
                </Button>
              ) : null}
            </>
          ) : null}
          {issues.length ? (
            <>
              <div className="mt-1 text-[10px] text-[var(--text-muted)]">{t("step.issues")}</div>
              <ul className="step-popover-list">
                {issues.map((issue, index) => (
                  <li key={issue.id || index}>
                    <span className="font-mono text-[10px] text-[var(--text-muted)]">{issue.level} </span>{issue.detail}
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          {snapshot ? (
            <div className="mt-1 step-source">
              {t("step.source." + snapshot.source)}
              {snapshot.model ? " · " + snapshot.model : ""}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
