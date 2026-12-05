import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useVirtualizer } from "@tanstack/react-virtual";
import {
  ArrowDown, ArrowUp, Check, ChevronDown, Download, FileSearch, Focus, Gavel,
  MessageSquare, PauseCircle, PlayCircle, Search, ShieldAlert, ShieldCheck, X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, ApiError } from "../../api/client";
import type { Block, ConflictPayload, GlossaryHit, QCResponse } from "../../api/types";
import { Badge, Button, Chip, EmptyState, Spinner, Tip, useToast } from "../../components/ui";
import { StatusBarSlot } from "../../components/StatusBar";
import { useT } from "../../i18n";
import { useT4 } from "../../i18n_m4";
import { clearBuffer, loadBuffer, saveBuffer } from "../../lib/idb";
import { isEditorTarget, shouldSuspendShortcut, stepShortcut } from "../../lib/keyboard";

import { logMetric } from "../../lib/metrics";
import { unitHasStep, type PreviewStep, type ReviewViewMode } from "../../lib/stepDiff";
import { isStale, openGuards, openRedlines } from "../../lib/text";
import { decodeRoutePart, unitPath } from "../../lib/route";
import { PendingResultsBar } from "../ai/PendingResultsBar";
import { ExchangeBar } from "../exchange/ExchangeBar";
import { aiApi } from "../../api/m4";
import { positionKey, useUi } from "../../store/ui";
import { BlockRow, type SaveState } from "./BlockRow";
import { AuditIntegrityBadge } from "./AuditIntegrityBadge";
import { ConflictModal } from "./ConflictModal";
import { ExportModal } from "./ExportModal";
import { Inspector } from "./Inspector";
import { ProductionGateBadge } from "./ProductionGateBadge";
import { RangeConfirmModal } from "./RangeConfirmModal";
import { StepHeaderBar } from "./StepHeaderBar";

const NO_GLOSSARY: GlossaryHit[] = [];

/**
 * 把一行整段挪进视口还要补的滚动量（加到 scrollTop 上）。行顶在视口上方、或行比视口还高时对齐段首；
 * 只是下沿超出就补超出的那一截；已经整段可见就不动。
 */
export function revealShift(top: number, height: number, viewport: number): number {
  if (top < 0 || height > viewport) return top;
  return top + height > viewport ? top + height - viewport : 0;
}

/**
 * 定位跟踪：切换后行高还会再变（摘要卡展开、这一段的质检结果晚到），切完的一小段时间里盯着这一行，
 * 只要它没整段露在视口里就补滚到位。用户自己一动手（滚轮、触摸、按键、点按）或超时立即停手。
 */
function trackReveal(stage: HTMLElement, blockId: string, deadline: number): () => void {
  const inputs = ["wheel", "pointerdown", "touchstart", "keydown"];
  let frame = 0;
  const stop = () => {
    cancelAnimationFrame(frame);
    for (const name of inputs) window.removeEventListener(name, stop, true);
  };
  const tick = () => {
    if (performance.now() > deadline) return stop();
    const row = stage.querySelector<HTMLElement>('[data-block-id="' + blockId + '"]');
    if (row && stage.isConnected) {
      const rect = row.getBoundingClientRect();
      const shift = revealShift(rect.top - stage.getBoundingClientRect().top, rect.height, stage.clientHeight);
      if (Math.abs(shift) > 0.5) stage.scrollTop += shift;
    }
    frame = requestAnimationFrame(tick);
  };
  for (const name of inputs) window.addEventListener(name, stop, true);
  frame = requestAnimationFrame(tick);
  return stop;
}

export function WorkspacePage() {
  const t = useT();
  const t4 = useT4();
  const toast = useToast();
  const params = useParams();
  const wid = params.wid ?? "";
  const wildcard = params["*"] ?? "";
  const routeUnit = wildcard ? decodeRoutePart(wildcard) : "";
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const queryClient = useQueryClient();

  const {
    mode, setMode, filter, setFilter, focus, toggleFocus, drawerOpen, setDrawer,
    inspectorTab, setInspectorTab, positions, setPosition, lastUnits, setLastUnit,
    dailyTarget,
  } = useUi();
  const { previewStep, setPreviewStep, reviewViewMode, setReviewViewMode } = useUi();

  const detailQ = useQuery({
    queryKey: ["detail", wid, dailyTarget],
    queryFn: () => api.detail(wid, dailyTarget),
    enabled: Boolean(wid),
  });
  const units = detailQ.data?.units ?? [];
  const unitId = routeUnit || lastUnits[wid] || units[0]?.unit_id || "";

  useEffect(() => {
    if (unitId) setLastUnit(wid, unitId);
  }, [wid, unitId, setLastUnit]);

  const unitQ = useQuery({
    queryKey: ["unit", wid, unitId],
    queryFn: () => api.unit(wid, unitId),
    enabled: Boolean(wid && unitId),
  });
  const unit = unitQ.data;

  const draftsQ = useQuery({
    queryKey: ["drafts", wid, unitId],
    queryFn: () => api.drafts(wid, unitId),
    enabled: Boolean(wid && unitId),
  });
  const commentsQ = useQuery({
    queryKey: ["comments", wid, unitId],
    queryFn: () => api.comments(wid, unitId),
    enabled: Boolean(wid && unitId),
  });

  const blocks = unit?.blocks ?? [];
  const readonly = Boolean(unit?.readonly);
  // 所选步骤在本单元没有产物（旧批次缺步）时回到审阅成品；控制条上对应的标签是置灰的。
  const step: PreviewStep = unit && !unitHasStep(unit, previewStep) ? "final" : previewStep;

  // 每次打开工作区都回到「审阅成品」：所选步骤只在同一个工作区内保持，离开页面或换工作区即复位。
  useEffect(() => {
    setPreviewStep("final");
    return () => setPreviewStep("final");
  }, [wid, setPreviewStep]);

  // 途中的切换已经呈现在页面上：这一次切换算完成。
  useEffect(() => {
    const inFlight = viewInFlightRef.current;
    if (inFlight && inFlight.step === step && inFlight.mode === reviewViewMode) viewInFlightRef.current = null;
  }, [step, reviewViewMode]);
  const draftMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const draft of draftsQ.data ?? []) map.set(draft.block_id, draft.text);
    return map;
  }, [draftsQ.data]);
  const draftsRef = useRef(draftsQ.data);
  draftsRef.current = draftsQ.data;

  const [activeId, setActiveId] = useState<string | null>(null);
  const [expandedIds, setExpandedIds] = useState<Set<string>>(new Set());
  const [sentenceId, setSentenceId] = useState<string | null>(null);
  const [searchText, setSearchText] = useState("");
  const [exportOpen, setExportOpen] = useState(false);
  const [rangeOpen, setRangeOpen] = useState(false);
  const [conflict, setConflict] = useState<ConflictPayload | null>(null);
  const [bufferBanner, setBufferBanner] = useState<string | null>(null);
  const [qc, setQc] = useState<QCResponse | undefined>(undefined);
  const [saveState, setSaveState] = useState<SaveState>("idle");
  // 审阅修订摘要卡：激活段默认展开、其余折叠；这里只记用户手动翻转过的段。
  const [cardsToggled, setCardsToggled] = useState<Set<string>>(new Set());

  const [draftText, setDraftText] = useState("");
  const [baseline, setBaseline] = useState("");
  const draftTextRef = useRef("");
  const baselineRef = useRef("");
  const revRef = useRef(0);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const activeIdRef = useRef<string | null>(null);
  const activeBlockRef = useRef<Block | null>(null);
  const loadedBlockRef = useRef<string | null>(null);
  const revMapRef = useRef<Map<string, number>>(new Map());
  const savedTextRef = useRef<Map<string, string>>(new Map());
  const chainRef = useRef<Map<string, Promise<boolean>>>(new Map());
  const conflictBlocksRef = useRef<Set<string>>(new Set());
  const metricSpaceRef = useRef<string>("");
  // 切步骤 / 模式时记下贴着视口上沿的那一块，行高重测后把它放回原处；
  // 从浮层或「查看差异」进来要定位的那一段自己当锚点，放回原处后再整段挪进视口。
  const viewAnchorRef = useRef<{ id: string; offset: number; size: number; at: number; reveal?: boolean } | null>(null);
  const revealStopRef = useRef<(() => void) | null>(null);
  // 切换途中的请求：等草稿落盘的那一会儿里用户可能又按了快捷键，以最新的一次为准。
  const viewInFlightRef = useRef<{ step: PreviewStep; mode: ReviewViewMode } | null>(null);
  const viewRequestIdRef = useRef(0);
  useEffect(() => () => { revealStopRef.current?.(); }, []);

  // 注意力指标：正文区占视口面积（WBS 4.2）。每个「单元 + 专注态」只在首次稳定布局后记一次。
  useEffect(() => {
    if (!unitId) return;
    const key = unitId + (focus ? ":focus" : ":default");
    if (metricSpaceRef.current === key) return;
    const timer = window.setTimeout(() => {
      const stage = scrollRef.current;
      const viewport = window.innerWidth * window.innerHeight;
      if (!stage || viewport <= 0) return;
      const ratio = (stage.clientWidth * stage.clientHeight) / viewport * 100;
      if (ratio > 0) {
        metricSpaceRef.current = key;
        logMetric("space.ratio", Math.round(ratio * 10) / 10, { focus });
      }
    }, 250);
    return () => window.clearTimeout(timer);
  }, [unitId, focus]);

  const activeBlock = blocks.find((block) => block.id === activeId) ?? null;
  activeIdRef.current = activeId;
  activeBlockRef.current = activeBlock;
  const bufferKey = wid + ":" + unitId + ":" + (activeId ?? "");
  // 草稿状态必须按「批次/单元/块」隔离：不同单元都可能有 P0001。
  const stateKey = useCallback(
    (blockId: string) => wid + ":" + unitId + ":" + blockId,
    [wid, unitId],
  );

  const initialFromQuery = searchParams.get("block");

  useEffect(() => {
    if (!unit) return;
    const saved = positions[positionKey(wid, unit.unit_id)];
    const preferred = initialFromQuery || saved || unit.stats.next_block_id || unit.blocks[0]?.id;
    if (!activeId || !unit.blocks.some((block) => block.id === activeId)) {
      setActiveId(preferred ?? null);
    }
    // 仅在切换单元时初始化，避免刷新后抢走用户焦点
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unit?.unit_id, units.length]);

  useEffect(() => {
    if (!activeBlock) return;
    const blockId = activeBlock.id;
    const key = stateKey(blockId);
    const serverDraft = (draftsQ.data ?? []).find((item) => item.block_id === blockId);
    const base = serverDraft?.text ?? activeBlock.en;
    const saved = savedTextRef.current.get(key) ?? activeBlock.en;
    const localDirty = loadedBlockRef.current === key && draftTextRef.current !== saved;
    if (localDirty && serverDraft && serverDraft.text === draftTextRef.current) {
      // 同一文本已由其它标签页保存：采纳服务端 rev，避免无意义的 409。
      revMapRef.current.set(key, serverDraft.rev);
      revRef.current = serverDraft.rev;
      savedTextRef.current.set(key, serverDraft.text);
      baselineRef.current = serverDraft.text;
      setBaseline(serverDraft.text);
    }
    if (!localDirty) {
      // 版本号只和这一版正文一起更新；后台刷新拿到的更新 rev 不能配旧正文提交。
      revMapRef.current.set(key, serverDraft?.rev ?? 0);
      loadedBlockRef.current = key;
      savedTextRef.current.set(key, base);
      setDraftText(base);
      draftTextRef.current = base;
      setBaseline(base);
      baselineRef.current = base;
      revRef.current = serverDraft?.rev ?? 0;
      setSaveState("idle");
      setBufferBanner(null);
    }
    loadBuffer(wid + ":" + unitId + ":" + blockId)
      .then((buffer) => {
        if (buffer && buffer.text !== base && activeIdRef.current === blockId
            && loadedBlockRef.current === key) setBufferBanner(buffer.text);
      })
      .catch(() => undefined);
  }, [activeId, unitId, stateKey, activeBlock?.output_version, activeBlock?.en, draftsQ.dataUpdatedAt]);

  const doSave = useCallback(async (block: Block, text: string): Promise<boolean> => {
    if (!unit || unit.readonly) return true;
    const key = stateKey(block.id);
    if (conflictBlocksRef.current.has(key)) return false;
    if ((savedTextRef.current.get(key) ?? block.en) === text) return true;
    if (block.id === activeIdRef.current) setSaveState("saving");
    try {
      const rev = revMapRef.current.get(key) ?? 0;
      const clientDraftId = (globalThis.crypto?.randomUUID?.()
        ?? String(Date.now()) + "-" + Math.random().toString(16).slice(2));
      const result = await api.putDraft(wid, unitId, block.id, {
        text,
        base_rev: rev,
        base_output_version: block.output_version,
        client_draft_id: clientDraftId,
      });
      conflictBlocksRef.current.delete(key);
      revMapRef.current.set(key, result.draft.rev);
      savedTextRef.current.set(key, result.draft.text);
      try {
        // 保存期间用户可能已输入更新内容：只有缓冲区仍是本次保存的文本才清掉。
        const buffer = await loadBuffer(wid + ":" + unitId + ":" + block.id);
        if (!buffer || buffer.text === result.draft.text) {
          await clearBuffer(wid + ":" + unitId + ":" + block.id);
        }
      } catch {
        // IndexedDB 不可用时服务端草稿仍是权威副本
      }
      if (block.id === activeIdRef.current && draftTextRef.current === text) {
        revRef.current = result.draft.rev;
        baselineRef.current = result.draft.text;
        setBaseline(result.draft.text);
        setSaveState("saved");
      }
      queryClient.invalidateQueries({ queryKey: ["unit", wid, unitId] });
      queryClient.invalidateQueries({ queryKey: ["drafts", wid, unitId] });
      queryClient.invalidateQueries({ queryKey: ["detail", wid] });
      return true;
    } catch (error) {
      if (error instanceof ApiError) {
        const payload = error.asConflict();
        if (payload) {
          conflictBlocksRef.current.add(key);
          if (block.id === activeIdRef.current) {
            setConflict(payload);
            setSaveState("error");
          }
          return false;
        }
      }
      if (block.id === activeIdRef.current) setSaveState("error");
      toast.push((error as Error).message, "error");
      return false;
    }
  }, [unit, wid, unitId, queryClient, toast, stateKey]);

  const persist = useCallback((block: Block, text: string): Promise<boolean> => {
    const key = stateKey(block.id);
    const previous = chainRef.current.get(key) ?? Promise.resolve(true);
    const next = previous.then(
      () => doSave(block, text),
      () => doSave(block, text),
    );
    chainRef.current.set(key, next);
    // 结算后移除：失败的 Promise 不能永久堵住同一块的后续保存；重试由 flush 的脏检查决定。
    void next.finally(() => {
      if (chainRef.current.get(key) === next) chainRef.current.delete(key);
    });
    return next;
  }, [doSave, stateKey]);

  const flushBlock = useCallback(async (block: Block): Promise<boolean> => {
    const key = stateKey(block.id);
    const pending = chainRef.current.get(key);
    if (pending) await pending.catch(() => false);
    if (block.id === activeIdRef.current
        && draftTextRef.current !== (savedTextRef.current.get(key) ?? block.en)) {
      return persist(block, draftTextRef.current);
    }
    return true;
  }, [persist, stateKey]);

  useEffect(() => {
    if (!activeBlock || readonly) return;
    if (loadedBlockRef.current !== stateKey(activeBlock.id)) return;
    if (draftText === baseline) {
      setSaveState((state) => (state === "dirty" ? "idle" : state));
      return;
    }
    setSaveState("dirty");
    void saveBuffer(bufferKey, draftText).catch(() => undefined);
    const timer = window.setTimeout(() => { void persist(activeBlock, draftText); }, 800);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftText, baseline, activeBlock?.id, stateKey]);

  useEffect(() => {
    setQc(undefined);
    if (!activeBlock) return;
    const blockId = activeBlock.id;
    const text = draftText;
    const timer = window.setTimeout(() => {
      api.qc(wid, unitId, blockId, text)
        .then((result) => {
          if (activeIdRef.current === blockId && draftTextRef.current === text) setQc(result);
        })
        .catch(() => {
          if (activeIdRef.current === blockId) setQc(undefined);
        });
    }, 500);
    return () => window.clearTimeout(timer);
  }, [draftText, activeBlock?.id, wid, unitId]);

  const visibleBlocks = useMemo(() => {
    if (filter === "all") return blocks;
    return blocks.filter((block) => {
      if (filter === "blocked") return block.state === "blocked";
      if (filter === "redline") return openRedlines(block).length > 0;
      if (filter === "guard") return openGuards(block).length > 0;
      if (filter === "stale") return isStale(block);
      if (filter === "unconfirmed") return !block.confirmed;
      return true;
    });
  }, [blocks, filter]);

  const counts = useMemo(() => ({
    all: blocks.length,
    blocked: blocks.filter((block) => block.state === "blocked").length,
    redline: blocks.filter((block) => openRedlines(block).length > 0).length,
    guard: blocks.filter((block) => openGuards(block).length > 0).length,
    stale: blocks.filter((block) => isStale(block)).length,
    unconfirmed: blocks.filter((block) => !block.confirmed).length,
  }), [blocks]);

  const activeIndex = visibleBlocks.findIndex((block) => block.id === activeId);
  const virtualizer = useVirtualizer({
    count: visibleBlocks.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => 160,
    overscan: 6,
    getItemKey: (index) => visibleBlocks[index]?.id ?? index,
  });

  useEffect(() => {
    if (initialFromQuery && activeId === initialFromQuery && activeIndex >= 0) {
      const frame = window.requestAnimationFrame(() => {
        virtualizer.scrollToIndex(activeIndex, {
          align: activeIndex === visibleBlocks.length - 1 ? "end" : "start",
        });
      });
      return () => window.cancelAnimationFrame(frame);
    }
  }, [initialFromQuery, activeId, activeIndex, visibleBlocks.length, virtualizer]);

  useEffect(() => {
    const anchor = viewAnchorRef.current;
    if (!anchor) return;
    const stage = scrollRef.current;
    const row = stage?.querySelector<HTMLElement>('[data-block-id="' + anchor.id + '"]');
    // 刚提交时行高还没重测，此刻量到的位置不作数：等虚拟列表报出新总高度（或等够时间）再按实测位置放回去。
    const resized = virtualizer.getTotalSize() !== anchor.size || performance.now() - anchor.at > 120;
    // 要定位的那一行已经不在渲染范围里时没有行高可等：直接按量好的尺寸滚过去。
    if (stage && (resized || (!row && anchor.reveal))) {
      const top = stage.getBoundingClientRect().top;
      if (row) {
        // 放回原处；要定位的那一段随后由 trackReveal 整段挪进视口。
        const delta = row.getBoundingClientRect().top - top - anchor.offset;
        if (Math.abs(delta) > 0.5) stage.scrollTop += delta;
      } else if (anchor.reveal) {
        // 行高重测后要定位的那一行正好被虚拟列表裁掉了（它原先贴着视口下沿）：直接滚到它。
        // 末尾对齐让整段落出来；行比视口还高时末尾对齐的偏移不小于对齐段首的偏移，这时改为露出段首。
        const index = visibleBlocks.findIndex((block) => block.id === anchor.id);
        const end = virtualizer.getOffsetForIndex(index, "end")?.[0] ?? 0;
        const start = virtualizer.getOffsetForIndex(index, "start")?.[0] ?? 0;
        if (index >= 0) virtualizer.scrollToIndex(index, { align: end < start ? "end" : "start" });
      }
    }
    if (resized || !row) viewAnchorRef.current = null;
  });

  const refresh = useCallback(() => {
    queryClient.invalidateQueries({ queryKey: ["unit", wid, unitId] });
    queryClient.invalidateQueries({ queryKey: ["drafts", wid, unitId] });
    queryClient.invalidateQueries({ queryKey: ["comments", wid, unitId] });
    queryClient.invalidateQueries({ queryKey: ["detail", wid] });
  }, [queryClient, wid, unitId]);

  const switchBlock = useCallback((blockId: string) => {
    if (blockId === activeId) return;
    const perform = async () => {
      const current = activeBlockRef.current;
      if (current && !readonly) {
        const ok = await flushBlock(current);
        if (!ok) return;
      }
      setActiveId(blockId);
      if (unit) {
        setPosition(positionKey(wid, unit.unit_id), blockId);
        void api.setPosition(wid, unit.unit_id, blockId, unit.name).catch(() => undefined);
      }
    };
    void perform();
  }, [activeId, flushBlock, readonly, setPosition, unit, wid]);

  const move = useCallback((delta: number) => {
    if (!visibleBlocks.length) return;
    const current = activeIndex >= 0 ? activeIndex : 0;
    const next = Math.max(0, Math.min(visibleBlocks.length - 1, current + delta));
    switchBlock(visibleBlocks[next].id);
    window.setTimeout(() => virtualizer.scrollToIndex(next, { align: "start" }), 0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visibleBlocks, activeIndex, switchBlock]);

  const confirmBlock = useCallback(async (block: Block, via: "button" | "keyboard" = "button") => {
    if (readonly) return;
    const saved = await flushBlock(block);
    if (!saved) return;
    try {
      await api.confirm(wid, unitId, [block.id], "single", "",
                        { [block.id]: draftTextRef.current });
      // 注意力指标：单段确认的动作成本（WBS 4.2「≤ 1 次击键」）。
      logMetric("confirm.keystrokes", 1, { via });
      toast.push(t("toast.confirmed"), "ok");
      refresh();
      const index = visibleBlocks.findIndex((item) => item.id === block.id);
      const next = visibleBlocks.slice(index + 1).find((item) => !item.confirmed && item.state !== "blocked");
      if (next) switchBlock(next.id);
    } catch (error) {
      toast.push((error as Error).message, "error");
    }
  }, [wid, unitId, readonly, toast, t, refresh, visibleBlocks, switchBlock, flushBlock]);

  // 注意力指标：切模式/筛选/专注时，正文视口不应发生非预期位移（WBS 4.2「0 次」）。
  // 给了锚点块时以它相对视口的位置为准：虚拟列表为了抵消行高变化会主动改 scrollTop，那不算位移。
  const trackLayoutShift = useCallback((action: string, work: () => void, anchorId?: string | null) => {
    const before = scrollRef.current?.scrollTop ?? 0;
    const selector = anchorId ? '[data-block-id="' + anchorId + '"]' : "";
    const rowBefore = anchorId
      ? scrollRef.current?.querySelector<HTMLElement>(selector)?.getBoundingClientRect().top
      : undefined;
    work();
    window.setTimeout(() => {
      const rowAfter = anchorId
        ? scrollRef.current?.querySelector<HTMLElement>(selector)?.getBoundingClientRect().top
        : undefined;
      const moved = rowBefore !== undefined && rowAfter !== undefined
        ? Math.abs(rowAfter - rowBefore) > 2
        : Math.abs((scrollRef.current?.scrollTop ?? 0) - before) > 2;
      logMetric("scroll.unexpected", moved ? 1 : 0, { action });
    }, 80);
  }, []);

  const toggleCard = useCallback((blockId: string) => {
    setCardsToggled((current) => {
      const next = new Set(current);
      if (next.has(blockId)) next.delete(blockId);
      else next.add(blockId);
      return next;
    });
  }, []);

  // 换步骤 / 换呈现模式。离开可编辑态之前先把脏草稿落库；失败（冲突、断网）就停在原地，
  // 沿用原有的冲突弹窗与错误提示，绝不静默丢字。focusId 是要从浮层 / 「查看差异」定位过去的那一段。
  const changeView = useCallback(async (nextStep: PreviewStep, nextMode: ReviewViewMode, focusId?: string) => {
    if (nextStep !== "final" && unit && !unitHasStep(unit, nextStep)) return;
    // 等落盘的那一会儿里又来了新的请求：以最新的一次为准，更早的请求回来后不再生效。
    const inFlight = viewInFlightRef.current;
    const sameAsInFlight = !!inFlight && nextStep === inFlight.step && nextMode === inFlight.mode;
    const sameAsShown = nextStep === step && nextMode === reviewViewMode;
    if (sameAsInFlight && !focusId) return;        // 最新一次要的就是途中正在切去的视图：让它照常落地。
    const request = viewRequestIdRef.current + 1;
    viewRequestIdRef.current = request;
    if (sameAsShown && !focusId) {                 // 最新一次要的就是当前显示的视图：作废途中的切换。
      viewInFlightRef.current = null;
      return;
    }
    const current = activeBlockRef.current;
    // 离开可编辑态 = 换到任何历史步骤，或离开无审阅模式。
    const leavingEditable = step === "final" && reviewViewMode === "clean" && !readonly
      && (nextStep !== "final" || nextMode !== "clean");
    viewInFlightRef.current = { step: nextStep, mode: nextMode };
    if (leavingEditable && current && !(await flushBlock(current))) {
      if (viewRequestIdRef.current === request) viewInFlightRef.current = null;
      return;
    }
    if (viewRequestIdRef.current !== request) return;
    // 记下视口上沿的那一块，等行高重测后放回原处；用户已经动手滚动就作废。
    const stage = scrollRef.current;
    let focusRow: HTMLElement | null = null;
    if (stage) {
      const top = stage.getBoundingClientRect().top;
      focusRow = focusId ? stage.querySelector<HTMLElement>('[data-block-id="' + focusId + '"]') : null;
      const rows = focusRow ? [focusRow] : stage.querySelectorAll<HTMLElement>("[data-block-id]");
      for (const row of rows) {
        if (!focusRow && row.getBoundingClientRect().bottom <= top + 2) continue;
        viewAnchorRef.current = {
          id: row.dataset.blockId ?? "", offset: row.getBoundingClientRect().top - top,
          size: virtualizer.getTotalSize(), at: performance.now(), reveal: Boolean(focusRow),
        };
        break;
      }
      window.setTimeout(() => { viewAnchorRef.current = null; }, 600);
    }
    // 定位的那一段：切完以后盯一小段时间，行高晚到的变化也把它补滚回视口。
    revealStopRef.current?.();
    revealStopRef.current = focusRow && focusRow.dataset.blockId
      ? trackReveal(stage as HTMLElement, focusRow.dataset.blockId, performance.now() + 1000)
      : null;
    // 定位的不是激活段时把它的摘要卡展开：刚在浮层里看的就是这一段的说明。
    const focusBlock = focusRow?.dataset.blockId;
    setCardsToggled(focusBlock && focusBlock !== current?.id ? new Set([focusBlock]) : new Set());
    const apply = () => {
      if (nextStep !== previewStep) setPreviewStep(nextStep);
      if (nextMode !== reviewViewMode) setReviewViewMode(nextMode);
    };
    // 定位本身就会滚动视口，那是预期中的位移，不计入「非预期位移」指标。
    if (focusRow) apply();
    else trackLayoutShift("step." + nextStep + "." + nextMode, apply, current?.id ?? null);
  }, [step, reviewViewMode, previewStep, unit, readonly, flushBlock, trackLayoutShift,
      setPreviewStep, setReviewViewMode]);

  // 每块的术语命中预先按块分好：引用稳定，页面因别的原因重渲染时不至于让每一行重算一遍分色。
  const glossaryByBlock = useMemo(() => {
    const byBlock = new Map<string, GlossaryHit[]>();
    for (const hit of unit?.glossary ?? []) {
      for (const id of hit.block_ids) {
        const list = byBlock.get(id);
        if (list) list.push(hit); else byBlock.set(id, [hit]);
      }
    }
    return byBlock;
  }, [unit?.glossary]);

  const rangeCandidates = useMemo(() => {
    const allActiveIndex = blocks.findIndex((block) => block.id === activeId);
    if (allActiveIndex <= 0) return [] as Block[];
    const output: Block[] = [];
    for (let i = allActiveIndex - 1; i >= 0 && output.length < 40; i -= 1) {
      const block = blocks[i];
      if (block.confirmed) continue;
      if (block.state === "blocked" || block.state === "parked") break;
      // 弹窗展示与服务端签署都必须是草稿生效正文，不能拿磁盘旧文冒充。
      output.unshift({ ...block, en: draftMap.get(block.id) ?? block.en });
    }
    return output;
  }, [activeId, blocks, draftMap]);

  useEffect(() => {
    const handler = (event: KeyboardEvent) => {
      if (event.isComposing || (event as KeyboardEvent & { keyCode?: number }).keyCode === 229) return;
      if (document.querySelector(".modal-panel") && event.key !== "Escape") return;
      // Alt+1～5 选步骤、Alt+V 切换呈现。先于通用保护判断：正文编辑器里也要能用，
      // 组字期间与其它输入框里由 stepShortcut 自己把关。
      const stepCommand = stepShortcut(event);
      if (stepCommand) {
        event.preventDefault();
        // 连按两次 Alt+V 要来回切：上一次还在途中时按「正在切去的模式」算，否则两次都算成同一个目标。
        const shownMode = viewInFlightRef.current?.mode ?? reviewViewMode;
        void changeView(
          stepCommand.kind === "step" ? stepCommand.step : step,
          stepCommand.kind === "mode" ? (shownMode === "clean" ? "review" : "clean") : reviewViewMode);
        return;
      }
      if (shouldSuspendShortcut(event)) {
        // 只有编辑器内的 Cmd/Ctrl+Enter 才确认段落；批注框、搜索框等交给各自默认行为
        if (isEditorTarget(event.target)
            && (event.metaKey || event.ctrlKey) && event.key === "Enter" && activeBlock) {
          event.preventDefault();
          void confirmBlock(activeBlock, "keyboard");
        }
        return;
      }
      if (event.altKey && (event.key === "p" || event.key === "P")) {
        event.preventDefault();
        setInspectorTab("pdf");
        setDrawer(true);
        return;
      }
      if (event.metaKey || event.ctrlKey) {
        if (event.key === "Enter" && activeBlock) {
          event.preventDefault();
          void confirmBlock(activeBlock, "keyboard");
        }
        return;
      }
      switch (event.key) {
        case "j":
        case "J":
        case "ArrowDown":
          event.preventDefault();
          move(1);
          break;
        case "k":
        case "K":
        case "ArrowUp":
          event.preventDefault();
          move(-1);
          break;
        case "a":
        case "A":
          if (activeBlock) { event.preventDefault(); void confirmBlock(activeBlock, "keyboard"); }
          break;
        case "x":
        case "X":
          setInspectorTab("opinions"); setDrawer(true);
          break;
        case "c":
        case "C":
          setInspectorTab("comments"); setDrawer(true);
          break;
        case "s":
        case "S":
          setSentenceId((current) => current === activeId ? null : activeId);
          break;
        case "f":
        case "F":
          trackLayoutShift("focus.keyboard", toggleFocus);
          break;
        case "Escape":
          if (drawerOpen) setDrawer(false);
          else if (focus) toggleFocus();
          break;
        default:
          break;
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [activeBlock, activeId, confirmBlock, drawerOpen, focus, move, setDrawer,
      setInspectorTab, toggleFocus, setSentenceId, trackLayoutShift, changeView, step, reviewViewMode]);

  useEffect(() => {
    const handler = (event: BeforeUnloadEvent) => {
      if (draftText !== baseline) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", handler);
    return () => window.removeEventListener("beforeunload", handler);
  }, [draftText, baseline]);

  const searchQ = useQuery({
    queryKey: ["search", wid, searchText],
    queryFn: () => api.search(wid, searchText),
    enabled: searchText.trim().length >= 2,
  });

  const replaceUnit = async (nextUnit: string) => {
    const current = activeBlockRef.current;
    if (current && !readonly) {
      const ok = await flushBlock(current);
      if (!ok) return;
    }
    if (unit) setPosition(positionKey(wid, unit.unit_id), activeId ?? "");
    navigate(unitPath("w", wid, nextUnit));
    setActiveId(null);
    setQc(undefined);
  };

  const openWizard = async () => {
    const current = activeBlockRef.current;
    if (current && !readonly && !(await flushBlock(current))) return;
    navigate(unitPath("wizard", wid, unitId));
  };

  const resolveConflict = async (strategy: "keep_disk" | "keep_draft" | "merged", merged?: string) => {
    if (!conflict) return;
    const block = blocks.find((item) => item.id === conflict.block_id);
    if (!block) return;
    try {
      const response = await api.resolveDraft(wid, unitId, block.id, {
        strategy,
        merged_text: strategy === "keep_disk" ? undefined : (merged ?? conflict.draft.text),
        base_rev: conflict.base.rev,
      });
      const resolvedText = response.draft.text;
      setConflict(null);
      conflictBlocksRef.current.delete(stateKey(block.id));
      revMapRef.current.set(stateKey(block.id), response.draft.rev);
      savedTextRef.current.set(stateKey(block.id), resolvedText);
      await clearBuffer(wid + ":" + unitId + ":" + block.id).catch(() => undefined);
      if (activeIdRef.current === block.id) {
        setBaseline(resolvedText);
        baselineRef.current = resolvedText;
        setDraftText(resolvedText);
        draftTextRef.current = resolvedText;
        revRef.current = response.draft.rev;
      }
      refresh();
      toast.push(t("toast.saved"), "ok");
    } catch (error) {
      if (error instanceof ApiError && error.asConflict()) {
        setConflict(error.asConflict());
      } else {
        toast.push((error as Error).message, "error");
      }
    }
  };

  if (!wid) return <EmptyState text={t("workspace.noUnit")} />;
  if (detailQ.isLoading) return <div className="p-8"><Spinner label={t("common.loading")} /></div>;
  if (detailQ.error) return <div className="p-8 text-[12px] text-[var(--danger-text)]">{(detailQ.error as Error).message}</div>;
  if (!unitId) return <EmptyState text={t("workspace.noUnit")} />;

  const grouped = new Map<string, typeof units>();
  for (const item of units) {
    const key = item.volume || "—";
    grouped.set(key, [...(grouped.get(key) ?? []), item]);
  }

  const contractOk = unit ? unit.contract.filter((item) => item.ok).length : 0;
  const contractTotal = unit?.contract.length ?? 0;
  const coverage = unit?.stats.coverage ?? 0;

  return (
    <div className="workspace-shell" data-focus={focus ? "true" : "false"}>
      <aside className="sidebar scroll-thin">
        <div className="border-b border-[var(--line)] p-2.5">
          <div className="serif truncate text-[13px] font-semibold">{detailQ.data?.info.book_name}</div>
          <div className="truncate text-[10px] text-[var(--text-muted)]" title={detailQ.data?.info.path}>
            {(detailQ.data?.info.path ?? "").split("/").slice(-1)[0]}
          </div>
          <div className="mt-1.5 flex flex-wrap gap-1">
            <Badge tone={detailQ.data?.info.batch_kind === "production" ? "blue" : "purple"}>
              {t("batch." + (detailQ.data?.info.batch_kind ?? "unknown"))}
            </Badge>
            <Badge tone={detailQ.data?.info.readonly ? "amber" : "green"}>
              {detailQ.data?.info.readonly ? t("batch.readonly") : t("batch.writable")}
            </Badge>
          </div>
          <div className="mt-2 flex flex-col gap-1">
            <Link className="btn btn-sm justify-center" to={"/checkup/" + wid}>
              <FileSearch size={12} /> {t("workspace.checkup")}
            </Link>
            <Button size="sm" variant="ghost" onClick={async () => {
              const current = activeBlockRef.current;
              if (current && !readonly) {
                const ok = await flushBlock(current);
                if (!ok) return;
              }
              setExportOpen(true);
            }}>
              <Download size={12} /> {t("workspace.export")}
            </Button>
          </div>
        </div>
        <div className="p-1.5">
          {[...grouped.entries()].map(([volume, items]) => (
            <div key={volume} className="mb-2">
              <div className="px-1.5 py-1 text-[10px] font-semibold uppercase tracking-wide text-[var(--text-muted)]">
                {volume}
              </div>
              {items.map((item) => {
                const pct = item.stats.total ? item.stats.confirmed / item.stats.total : 0;
                const active = item.unit_id === unitId;
                return (
                  <button key={item.unit_id} onClick={() => void replaceUnit(item.unit_id)}
                    className={"mb-0.5 w-full rounded px-1.5 py-1 text-left text-[11px] " +
                      (active
                        ? "bg-[var(--active-bg)] font-medium text-[var(--active-text)]"
                        : "text-[var(--text-secondary)] hover:bg-[var(--surface-hover)] hover:text-[var(--text)]")}>
                    <div className="flex items-center gap-1">
                      <span className="truncate">{item.name}</span>
                      {item.opinions ? <span className="ml-auto text-[9px] text-[var(--text-muted)]">{item.opinions}</span> : null}
                    </div>
                    <div className={"mt-0.5 h-[3px] w-full overflow-hidden rounded " +
                      (active ? "bg-[var(--progress-track-active)]" : "bg-[var(--progress-track)]")}>
                      <div className="h-full bg-[var(--primary-bg)]" style={{ width: Math.round(pct * 100) + "%" }} />
                    </div>
                  </button>
                );
              })}
            </div>
          ))}
        </div>
      </aside>

      <section className="workspace-main">
        <div className="flex flex-wrap items-center gap-1.5 border-b border-[var(--line)] bg-[var(--surface-muted)] px-3 py-1.5">
          <div className="mr-1 min-w-0">
            <div className="serif truncate text-[13px] font-semibold">
              {unit ? unit.label : unitId}
              {unit?.candidate ? <span className="ml-1 text-[10px] text-[var(--text-muted)]">候选 {unit.candidate}</span> : null}
            </div>
            <div className="text-[10px] text-[var(--text-muted)]">
              {unit ? unit.track + " · " + unit.blocks.length + " 块 · " + Math.round(coverage * 100) + "%" : ""}
            </div>
          </div>

          <div className="flex gap-0.5 rounded-md border border-[var(--control-border)] bg-[var(--surface)] p-0.5">
            <button
              type="button"
              className={"rounded px-2 py-0.5 text-[11px] " +
                (mode === "compare" ? "bg-[var(--active-bg)] font-medium text-[var(--active-text)]" : "text-[var(--text-secondary)] hover:text-[var(--text)]")}
              data-active={mode === "compare"}
              onClick={() => trackLayoutShift("mode.compare", () => setMode("compare"))}>{t("workspace.compare")}</button>
            <button
              type="button"
              className={"rounded px-2 py-0.5 text-[11px] " +
                (mode === "reading" ? "bg-[var(--active-bg)] font-medium text-[var(--active-text)]" : "text-[var(--text-secondary)] hover:text-[var(--text)]")}
              data-active={mode === "reading"}
              onClick={() => trackLayoutShift("mode.reading", () => setMode("reading"))}>{t("workspace.reading")}</button>
          </div>

          <div className="ml-1 flex flex-wrap items-center gap-1">
            {([
              ["all", counts.all],
              ["blocked", counts.blocked],
              ["redline", counts.redline],
              ["guard", counts.guard],
              ["stale", counts.stale],
              ["unconfirmed", counts.unconfirmed],
            ] as const).map(([key, count]) => (
              <Chip key={key} active={filter === key}
                onClick={() => trackLayoutShift("filter." + key, () => setFilter(key))}>
                {t("filters." + key)} <span className="text-[9px]">{count}</span>
              </Chip>
            ))}
          </div>

          <div className="ml-auto flex min-w-0 max-w-full flex-wrap items-center gap-1" data-testid="workspace-toolbar-actions">
            <Tip label={t("workspace.search")}>
              <div className="relative min-w-0 max-w-full">
                <Search size={12} className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-[var(--text-muted)]" />
                <input className="input w-[190px] max-w-full pl-6" value={searchText}
                  placeholder={t("workspace.search")}
                  onChange={(event) => setSearchText(event.target.value)} />
              </div>
            </Tip>
            <Tip label={t("workspace.focus")}>
              <Button size="sm" variant={focus ? "primary" : "default"}
                onClick={() => trackLayoutShift("focus.toggle", toggleFocus)}>
                <Focus size={12} />
              </Button>
            </Tip>
            <Tip label={activeBlock?.stale_reasons.join("；") || t("workspace.confirm")}>
              <span>
                <Button size="sm" variant="primary"
                  disabled={!activeBlock || readonly || activeBlock.state === "blocked" || activeBlock.parked}
                  onClick={() => activeBlock && confirmBlock(activeBlock)}>
                  <Check size={12} /> {t("workspace.confirm")}
                </Button>
              </span>
            </Tip>
            <Button size="sm" disabled={!rangeCandidates.length || readonly}
              onClick={() => setRangeOpen(true)}>{t("workspace.confirmRange")}</Button>
            <Button size="sm" variant="ghost"
              disabled={!activeBlock || readonly}
              onClick={async () => {
                if (!activeBlock) return;
                const parked = !activeBlock.parked;
                await api.park(wid, unitId, activeBlock.id, parked, parked ? "等待答复" : "");
                toast.push(parked ? t("toast.parked") : t("toast.unparked"), "ok");
                refresh();
              }}>
              {activeBlock?.parked ? <PlayCircle size={12} /> : <PauseCircle size={12} />}
              {activeBlock?.parked ? t("workspace.unpark") : t("workspace.park")}
            </Button>
            <span className="inline-flex flex-wrap items-center gap-0.5" data-testid="mark-entry">
              <span className="text-[10px] text-[var(--text-muted)]">{t4("ai.mark")}</span>
              {([["missing", "ai.markMissing"], ["mistranslation", "ai.markMistranslation"],
                  ["term", "ai.markTerm"]] as const).map(([value, label]) => (
                <Button key={value} size="sm" variant="ghost" disabled={!activeBlock || readonly}
                  onClick={async () => {
                    if (!activeBlock) return;
                    try {
                      await aiApi.marks.set(wid, unitId, { block_id: activeBlock.id, kind: value, note: "" });
                      setInspectorTab("ai");
                      setDrawer(true);
                      refresh();
                    } catch (error) {
                      toast.push((error as Error).message, "error");
                    }
                  }}>
                  {t4(label)}
                </Button>
              ))}
            </span>
            <Button size="sm" variant="ghost" disabled={!unit}
              onClick={() => void openWizard()}>
              <Gavel size={12} /> {t("workspace.commit")}
            </Button>
            <Link className="btn btn-sm btn-ghost" to={`/release/${wid}`}
              title={t4("release.title")}>
              <ShieldCheck size={12} /> {t4("release.title")}
            </Link>
          </div>
        </div>

        {searchText.trim().length >= 2 && searchQ.data ? (
          <div className="max-h-64 overflow-auto border-b border-[var(--line)] bg-[var(--surface)] px-3 py-2 scroll-thin">
            <div className="mb-1 text-[10px] text-[var(--text-muted)]">
              {searchQ.data.total} hits {searchQ.data.truncated ? "（已截断）" : ""}
            </div>
            {searchQ.data.hits.slice(0, 30).map((hit, index) => (
              <button key={index} className="block w-full border-b border-[var(--line-subtle)] py-1 text-left text-[11px] hover:bg-[var(--surface-hover)]"
                onClick={async () => {
                  if (hit.unit_id !== unitId) {
                    // 跨单元跳转也会卸载编辑器：先落盘当前草稿，失败则停在原处。
                    const current = activeBlockRef.current;
                    if (current && !readonly && !(await flushBlock(current))) return;
                    navigate(unitPath("w", wid, hit.unit_id, hit.block_id));
                  } else {
                    switchBlock(hit.block_id);
                  }
                  setSearchText("");
                }}>
                <span className="mr-1 font-mono text-[9px] text-[var(--text-muted)]">{hit.unit_name} · {hit.block_id}</span>
                {hit.snippet}
              </button>
            ))}
          </div>
        ) : null}

        {wid && unitId ? (
          <PendingResultsBar wid={wid} unitId={unitId} onJump={(blockId) => {
            switchBlock(blockId);
            setInspectorTab("ai");
            setDrawer(true);
          }} />
        ) : null}

        {wid && unitId ? (
          <ExchangeBar wid={wid} unitId={unitId} readonly={readonly} onChanged={refresh} onJump={(blockId) => {
            switchBlock(blockId);
            setDrawer(true);
          }} />
        ) : null}

        {readonly ? (
          <div className="border-b border-[var(--warning-border)] bg-[var(--warning-bg)] px-3 py-1 text-[11px] text-[var(--warning-text)]">
            {t("workspace.readonlyNotice")}
          </div>
        ) : null}

        {bufferBanner ? (
          <div className="flex items-center gap-2 border-b border-[var(--ai-border)] bg-[var(--ai-bg)] px-3 py-1 text-[11px] text-[var(--ai-text)]">
            <span>{t("workspace.draftBanner")}</span>
            <Button size="sm" onClick={() => {
              setDraftText(bufferBanner);
              setSaveState("dirty");
              setBufferBanner(null);
            }}>{t("workspace.restore")}</Button>
            <Button size="sm" variant="ghost" onClick={async () => {
              await clearBuffer(bufferKey);
              setBufferBanner(null);
            }}>{t("workspace.discard")}</Button>
          </div>
        ) : null}

        <StepHeaderBar
          step={step}
          mode={reviewViewMode}
          unit={unit}
          writable={!readonly}
          onSelectStep={(next) => void changeView(next, reviewViewMode)}
          onSwitchMode={(next) => void changeView(step, next)}
        />

        <div className="scroll-area scroll-thin" ref={scrollRef}>
          {unitQ.isLoading ? <div className="p-8"><Spinner label={t("common.loading")} /></div> : null}
          {unitQ.error ? (
            <div className="p-6 text-[12px] text-[var(--danger-text)]">{(unitQ.error as Error).message}</div>
          ) : null}
          {!visibleBlocks.length && unit ? <EmptyState text={t("workspace.emptyFilter")} /> : null}
          <div style={{ height: virtualizer.getTotalSize(), position: "relative", width: "100%" }}>
            {virtualizer.getVirtualItems().map((virtualItem) => {
              const block = visibleBlocks[virtualItem.index];
              const glossary = glossaryByBlock.get(block.id) ?? NO_GLOSSARY;
              const text = block.id === activeId
                ? draftText
                : (draftMap.get(block.id) ?? block.en);
              return (
                <div key={block.id} data-index={virtualItem.index} data-block-id={block.id}
                  ref={virtualizer.measureElement}
                  style={{
                    position: "absolute", top: 0, left: 0, width: "100%",
                    transform: "translateY(" + virtualItem.start + "px)",
                  }}>
                  <BlockRow
                    block={block}
                    active={block.id === activeId}
                    readonly={readonly}
                    reading={mode === "reading"}
                    expanded={expandedIds.has(block.id)}
                    sentenceOpen={sentenceId === block.id}
                    text={text}
                    dirty={block.id === activeId && draftText !== baseline}
                    saveState={saveState}
                    qc={block.id === activeId ? qc : undefined}
                    glossary={glossary}
                    previewStep={step}
                    reviewViewMode={reviewViewMode}
                    stepNotes={unit?.step_notes}
                    cardOpen={cardsToggled.has(block.id) ? block.id !== activeId : block.id === activeId}
                    onToggleCard={() => toggleCard(block.id)}
                    onSwitchReview={() => void changeView(step, "review", block.id)}
                    onSwitchClean={() => void changeView("final", "clean")}
                    onActivate={() => switchBlock(block.id)}
                    onToggleExpand={() => setExpandedIds((current) => {
                      const next = new Set(current);
                      if (next.has(block.id)) next.delete(block.id); else next.add(block.id);
                      return next;
                    })}
                    onToggleSentence={() => setSentenceId((current) => current === block.id ? null : block.id)}
                    onChange={(value) => { setDraftText(value); draftTextRef.current = value; }}
                    onBlur={() => { if (activeBlock) void flushBlock(activeBlock); }}
                    onOpenGuard={() => { setInspectorTab("opinions"); setDrawer(true); }}
                    onOpenOpinions={() => { setInspectorTab("opinions"); setDrawer(true); }}
                    onOpenPdf={() => { setInspectorTab("pdf"); setDrawer(true); }}
                  />
                </div>
              );
            })}
          </div>
        </div>

        <StatusBarSlot>
          <span className="truth-sep">|</span>
          <span>{t("truth.track")}: {unit?.track ?? "—"}</span>
          <span className="truth-sep">|</span>
          <span>{t("truth.structure")}: r{unit?.structure_revision ?? 0}</span>
          <span className="truth-sep">|</span>
          <span>{t("truth.pipeline")}: {unit?.pipeline_version || "—"}</span>
          <span className="truth-sep">|</span>
          <span>{t("truth.contract")}: {contractOk}/{contractTotal}</span>
          <span className="truth-sep">|</span>
          <span>{t("truth.cert")}: {unit?.human_review ? t("truth.humanReview") : t("truth.aiDraft")}</span>
          <span className="truth-sep">|</span>
          <span>{t("truth.coverage")}: {Math.round(coverage * 100)}%</span>
          <ProductionGateBadge wid={wid} unit={unit} readonly={readonly} />
          <AuditIntegrityBadge />
          <span className="truth-sep">|</span>
          <span>{t("truth.save")}: {
            saveState === "saving" ? t("workspace.saving")
              : saveState === "saved" ? t("workspace.saved")
              : saveState === "error" ? t("workspace.saveError")
              : saveState === "dirty" ? t("workspace.pendingSave") : "—"
          }</span>
          <span className="ml-auto flex items-center gap-1">
            {activeBlock ? <Badge tone="plain">{activeBlock.id}</Badge> : null}
            <span>{activeIndex >= 0 ? activeIndex + 1 : 0}/{visibleBlocks.length}</span>
            <button className="btn btn-ghost btn-sm" onClick={() => move(-1)} aria-label="上一段"><ArrowUp size={11} /></button>
            <button className="btn btn-ghost btn-sm" onClick={() => move(1)} aria-label="下一段"><ArrowDown size={11} /></button>
          </span>
        </StatusBarSlot>
      </section>

      <DrawerLike
        open={drawerOpen}
        onClose={() => setDrawer(false)}
        title={(unit?.label ?? "") + (activeBlock ? " · " + activeBlock.id : "")}
        tab={inspectorTab}
      >
        {activeBlock && unit ? (
          <Inspector wid={wid} unitId={unitId} unit={unit} block={activeBlock}
            comments={commentsQ.data ?? []} onChanged={refresh}
            step={step} draftText={draftText}
            onSelectStep={(next: PreviewStep) => void changeView(next, reviewViewMode)} />
        ) : <EmptyState text={t("workspace.emptyFilter")} />}
      </DrawerLike>

      <ConflictModal conflict={conflict} onClose={() => setConflict(null)}
        onResolve={resolveConflict} />
      <ExportModal wid={wid} unitId={unitId} open={exportOpen} onOpenChange={setExportOpen} />
      <RangeConfirmModal open={rangeOpen} blocks={rangeCandidates}
        onClose={() => setRangeOpen(false)}
        onConfirm={async (ids, seenTexts) => {
          try {
            if (activeBlock && !(await flushBlock(activeBlock))) return;
            const result = await api.confirm(wid, unitId, ids, "range", "", seenTexts);
            setRangeOpen(false);
            const message = t("toast.rangeConfirmed") + " · " + result.confirmed.length
              + (result.blocked.length ? `；阻断 ${result.blocked.length}` : "");
            toast.push(message, result.blocked.length ? "error" : "ok");
            refresh();
          } catch (error) {
            toast.push((error as Error).message, "error");
          }
        }} />
    </div>
  );
}

function DrawerLike({
  open, onClose, title, children, tab,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
  tab: string;
}) {
  if (!open) return null;
  return (
    <>
      <div className="drawer-overlay" onClick={onClose} />
      <div className="drawer-panel" role="dialog" aria-label={title} data-tab={tab}>
        <div className="flex items-center justify-between border-b border-[var(--line)] px-4 py-2.5">
          <div className="text-[12px] font-semibold">{title}</div>
          <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="关闭"><X size={14} /></button>
        </div>
        <div className="min-h-0 flex-1 overflow-hidden">{children}</div>
      </div>
    </>
  );
}
