import * as Tabs from "@radix-ui/react-tabs";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Check, MessageSquare, ShieldAlert, X } from "lucide-react";
import { useMemo, useState } from "react";
import { api } from "../../api/client";
import type {
  Block, CandidateReport, Comment, GlossaryHit, Opinion, UnitWorkspace,
} from "../../api/types";
import { Badge, Button, EmptyState, Modal, Tip, useToast } from "../../components/ui";
import { useT } from "../../i18n";
import { useT4 } from "../../i18n_m4";
import { STEP_ORDER, blockHasStep, stepView, type PreviewStep } from "../../lib/stepDiff";
import { useUi } from "../../store/ui";
import { StepRichPreview } from "./StepRichPreview";
import { AiPanel } from "../ai/AiPanel";
import { useAiEntry } from "../ai/entry";

const COMMENT_KINDS = [
  ["objection", "异议"],
  ["query_source", "疑问-原意"],
  ["query_term", "疑问-术语"],
  ["idiom", "俗语成语"],
  ["supplement", "补充说明"],
  ["source_pending", "源文存疑报缺"],
  ["structure", "结构调整申请"],
];

function applyResultBadge(t: (key: string) => string, op: Opinion) {
  if (op.apply_result === "guard_rejected") return <Badge tone="purple">{t("inspector.guardRejected")}</Badge>;
  if (op.apply_result === "applied") return <Badge tone="green">{t("inspector.applied")}</Badge>;
  if (op.apply_result === "partially_applied") return <Badge tone="amber">{t("inspector.partialApplied")}</Badge>;
  if (op.apply_result === "not_applied") return <Badge tone="red">{t("inspector.notApplied")}</Badge>;
  return <Badge tone="plain">{t("status.pending")}</Badge>;
}

function OpinionCard({
  op, block, wid, unitId, onChanged,
}: {
  op: Opinion;
  block: Block;
  wid: string;
  unitId: string;
  onChanged: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [mode, setMode] = useState<null | "reject" | "query" | "partial">(null);
  const [note, setNote] = useState("");
  const [replacement, setReplacement] = useState(op.after || "");
  const [guardMode, setGuardMode] = useState<null | "apply" | "decline">(null);
  const [guardNote, setGuardNote] = useState("");

  const decide = async (action: "accept" | "reject" | "query" | "partial") => {
    try {
      await api.decide(wid, unitId, {
        block_id: block.id,
        opinion_id: op.id,
        action,
        note: action === "accept" ? "" : note,
        replacement: action === "partial" ? replacement : undefined,
      });
      setMode(null);
      toast.push(t("toast.decided"), "ok");
      onChanged();
    } catch (error) {
      toast.push((error as Error).message, "error");
    }
  };

  const rescue = async (action: "apply" | "decline", overwrite = false) => {
    if (!guardNote.trim()) {
      toast.push(t("inspector.guardBasis"), "error");
      return;
    }
    try {
      await api.guardRescue(wid, unitId, block.id, op.id, action, guardNote, overwrite);
      setGuardMode(null);
      setGuardNote("");
      toast.push(action === "apply" ? "已落入草稿，请继续微调并裁决" : t("toast.decided"), "ok");
      onChanged();
    } catch (error) {
      const apiError = error as { status?: number; code?: string };
      if (action === "apply" && apiError.status === 409 && apiError.code === "DRAFT_EXISTS") {
        if (window.confirm("该段已有未落稿草稿，落入补丁会覆盖现有草稿。确认覆盖？")) {
          await rescue("apply", true);
        }
        return;
      }
      toast.push((error as Error).message, "error");
    }
  };

  const decided = op.decision?.action;
  return (
    <div className="card mb-2 p-3">
      <div className="mb-1 flex flex-wrap items-center gap-1.5">
        <Badge tone={op.severity === "redline" ? "red" : op.severity === "normal" ? "blue" : "plain"}>
          {t("severity." + op.severity)}
        </Badge>
        <span className="text-[11px] font-semibold">{op.code || "—"}</span>
        <span className="text-[11px] text-[var(--text-secondary)]">{op.reason}</span>
        <span className="ml-auto">{applyResultBadge(t, op)}</span>
        {decided ? <Badge tone="green">{t("inspector.decided")}: {decided}</Badge> : null}
      </div>
      <div className="text-[12px] leading-relaxed text-[var(--text)]">{op.note}</div>
      {op.problem_span ? (
        <div className="mt-1 text-[11px] text-[var(--text-muted)]">
          {t("inspector.span")}: <span className="rounded bg-[var(--danger-bg)] px-1 text-[var(--danger-text)]">{op.problem_span}</span>
        </div>
      ) : null}
      <details className="mt-1 text-[11px] text-[var(--text-secondary)]">
        <summary className="cursor-pointer select-none">{t("inspector.before")} / {t("inspector.after")}</summary>
        <div className="mt-1 grid gap-1">
          <div><span className="text-[var(--text-muted)]">{t("inspector.before")}:</span> {op.before}</div>
          <div><span className="text-[var(--text-muted)]">{t("inspector.after")}:</span> {op.after}</div>
        </div>
      </details>

      {op.apply_result === "guard_rejected" ? (
        <div className="mt-2 rounded-md border border-[var(--ai-border)] bg-[var(--ai-bg)] p-2">
          <div className="mb-1 flex items-center gap-1 text-[11px] font-semibold text-[var(--ai-text)]">
            <ShieldAlert size={12} /> {t("inspector.guardRejected")}
          </div>
          <div className="grid grid-cols-3 gap-1 text-[10px]">
            <div><div className="text-[var(--text-muted)]">Step3</div>{op.before}</div>
            <div><div className="text-[var(--text-muted)]">Patch</div>{op.after}</div>
            <div><div className="text-[var(--text-muted)]">Current</div>{block.en}</div>
          </div>
          {guardMode ? (
            <div className="mt-1.5">
              <textarea className="textarea" rows={2} value={guardNote}
                placeholder={guardMode === "apply" ? t("inspector.guardApplyNote") : t("inspector.guardBasis")}
                onChange={(event) => setGuardNote(event.target.value)} />
              <div className="mt-1 flex justify-end gap-1">
                <Button size="sm" variant="ghost" onClick={() => setGuardMode(null)}>{t("common.cancel")}</Button>
                <Button size="sm" variant="primary" onClick={() => rescue(guardMode)}>
                  {guardMode === "apply" ? t("inspector.applyToDraft") : t("inspector.decline")}
                </Button>
              </div>
            </div>
          ) : (
            <div className="mt-1.5 flex gap-1">
              <Button size="sm" onClick={() => setGuardMode("apply")}>{t("inspector.applyToDraft")}</Button>
              <Button size="sm" variant="danger" onClick={() => setGuardMode("decline")}>
                {t("inspector.decline")}
              </Button>
            </div>
          )}
        </div>
      ) : null}

      {mode ? (
        <div className="mt-2">
          {mode === "partial" ? (
            <textarea className="textarea" rows={3} value={replacement}
              placeholder={t("inspector.partialPlaceholder")}
              onChange={(event) => setReplacement(event.target.value)} />
          ) : (
            <textarea className="textarea" rows={2} value={note}
              placeholder={t("inspector.reasonPlaceholder")}
              onChange={(event) => setNote(event.target.value)} />
          )}
          <div className="mt-1 flex justify-end gap-1">
            <Button size="sm" variant="ghost" onClick={() => setMode(null)}>{t("common.cancel")}</Button>
            <Button size="sm" variant="primary" onClick={() => decide(mode)}>
              {mode === "reject" ? t("inspector.reject") : mode === "query" ? t("inspector.query") : t("inspector.partial")}
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-2 flex flex-wrap gap-1">
          <Button size="sm" onClick={() => decide("accept")}><Check size={12} /> {t("inspector.accept")}</Button>
          <Button size="sm" variant="danger" onClick={() => setMode("reject")}><X size={12} /> {t("inspector.reject")}</Button>
          <Button size="sm" onClick={() => setMode("query")}>{t("inspector.query")}</Button>
          <Button size="sm" onClick={() => setMode("partial")}>{t("inspector.partial")}</Button>
        </div>
      )}
    </div>
  );
}

function CommentsTab({
  wid, unitId, block, comments, onChanged,
}: {
  wid: string;
  unitId: string;
  block: Block;
  comments: Comment[];
  onChanged: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [kind, setKind] = useState("supplement");
  const [body, setBody] = useState("");
  const mine = comments.filter((item) => item.block_id === block.id);
  const add = async () => {
    if (!body.trim()) return;
    try {
      await api.addComment(wid, unitId, { block_id: block.id, kind, body: body.trim() });
      setBody("");
      toast.push(t("inspector.newComment") + " ✓", "ok");
      onChanged();
    } catch (error) {
      toast.push((error as Error).message, "error");
    }
  };
  return (
    <div>
      {mine.length ? mine.map((comment) => (
        <div key={comment.id} className="card mb-2 p-2.5">
          <div className="flex items-center gap-1.5">
            <Badge tone={comment.status === "resolved" ? "green" : "plain"}>{comment.kind}</Badge>
            {comment.status === "needs_reattach" ? <Badge tone="amber">需重新挂靠</Badge> : null}
            <span className="text-[10px] text-[var(--text-muted)]">{comment.actor}</span>
            {comment.status !== "resolved" ? (
              <Button size="sm" variant="ghost" className="ml-auto" onClick={async () => {
                await api.patchComment(wid, unitId, comment.id, { status: "resolved" });
                onChanged();
              }}>{t("inspector.resolve")}</Button>
            ) : <Badge tone="green">{t("inspector.resolve")}</Badge>}
          </div>
          <div className="mt-1 whitespace-pre-wrap text-[12px]">{comment.body}</div>
        </div>
      )) : <EmptyState text={t("inspector.noComments")} />}
      <div className="card mt-2 p-2.5">
        <div className="mb-1 text-[11px] font-semibold">{t("inspector.newComment")}</div>
        <select className="select mb-1" value={kind} onChange={(event) => setKind(event.target.value)}>
          {COMMENT_KINDS.map(([value, label]) => (
            <option key={value} value={value}>{label}</option>
          ))}
        </select>
        <textarea className="textarea" rows={2} value={body}
          placeholder={t("inspector.commentBody")}
          onChange={(event) => setBody(event.target.value)} />
        <div className="mt-1 flex justify-end">
          <Button size="sm" variant="primary" onClick={add} disabled={!body.trim()}>
            {t("inspector.newComment")}
          </Button>
        </div>
      </div>
    </div>
  );
}

function GlossaryTab({ block, glossary }: { block: Block; glossary: GlossaryHit[] }) {
  const t = useT();
  const hits = glossary.filter((hit) => hit.block_ids.includes(block.id));
  if (!hits.length) return <EmptyState text={t("inspector.noGlossary")} />;
  return (
    <div className="grid gap-2">
      {hits.map((hit) => (
        <div key={hit.term} className="card p-2.5">
          <div className="flex items-center gap-2">
            <span className="text-[12px] font-semibold">{hit.term}</span>
            <span className="text-[var(--text-muted)]">→</span>
            <span className="text-[12px]">{hit.expected}</span>
            <span className="ml-auto">
              <Badge tone={hit.applied ? "green" : "red"}>
                {hit.applied ? t("inspector.appliedTerm") : t("inspector.missingTerm")}
              </Badge>
            </span>
          </div>
          {hit.suspect_spelling ? (
            <div className="mt-1 text-[10px] text-[var(--warning-text)]">{t("inspector.suspectSpelling")}</div>
          ) : null}
        </div>
      ))}
    </div>
  );
}

/** 「版本演进」：Step 1～4 到审阅成品的整条演进链，与右侧英文栏选中的步骤保持同步。 */
export function VersionTab({ block, unit, step, draftText, onSelectStep, onOpenOpinions }: {
  block: Block;
  unit: UnitWorkspace;
  step: PreviewStep;
  /** 审阅成品有未落盘草稿时按草稿展示。 */
  draftText?: string;
  onSelectStep: (step: PreviewStep) => void;
  onOpenOpinions: () => void;
}) {
  const t = useT();
  const [cardOpen, setCardOpen] = useState(true);
  const view = useMemo(() => stepView(block, step, draftText), [block, step, draftText]);
  return (
    <div data-testid="version-tab">
      <div className="mb-2 flex flex-wrap gap-1">
        {STEP_ORDER.map((key) => {
          const ready = blockHasStep(block, key);
          return (
            <Tip key={key} label={ready ? t("step.tab." + key) : t("step.missing")}>
              <span className="inline-flex">
                <Button size="sm" variant={key === step ? "primary" : "default"} disabled={!ready}
                  data-testid={"version-step-" + key} aria-pressed={key === step}
                  onClick={() => onSelectStep(key)}>
                  {t("step.tab." + key)}
                </Button>
              </span>
            </Tip>
          );
        })}
      </div>
      {/* 演进链：每一步的来源与开头一小段，一眼看得出这一块在哪一步改过；点一行就把右栏切到那一步。 */}
      <div className="mb-2 flex flex-col gap-1">
        {STEP_ORDER.map((key) => {
          if (!blockHasStep(block, key)) return null;
          const item = stepView(block, key, draftText);
          return (
            <button key={key} type="button" data-testid={"version-chain-" + key}
              className={"flex items-start gap-2 rounded border px-2 py-1 text-left text-[11px] " +
                (key === step ? "border-[var(--active-control-border)] bg-[var(--active-bg)]"
                  : "border-[var(--line)] hover:bg-[var(--surface-hover)]")}
              onClick={() => onSelectStep(key)}>
              <span className="shrink-0 font-medium">{t("step.tab." + key)}</span>
              <span className="min-w-0 flex-1 truncate text-[var(--text-secondary)]">{item.text.slice(0, 80) || "—"}</span>
              {item.snapshot ? <span className="shrink-0 step-source">{t("step.source." + item.snapshot.source)}</span> : null}
            </button>
          );
        })}
      </div>
      {!blockHasStep(block, step) ? <EmptyState text={t("step.missing")} /> : (
        <div className="card p-3 text-[12px] leading-relaxed">
          {/* 缺少上一步基准的提示由 StepRichPreview 自己给出，这里不再重复一行。 */}
          <StepRichPreview block={block} view={view} mode="review" stepNotes={unit.step_notes}
            glossary={unit.glossary.filter((hit) => hit.block_ids.includes(block.id))}
            cardOpen={cardOpen} onToggleCard={() => setCardOpen((value) => !value)}
            onOpenOpinions={onOpenOpinions} />
        </div>
      )}
    </div>
  );
}

export function BorrowModal({
  open, wid, unitId, block, row, candidate, onClose, onDone, targetText,
}: {
  open: boolean;
  wid: string;
  unitId: string;
  block: Block;
  row: { texts: Record<string, string>; sentences?: Record<string, string[]> } | undefined;
  candidate: string;
  onClose: () => void;
  onDone: () => void;
  targetText?: string;
}) {
  const t = useT();
  const toast = useToast();
  const [sourceSentence, setSourceSentence] = useState(0);
  const [targetSentence, setTargetSentence] = useState(0);
  const [overwrite, setOverwrite] = useState(false);
  const [busy, setBusy] = useState(false);
  const sourceSentences = row?.sentences?.[candidate] ?? [];
  const targetSentences = targetText
    ? (targetText.match(/[^.!?…]+[.!?…]+(?:["'”’)\]]+)?\s*|[^.!?…]+$/g) ?? [])
        .map((sentence) => sentence.trim()).filter(Boolean)
    : block.en_sentences;
  const submit = async () => {
    setBusy(true);
    try {
      await api.borrow(wid, unitId, block.id, candidate, {
        source_sentence_no: sourceSentence || null,
        target_sentence_no: targetSentence || null,
        expected_rev: block.draft_rev || null,
        overwrite,
      });
      toast.push(t("toast.borrowed"), "ok");
      onDone();
      onClose();
    } catch (error) {
      const apiError = error as { status?: number; code?: string };
      if (apiError.status === 409 && apiError.code === "DRAFT_EXISTS") {
        setOverwrite(true);
        toast.push("该段已有草稿；再点一次「借句」将整段覆盖（已勾选覆盖）", "error");
      } else if (apiError.status === 409 && apiError.code === "DRAFT_REV_REQUIRED") {
        toast.push("草稿版本已变化，请刷新工作区后重新借句", "error");
      } else {
        toast.push((error as Error).message, "error");
      }
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open={open} onOpenChange={(value) => { if (!value) onClose(); }}
      title={t("candidates.borrow")}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={busy}>{t("common.cancel")}</Button>
          <Button variant="primary" onClick={submit} disabled={busy}>{t("candidates.borrow")}</Button>
        </>
      }>
      <div className="grid gap-2 text-[11px]">
        <label className="grid gap-1">
          <span>源句（候选 {candidate}）</span>
          <select className="select" value={sourceSentence}
            onChange={(event) => setSourceSentence(Number(event.target.value))}>
            <option value={0}>整段借句</option>
            {sourceSentences.map((sentence, index) => (
              <option key={index} value={index + 1}>句 {index + 1}：{sentence.slice(0, 60)}</option>
            ))}
          </select>
        </label>
        <label className="grid gap-1">
          <span>目标句（当前草稿/原译）</span>
          <select className="select" value={targetSentence}
            onChange={(event) => setTargetSentence(Number(event.target.value))}>
            <option value={0}>替换整段</option>
            {targetSentences.map((sentence, index) => (
              <option key={index} value={index + 1}>句 {index + 1}：{sentence.slice(0, 60)}</option>
            ))}
          </select>
        </label>
        <div className="text-[10px] text-[var(--text-muted)]">
          整段替换已有草稿会覆盖其它未保存内容；句级借句只替换目标句，其余草稿保持不变。
        </div>
        {overwrite ? (
          <label className="flex items-center gap-1 text-[var(--danger-text)]">
            <input type="checkbox" checked={overwrite} readOnly />
            已确认覆盖现有草稿（rev {block.draft_rev}）
          </label>
        ) : null}
      </div>
    </Modal>
  );
}

function CandidatesTab({ wid, unitId, block, onChanged }: {
  wid: string;
  unitId: string;
  block: Block;
  onChanged: () => void;
}) {
  const t = useT();
  const toast = useToast();
  const [borrowCandidate, setBorrowCandidate] = useState<string | null>(null);
  const query = useQuery({
    queryKey: ["candidates", wid, unitId],
    queryFn: () => api.candidates(wid, unitId, true),
  });
  const report: CandidateReport | undefined = query.data;
  if (query.isLoading) return <div className="p-3 text-[12px]">{t("common.loading")}</div>;
  if (!report) return <EmptyState text={t("candidates.empty")} />;
  const row = report.blocks.find((item) => item.block_id === block.id);
  return (
    <div>
      <div className="mb-2 text-[10px] text-[var(--warning-text)]">{report.warning}</div>
      <div className="grid gap-1.5">
        {report.cards.map((card) => (
          <div key={card.candidate} className="card flex items-center gap-2 p-2">
            <Badge tone={card.selected ? "green" : card.selectable ? "blue" : "red"}>
              {card.label}
            </Badge>
            <span className="text-[11px]">{t("inspector.score")} {card.score}</span>
            <span className="text-[10px] text-[var(--text-muted)]">
              {t("inspector.redlines")} {card.redline_hits}
            </span>
            <span className="ml-auto flex gap-1">
              {card.selectable && !card.selected ? (
                <Button size="sm" onClick={async () => {
                  try {
                    await api.selectCandidate(wid, unitId, card.candidate, "工作台人工选定");
                    toast.push(t("candidates.selected"), "ok");
                    onChanged();
                  } catch (error) {
                    toast.push((error as Error).message, "error");
                  }
                }}>{t("candidates.select")}</Button>
              ) : null}
              {row && !card.selected ? (
                <Button size="sm" variant="ghost"
                  onClick={() => setBorrowCandidate(card.candidate)}>
                  {t("candidates.borrow")}
                </Button>
              ) : null}
            </span>
          </div>
        ))}
      </div>
      {row ? (
        <div className="mt-3 grid gap-2">
          {report.cards.map((card) => (
            <div key={card.candidate} className="card p-2">
              <div className="mb-1 text-[10px] text-[var(--text-muted)]">{card.label}</div>
              <div className="serif text-[12px]">{row.texts[card.candidate] || "—"}</div>
            </div>
          ))}
        </div>
      ) : null}
      <BorrowModal open={Boolean(borrowCandidate)} wid={wid} unitId={unitId}
        block={block} row={row} candidate={borrowCandidate ?? ""}
        onClose={() => setBorrowCandidate(null)} onDone={onChanged} />
    </div>
  );
}

export function Inspector({
  wid, unitId, unit, block, comments, onChanged, step, draftText, onSelectStep,
}: {
  wid: string;
  unitId: string;
  unit: UnitWorkspace;
  block: Block;
  comments: Comment[];
  onChanged: () => void;
  /** 右侧英文栏正在展示的步骤；「版本演进」与它同步。 */
  step: PreviewStep;
  draftText?: string;
  onSelectStep: (step: PreviewStep) => void;
}) {
  const t = useT();
  const t4 = useT4();
  const { inspectorTab, setInspectorTab } = useUi();
  const tab = inspectorTab;
  // AI 入口只在「人工标记过 / 有被拦补丁 / 句级对齐待核验」时浮现（WBS 4.1 主动性纪律）。
  const ai = useAiEntry(wid, unitId, block);
  const showAi = ai.entry || tab === "ai";
  const tabs: [string, string][] = [
    ["opinions", t("inspector.opinions")],
    ["comments", t("inspector.comments")],
    ["glossary", t("inspector.glossary")],
    ["version", t("inspector.version")],
    ["candidates", t("inspector.candidates")],
    ["pdf", t("inspector.pdf")],
  ];
  if (showAi) tabs.splice(1, 0, ["ai", t4("ai.propose")]);
  return (
    <Tabs.Root value={tab} onValueChange={(value) => setInspectorTab(value as typeof tab)}
      className="flex h-full min-h-0 flex-col">
      <Tabs.List className="flex flex-wrap gap-1 border-b border-[var(--line)] px-2 py-1.5">
        {tabs.map(([value, label]) => (
          <Tabs.Trigger key={value} value={value}
            className="rounded px-2 py-1 text-[11px] text-[var(--text-secondary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text)] data-[state=active]:bg-[var(--active-bg)] data-[state=active]:font-medium data-[state=active]:text-[var(--active-text)]">
            {label}
          </Tabs.Trigger>
        ))}
      </Tabs.List>
      <div className="min-h-0 flex-1 overflow-auto scroll-thin p-3">
        <Tabs.Content value="opinions">
          <div className="mb-2 flex items-center gap-2">
            <Badge tone="plain">{block.id}</Badge>
            <span className="text-[10px] text-[var(--text-muted)]">{block.opinions.length}</span>
          </div>
          {block.opinions.length ? block.opinions.map((op) => (
            <OpinionCard key={op.id} op={op} block={block} wid={wid} unitId={unitId}
              onChanged={onChanged} />
          )) : <EmptyState text={t("inspector.noOpinions")} />}
        </Tabs.Content>
        <Tabs.Content value="comments">
          <CommentsTab wid={wid} unitId={unitId} block={block} comments={comments}
            onChanged={onChanged} />
        </Tabs.Content>
        {showAi ? (
          <Tabs.Content value="ai">
            {ai.entry ? (
              <AiPanel wid={wid} unitId={unitId} block={block} track={unit.track}
                marked={ai.marked} markKind={ai.marks.find((mark) => mark.block_id === block.id)?.kind ?? ""}
                guard={ai.guard} pendingAlign={ai.pendingAlign} onChanged={onChanged} />
            ) : <EmptyState text={t4("ai.noEntry")} />}
          </Tabs.Content>
        ) : null}
        <Tabs.Content value="glossary">
          <GlossaryTab block={block} glossary={unit.glossary} />
        </Tabs.Content>
        <Tabs.Content value="version">
          <VersionTab block={block} unit={unit} step={step} draftText={draftText}
            onSelectStep={onSelectStep} onOpenOpinions={() => setInspectorTab("opinions")} />
        </Tabs.Content>
        <Tabs.Content value="candidates">
          <CandidatesTab wid={wid} unitId={unitId} block={block} onChanged={onChanged} />
        </Tabs.Content>
        <Tabs.Content value="pdf">
          <div className="mb-2 text-[10px] text-[var(--text-muted)]">{t("inspector.pdfHint")}</div>
          <iframe title="原书 PDF" src={api.originPdfUrl(wid) + "#page=" + (block.origin_page || 1)}
            className="h-[460px] w-full rounded border border-[var(--line)]" />
        </Tabs.Content>
      </div>
    </Tabs.Root>
  );
}