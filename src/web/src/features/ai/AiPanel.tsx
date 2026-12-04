import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Badge, Button, Modal, Spinner, useToast } from "../../components/ui";
import { useT4 } from "../../i18n_m4";
import { aiApi, type AiProposal } from "../../api/m4";

const STATUS_TONE: Record<string, "green" | "amber" | "red" | "plain" | "blue"> = {
  adopted: "green", discarded: "plain", failed: "red", stale: "amber",
  pending_review: "amber", queued: "plain", running: "blue",
};

function ProposalBadge({ status, t4 }: { status: string; t4: ReturnType<typeof useT4> }) {
  const label = t4("ai.status." + status);
  return <Badge tone={STATUS_TONE[status] ?? "plain"}>{label === "ai.status." + status ? status : label}</Badge>;
}

/** 把 {old, new} 的最小替换渲染成删除线 / 插入的 Diff。 */
function MiniDiff({ oldText, newText }: { oldText: string; newText: string }) {
  return (
    <span className="font-mono text-[11px]">
      <span className="bg-[var(--danger-bg)] text-[var(--danger-text)] line-through">{oldText}</span>
      <span className="mx-1 text-[var(--text-muted)]">→</span>
      <span className="bg-[var(--success-bg)] text-[var(--success-text)]">{newText}</span>
    </span>
  );
}

/**
 * AI 提案面板（挂在右侧抽屉的「补译」页）。只有标记过问题、有被拦补丁或对齐待核验的段落才会出现。
 * 结果永远是提案：采纳才写入草稿，并且走草稿的乐观锁。
 */
export function AiPanel({ wid, unitId, block, track, marked, markKind, guard, pendingAlign, onChanged }: {
  wid: string; unitId: string;
  block: { id: string; cn: string; en: string; output_version: string; draft_rev: number;
    cn_sentences: string[]; en_sentences: string[]; effective_en_sentences?: string[];
    opinions: { id: string; apply_result: string; before: string; after: string;
      problem_span: string; note: string }[] };
  track: string;
  marked: boolean; markKind: string; guard: boolean; pendingAlign: boolean; onChanged: () => void;
}) {
  const t4 = useT4();
  const toast = useToast();
  const [pickedKind, setPickedKind] = useState<"missing" | "mistranslation" | "term">("missing");
  const [markNote, setMarkNote] = useState("");
  const [kind, setKind] = useState<"gap_fill" | "block_rerun">("gap_fill");
  const [instruction, setInstruction] = useState("");
  const [oldText, setOldText] = useState("");
  const [endpoint, setEndpoint] = useState<"test" | "production">("test");
  const [busy, setBusy] = useState(false);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [unlockOpen, setUnlockOpen] = useState(false);
  // 句组确认接口按「生效句列」校验：有草稿按草稿切句，否则按磁盘 Step4。编辑器必须展示同一列，
  // 否则把一句拆成两句并保存后，页面选不到 E2，任何分组都会被 GROUP_COVERAGE 拒绝。
  const effectiveSentences = block.effective_en_sentences ?? block.en_sentences;

  const endpointQ = useQuery({ queryKey: ["ai-endpoint", wid], queryFn: () => aiApi.endpoint.status(wid) });
  const proposalsQ = useQuery({
    queryKey: ["proposals", wid, unitId, block.id],
    queryFn: () => aiApi.proposals.list(wid, unitId, block.id),
    refetchInterval: (query) => ((query.state.data ?? []).some((p) => p.status === "queued" || p.status === "running")
      ? 1000 : false),
  });
  const proposals = useMemo(() => proposalsQ.data ?? [], [proposalsQ.data]);
  const running = proposals.some((p) => p.status === "queued" || p.status === "running");
  const guards = block.opinions.filter((op) => op.apply_result === "guard_rejected");
  const unlocked = Boolean(endpointQ.data?.production_unlocked);
  const ledger = track === "ledger";
  useEffect(() => {
    if (!marked) { setMarkNote(""); }
  }, [marked]);

  const run = async (work: () => Promise<unknown>, okMessage?: string) => {
    setBusy(true);
    try {
      await work();
      if (okMessage) toast.push(okMessage, "ok");
      onChanged();
    } catch (error) {
      toast.push((error as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  const request = (requestKind: "gap_fill" | "block_rerun" | "patch_retry", opinionId = "") => run(async () => {
    await aiApi.proposals.request(wid, unitId, {
      block_id: block.id, kind: requestKind, instruction, old_text: oldText,
      // 单块重跑固定走测试端点与独立输出根，正式端点由服务端拒绝（RERUN_TEST_ONLY）。
      endpoint: requestKind === "block_rerun" ? "test" : endpoint,
      opinion_id: opinionId,
    });
  }, "已提交，作业在后台运行");

  const adopt = (proposal: AiProposal) => run(async () => {
    const edited = edits[proposal.id];
    await aiApi.proposals.adopt(wid, unitId, proposal.id, {
      base_rev: block.draft_rev, base_output_version: block.output_version,
      // 文本框里改过才带 edited_text；没改就让服务端按 old→new 在当前草稿上做最小替换。
      edited_text: edited !== undefined && edited !== proposal.result_text ? edited : undefined,
    });
  }, "已采纳为草稿");

  const discard = (proposal: AiProposal) => run(() => aiApi.proposals.discard(wid, unitId, proposal.id));

  return (
    <div className="space-y-3 text-[11px]" data-testid="ai-panel">
      {/* 人工标记 */}
      <section className="card p-2.5">
        {marked ? (
          <div className="flex items-center gap-2">
            <Badge tone="amber">{t4("ai.marked", { kind: t4(MARK_LABEL[markKind] ?? "ai.markMissing") })}</Badge>
            <Button size="sm" variant="ghost" disabled={busy}
              onClick={() => void run(async () => { await aiApi.marks.clear(wid, unitId, block.id); })}>
              {t4("ai.unmark")}
            </Button>
          </div>
        ) : (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="font-semibold">{t4("ai.mark")}</span>
            <select className="select" value={pickedKind} onChange={(event) => setPickedKind(event.target.value as typeof pickedKind)}>
              <option value="missing">{t4("ai.markMissing")}</option>
              <option value="mistranslation">{t4("ai.markMistranslation")}</option>
              <option value="term">{t4("ai.markTerm")}</option>
            </select>
            <input className="input w-[150px]" placeholder={t4("ai.markNote")} value={markNote}
              onChange={(event) => setMarkNote(event.target.value)} />
            <Button size="sm" disabled={busy}
              onClick={() => void run(() => aiApi.marks.set(wid, unitId, {
                block_id: block.id, kind: pickedKind, note: markNote }))}>
              {t4("ai.mark")}
            </Button>
          </div>
        )}
      </section>

      {/* 4.3 句组重对齐 */}
      {pendingAlign ? (
        <section className="card p-2.5">
          <AlignmentEditor wid={wid} unitId={unitId} blockId={block.id}
            cn={block.cn_sentences} en={effectiveSentences} endpoint={endpoint}
            proposals={proposals.filter((p) => p.kind === "align_suggest")}
            onChanged={onChanged} />
        </section>
      ) : null}

      {/* 补译提案入口 */}
      {marked || guards.length ? (
        <section className="card p-2.5">
          <div className="font-semibold">{t4("ai.propose")}</div>
          <div className="mt-1 text-[10px] text-[var(--text-muted)]">{t4("ai.endpointLocked")}</div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <span>{t4("ai.endpoint")}</span>
            <label className="flex items-center gap-1">
              <input type="radio" name="ai-endpoint" checked={endpoint === "test"} onChange={() => setEndpoint("test")} />
              {t4("ai.endpointTest")}
            </label>
            <label className="flex items-center gap-1">
              <input type="radio" name="ai-endpoint" checked={endpoint === "production"} onChange={() => setEndpoint("production")} />
              {t4("ai.endpointProduction")}
            </label>
            {endpoint === "production" && !unlocked ? (
              <Button size="sm" onClick={() => setUnlockOpen(true)}>{t4("ai.unlock")}</Button>
            ) : null}
            {endpoint === "production" && unlocked ? (
              <>
                <Badge tone="amber">{t4("ai.unlockUntil", { until: endpointQ.data?.unlocked_until ?? "", by: endpointQ.data?.unlocked_by ?? "", reason: endpointQ.data?.unlocked_reason ?? "" })}</Badge>
                <Button size="sm" variant="ghost" onClick={() => void run(() => aiApi.endpoint.lock(wid))}>{t4("ai.lock")}</Button>
              </>
            ) : null}
          </div>
          {ledger ? (
            <div className="mt-2 flex items-center gap-2">
              <span>{t4("ai.rerun")}</span>
              <select className="select" value={kind} onChange={(event) => setKind(event.target.value as typeof kind)}>
                <option value="gap_fill">{t4("ai.propose")}</option>
                <option value="block_rerun">{t4("ai.rerun")}</option>
              </select>
            </div>
          ) : null}
          {kind === "block_rerun" && ledger ? (
            <div className="mt-1 text-[10px] text-[var(--warning-text)]">{t4("ai.rerunTestOnly")}</div>
          ) : null}
          <textarea className="textarea mt-2 w-full" rows={3} value={instruction} placeholder={t4("ai.instructionPlaceholder")}
            onChange={(event) => setInstruction(event.target.value)} />
          {kind === "gap_fill" ? (
            <input className="input mt-1.5 w-full" placeholder={t4("ai.oldText")} value={oldText}
              onChange={(event) => setOldText(event.target.value)} />
          ) : null}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {marked ? (
              <Button size="sm" variant="primary" disabled={busy || running} onClick={() => void request(kind)}>
                {running ? <Spinner /> : null} {t4("ai.request")}
              </Button>
            ) : null}
            {guards.map((opinion) => (
              <Button key={opinion.id} size="sm" disabled={busy || running}
                onClick={() => void request("patch_retry", opinion.id)}>
                {t4("ai.patchRetry")} · {opinion.problem_span || opinion.after.slice(0, 20)}
              </Button>
            ))}
          </div>
        </section>
      ) : null}

      {/* 这一段的提案 */}
      {proposals.length ? (
        <section className="card p-2.5" data-testid="proposal-list">
          <div className="font-semibold">{t4("ai.pending")}</div>
          {proposals.map((proposal) => {
            const data = proposal.result_json;
            const isAlignment = proposal.kind === "align_suggest";
            const open = proposal.status === "pending_review" || proposal.status === "stale";
            return (
              <div key={proposal.id} className="mt-2 rounded border border-[var(--line)] p-2" data-status={proposal.status}>
                <div className="flex flex-wrap items-center gap-1.5">
                  <ProposalBadge status={proposal.status} t4={t4} />
                  <span className="font-mono text-[9px] text-[var(--text-muted)]">{proposal.kind} · {proposal.endpoint}</span>
                  {proposal.status === "running" || proposal.status === "queued" ? <Spinner /> : null}
                </div>
                {proposal.error ? <div className="mt-1 text-[var(--danger-text)]">{proposal.error}</div> : null}
                {open && proposal.status === "stale" ? (
                  <div className="mt-1 rounded bg-[var(--warning-bg)] p-1.5 text-[10px] text-[var(--warning-text)]">
                    {t4("ai.pendingHint", { rev: proposal.base_rev, version: proposal.base_output_version.slice(0, 12) })}
                  </div>
                  ) : null}
                {open && proposal.status === "pending_review" ? (
                  <div className="mt-1 text-[10px] text-[var(--success-text)]">{t4("ai.stillCurrent")}</div>
                ) : null}
                {isAlignment ? (
                  <div className="mt-1">
                    <GroupSummary groups={(data.groups as { cn_ids: number[]; en_ids: number[] }[]) ?? []} />
                    {open ? (
                      <Button size="sm" variant="primary" disabled={busy} className="mt-1"
                        onClick={() => void run(async () => {
                          await aiApi.alignment.confirm(wid, unitId, {
                            block_id: block.id, method: "ai_confirmed", source_proposal_id: proposal.id,
                          });
                        }, "已核准句组对齐")}>
                        {t4("align.applySuggestion")}
                      </Button>
                    ) : null}
                  </div>
                ) : open ? (
                  <div className="mt-1 space-y-1">
                    {data.old !== undefined && data.new !== undefined ? (
                      <MiniDiff oldText={String(data.old)} newText={String(data.new)} />
                    ) : null}
                    {data.note ? <div className="text-[10px] text-[var(--text-secondary)]">{String(data.note)}</div> : null}
                    <textarea className="textarea w-full font-mono text-[11px]" rows={5}
                      value={edits[proposal.id] ?? proposal.result_text}
                      onChange={(event) => setEdits((current) => ({ ...current, [proposal.id]: event.target.value }))} />
                    <div className="flex gap-1">
                      <Button size="sm" variant="primary" disabled={busy}
                        onClick={() => void adopt(proposal)}>{t4("ai.adoptEdited")}</Button>
                      <Button size="sm" variant="ghost" disabled={busy} onClick={() => void discard(proposal)}>
                        {t4("ai.discard")}
                      </Button>
                    </div>
                  </div>
                ) : null}
              </div>
            );
          })}
        </section>
      ) : null}

      <UnlockModal open={unlockOpen} onClose={() => setUnlockOpen(false)} wid={wid} phrase={endpointQ.data?.confirm_phrase ?? ""}
        onDone={() => { setUnlockOpen(false); onChanged(); endpointQ.refetch(); }} />
    </div>
  );
}

function GroupSummary({ groups }: { groups: { cn_ids: number[]; en_ids: number[] }[] }) {
  return (
    <div className="flex flex-wrap gap-1">
      {groups.map((group, index) => (
        <span key={index} className="rounded bg-[var(--surface-muted)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]">
          S{group.cn_ids.join(",")} ↔ E{group.en_ids.join(",")}
        </span>
      ))}
    </div>
  );
}

function UnlockModal({ open, onClose, wid, phrase, onDone }: {
  open: boolean; onClose: () => void; wid: string; phrase: string; onDone: () => void;
}) {
  const t4 = useT4();
  const toast = useToast();
  const [typed, setTyped] = useState("");
  const [reason, setReason] = useState("");
  const [minutes, setMinutes] = useState(30);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  return (
    <Modal open={open} onOpenChange={(value) => { if (!value) onClose(); }} width={520} title={t4("ai.unlock")}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{t4("common.cancel")}</Button>
          <Button variant="primary" disabled={busy || typed.trim() !== phrase || !reason.trim()}
            onClick={async () => {
              setBusy(true); setError("");
              try {
                await aiApi.endpoint.unlock(wid, { confirm_phrase: typed, reason, unlock_minutes: minutes });
                onDone();
              } catch (exc) {
                setError((exc as Error).message);
                toast.push((exc as Error).message, "error");
              } finally {
                setBusy(false);
              }
            }}>
            {busy ? <Spinner /> : null} {t4("ai.unlock")}
          </Button>
        </>
        }>
      <div className="text-[11px] text-[var(--text-secondary)]">{t4("ai.endpointLocked")}</div>
      <label className="mt-2 block text-[11px] font-semibold">{t4("ai.unlockPhrase")}
        <input className="input mt-1 w-full" value={typed} onChange={(event) => setTyped(event.target.value)} />
        <span className="text-[10px] font-normal text-[var(--text-muted)]">{t4("ai.unlockPhraseHint", { phrase })}</span>
      </label>
      <label className="mt-2 block text-[11px] font-semibold">{t4("ai.unlockReason")}
        <input className="input mt-1 w-full" value={reason} onChange={(event) => setReason(event.target.value)} />
      </label>
      <label className="mt-2 block text-[11px] font-semibold">{t4("ai.unlockMinutes")}
        <input className="input mt-1 w-[120px]" type="number" min={1} max={240} value={minutes}
          onChange={(event) => setMinutes(Number(event.target.value))} />
      </label>
      {error ? <div className="mt-2 text-[11px] text-[var(--danger-text)]">{error}</div> : null}
    </Modal>
  );
}

/**
 * 句组重对齐编辑器：从 1:1 起步，勾选若干中文句与英文句后「合并为一组」，
 * 可把一段拆成任意 1:N / N:1 / N:M；也可以请求测试端点给建议后一键核准。
 */
const MARK_LABEL: Record<string, string> = {
  missing: "ai.markMissing", mistranslation: "ai.markMistranslation", term: "ai.markTerm",
};

export function AlignmentEditor({ wid, unitId, blockId, cn, en, endpoint, proposals, onChanged }: {
  wid: string; unitId: string; blockId: string; cn: string[]; en: string[];
  endpoint: string; proposals: AiProposal[]; onChanged: () => void;
}) {
  const t4 = useT4();
  const toast = useToast();
  const initial = useMemo(() => {
    const groups: { cn_ids: number[]; en_ids: number[] }[] = [];
    // 任一侧没有句子时不存在合法分组；不能进入下面的「多出的一侧」补偿分支（会取 groups[-1]）。
    if (!cn.length || !en.length) return groups;
    const size = Math.max(cn.length, en.length);
    for (let index = 0; index < size; index += 1) {
      groups.push({ cn_ids: index < cn.length ? [index + 1] : [], en_ids: index < en.length ? [index + 1] : [] });
    }
    // 多出的一侧并进最后一组，保证全覆盖。
    for (let index = en.length; index < cn.length; index += 1) {
      groups[en.length - 1].cn_ids.push(index + 1);
      groups[index].cn_ids = [];
    }
    for (let index = cn.length; index < en.length; index += 1) {
      groups[cn.length - 1].en_ids.push(index + 1);
      groups[index].en_ids = [];
    }
    return groups.filter((group) => group.cn_ids.length || group.en_ids.length);
  }, [cn, en]);
  const [groups, setGroups] = useState(initial);
  const [selCn, setSelCn] = useState<Set<number>>(new Set());
  const [selEn, setSelEn] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  useEffect(() => { setGroups(initial); }, [initial]);
  const suggestion = proposals.find((proposal) => proposal.status === "pending_review");

  const toggle = (setter: React.Dispatch<React.SetStateAction<Set<number>>>, value: number) =>
    setter((current) => { const next = new Set(current); if (next.has(value)) next.delete(value); else next.add(value); return next; });

  const merge = () => {
    const touched = groups.map((group, index) => ({
      index, hit: group.cn_ids.some((i) => selCn.has(i)) || group.en_ids.some((i) => selEn.has(i)),
    })).filter((item) => item.hit).map((item) => item.index);
    if (touched.length < 2) { toast.push("请至少选中两组里的句子", "error"); return; }
    const merged = { cn_ids: [] as number[], en_ids: [] as number[] };
    for (const index of touched) {
      merged.cn_ids.push(...groups[index].cn_ids);
      merged.en_ids.push(...groups[index].en_ids);
    }
    merged.cn_ids.sort((a, b) => a - b); merged.en_ids.sort((a, b) => a - b);
    const next = groups.filter((_, index) => !touched.includes(index));
    next.splice(Math.min(...touched), 0, merged);
    setGroups(next);
    setSelCn(new Set()); setSelEn(new Set());
  };
  const ordered = [...groups].sort((a, b) => (a.cn_ids[0] ?? a.en_ids[0] ?? 0) - (b.cn_ids[0] ?? b.en_ids[0] ?? 0));
  const split = (index: number) => {
    const target = ordered[index];
    const rest = ordered.filter((_, i) => i !== index);
    const pieces = [];
    const size = Math.max(target.cn_ids.length, target.en_ids.length);
    for (let k = 0; k < size; k += 1) {
      pieces.push({ cn_ids: target.cn_ids[k] !== undefined ? [target.cn_ids[k]] : [],
        en_ids: target.en_ids[k] !== undefined ? [target.en_ids[k]] : [] });
    }
    setGroups([...rest, ...pieces]);
  };
  const coverageOk = useMemo(() => {
    const c = groups.flatMap((g) => g.cn_ids).sort((a, b) => a - b);
    const e = groups.flatMap((g) => g.en_ids).sort((a, b) => a - b);
    return c.join(",") === cn.map((_, i) => i + 1).join(",") && e.join(",") === en.map((_, i) => i + 1).join(",")
      && groups.every((g) => g.cn_ids.length && g.en_ids.length);
  }, [groups, cn, en]);

  const act = async (work: () => Promise<unknown>, message: string) => {
    setBusy(true);
    try { await work(); toast.push(message, "ok"); onChanged(); }
    catch (error) { toast.push((error as Error).message, "error"); }
    finally { setBusy(false); }
  };

  return (
    <div data-testid="alignment-editor">
      <div className="font-semibold">{t4("align.title")}</div>
      <div className="mt-1 text-[10px] text-[var(--text-muted)]">{t4("align.pendingHint")}</div>
      {(!cn.length || !en.length) ? (
        <div className="mt-1 rounded border border-[var(--warning-border)] bg-[var(--warning-bg)] p-2 text-[10px] text-[var(--warning-text)]">
          {t4("align.emptySide")}
        </div>
      ) : null}
      <div className="mt-2 grid grid-cols-2 gap-2">
        <div>
          <div className="text-[10px] font-semibold">{t4("align.cnSent")}</div>
          {cn.map((sentence, index) => (
            <label key={index} className="flex items-start gap-1 text-[10px]">
              <input type="checkbox" checked={selCn.has(index + 1)} onChange={() => toggle(setSelCn, index + 1)} />
              <span className="line-clamp-2">{sentence}</span>
            </label>
          ))}
        </div>
        <div>
          <div className="text-[10px] font-semibold">{t4("align.enSent")}</div>
          {en.map((sentence, index) => (
            <label key={index} className="flex items-start gap-1 text-[10px]">
              <input type="checkbox" checked={selEn.has(index + 1)} onChange={() => toggle(setSelEn, index + 1)} />
              <span className="line-clamp-2">{sentence}</span>
            </label>
          ))}
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-1">
        {ordered.map((group, index) => (
          <span key={index} className="inline-flex items-center gap-1 rounded bg-[var(--surface-muted)] px-1.5 py-0.5 font-mono text-[10px] text-[var(--text-secondary)]">
            S{group.cn_ids.join(",")} ↔ E{group.en_ids.join(",")}
            {(group.cn_ids.length > 1 || group.en_ids.length > 1) ? (
              <button className="ml-1 text-[var(--text-muted)] underline" onClick={() => split(index)}>拆</button>
            ) : null}
          </span>
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-1">
        <Button size="sm" onClick={merge}>{t4("align.manual")}</Button>
        <Button size="sm" variant="primary" disabled={busy || !coverageOk} onClick={() => void act(async () => {
          await aiApi.alignment.confirm(wid, unitId, { block_id: blockId, method: "manual", groups: ordered });
        }, "已确认句组对齐")}>{t4("align.confirm")}</Button>
        <Button size="sm" disabled={busy} onClick={() => void act(() => aiApi.alignment.suggest(wid, unitId, {
          block_id: blockId, endpoint }), "已提交对齐建议请求")}>{t4("align.suggest")}</Button>
        <Button size="sm" variant="ghost" disabled={busy} onClick={() => void act(() => aiApi.alignment.clear(wid, unitId, blockId), "已清除本段对齐覆盖")}>
          {t4("alt.clear")}
        </Button>
      </div>
      {proposals.length ? (
        <div className="mt-2 rounded border border-[var(--line)] p-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <ProposalBadge status={proposals[0].status} t4={t4} />
            <GroupSummary groups={(proposals[0].result_json.groups as { cn_ids: number[]; en_ids: number[] }[]) ?? []} />
            {suggestion ? (
              <Button size="sm" variant="primary" disabled={busy} onClick={() => void act(async () => {
                await aiApi.alignment.confirm(wid, unitId, {
                  block_id: blockId, method: "ai_confirmed", source_proposal_id: suggestion.id });
              }, "已核准句组对齐")}>{t4("align.applySuggestion")}</Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
