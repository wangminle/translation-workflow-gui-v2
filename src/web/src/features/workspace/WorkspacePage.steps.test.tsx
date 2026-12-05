import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { EditorView } from "@codemirror/view";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Block, StepKey, UnitStats, UnitWorkspace, WorkspaceDetail } from "../../api/types";
import { ToastProvider, TooltipProvider } from "../../components/ui";
import { unitPath } from "../../lib/route";
import { useUi } from "../../store/ui";
import { revealShift, WorkspacePage } from "./WorkspacePage";

// 与「切换前落盘」无关的重型子面板一律不渲染，页面只留控制条、块列表与编辑器。
vi.mock("../exchange/ExchangeBar", () => ({ ExchangeBar: () => null }));
vi.mock("../ai/PendingResultsBar", () => ({ PendingResultsBar: () => null }));
vi.mock("./ExportModal", () => ({ ExportModal: () => null }));
vi.mock("./RangeConfirmModal", () => ({ RangeConfirmModal: () => null }));
vi.mock("./ProductionGateBadge", () => ({ ProductionGateBadge: () => null }));
vi.mock("./AuditIntegrityBadge", () => ({ AuditIntegrityBadge: () => null }));
vi.mock("./Inspector", () => ({ Inspector: () => null }));
vi.mock("./ConflictModal", () => ({ ConflictModal: ({ conflict }: { conflict?: unknown }) => conflict ? <div data-testid="conflict-modal">conflict-modal</div> : null }));

const UNIT = "卷一/U01";
const STEP1 = "Why do the people around them grow colder, and why is there no bottom line left?";
const STEP2 = "Why do the people around them grow colder, and why is there no bottom line in anything?";
const STEP3 = "Why are those around them growing colder and colder, and why do they no longer have any bottom line?";
const STEP4 = "Why do those around them grow colder and colder, and why do they no longer have any bottom line?";

const stats: UnitStats = {
  total: 2, bodies: 2, titles: 0, generated: 2, verified: 2, confirmed: 0, pending_confirm: 0, blocked: 0,
  parked: 0, redline_open: 0, guard_open: 0, pending_alignment: 0, drafts: 0, opinions: 0,
  opinions_open: 0, coverage: 1,
};

function snapshot(step: StepKey, en: string) {
  return {
    step, en, available: true, source: "jsonl" as const, output_version: "v1", model: "m", ts: "",
    notes: [], issues: [], related: [],
  };
}

function makeBlock(id: string, seq: number): Block {
  return {
    id, seq, kind: "body", cn: "为什么周围的人越来越冷漠，做事没有底线？", en: STEP4, en_step3: STEP3,
    en_spans: [], cn_sentences: ["为什么周围的人越来越冷漠，做事没有底线？"], en_sentences: [STEP4],
    groups: [], align_status: "ok", fingerprint: "fp", output_version: "v1", opinions: [],
    steps: {
      step1: snapshot("step1", STEP1), step2: snapshot("step2", STEP2),
      step3: snapshot("step3", STEP3), step4: snapshot("step4", STEP4),
    },
    confirmed: false, parked: false, has_draft: false, draft_rev: 0, state: "generated", stale_reasons: [],
  };
}

const blocks = [makeBlock("U01-P0001", 1), makeBlock("U01-P0002", 2)];
const unit: UnitWorkspace = {
  workspace_id: "w1", book_slug: "b", book_name: "书", batch_root: "/tmp/batch", batch_kind: "test",
  track: "ledger", readonly: false, unit_id: UNIT, volume: "卷一", name: "U01", label: "第一章",
  candidate: "", structure_revision: 2, pipeline_version: "V0.3.3", step4_path: "", step3_path: "",
  review_json: "", cert_sha256: "", step4_sha256: "", human_review: false, output_version: "v1",
  blocks, opinions: [], stats, glossary: [], contract: [], warnings: [], generated_at: "",
  available_steps: ["step1", "step2", "step3", "step4"], step_notes: {}, step_sources: {},
};
const detail: WorkspaceDetail = {
  info: {
    id: "w1", path: "/tmp/batch", book_slug: "b", book_name: "书", batch_kind: "test", track: "ledger",
    readonly: false, unit_count: 1, stats, batch_date: "20261120",
  },
  volumes: ["卷一"],
  units: [{ unit_id: UNIT, volume: "卷一", name: "U01", label: "第一章", step4_path: "", candidate: "",
            blocks: 2, opinions: 0, stats, track: "ledger" }],
  daily_target: 12, today_confirmed: 0,
};

type Put = { url: string; body: { text: string; base_rev: number; client_draft_id?: string } };
type DraftRow = { block_id: string; text: string; rev: number; base_rev: number; base_output_version: string;
                  status: string; actor: string; updated_at: string; created_at: string };
const puts: Put[] = [];
/** 服务端已有的草稿：保存成功后出现在这里，页面重新拉草稿列表时读到的是自己的稿子。 */
let savedDrafts: DraftRow[] = [];
let unitReply: UnitWorkspace = unit;
/** 让草稿保存停住，直到测试放行：复现「保存还没回来又按了快捷键」。 */
let putGate: Promise<void> | null = null;
let putReply: { status: number; error?: { code: string; message: string; details?: unknown } } = { status: 200 };
const conflictDetails = {
  code: "draft_conflict", message: "草稿冲突", block_id: "U01-P0001", unit_id: UNIT,
  base: { rev: 0, text: STEP4, sha256: "a", updated_at: "t0" },
  disk: { rev: 0, text: STEP4, sha256: "a", updated_at: "t0" },
  draft: { rev: 1, text: STEP4 + " Someone else got here first.", sha256: "b", updated_at: "t1" },
};

function installFetch() {
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), {
    status, headers: { "Content-Type": "application/json" },
  });
  const handler = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const method = init?.method ?? "GET";
    if (method === "PUT" && url.includes("/drafts/")) {
      const body = JSON.parse(String(init?.body)) as Put["body"];
      puts.push({ url, body });
      if (putGate) await putGate;
      if (putReply.status !== 200) return json({ error: putReply.error }, putReply.status);
      const draft: DraftRow = { block_id: "U01-P0001", text: body.text, rev: body.base_rev + 1, base_rev: body.base_rev,
                                base_output_version: "v1", status: "draft", actor: "me", updated_at: "", created_at: "" };
      savedDrafts = [...savedDrafts.filter((row) => row.block_id !== draft.block_id), draft];
      return json({ draft });
    }
    if (url.includes("/workspace?")) return json(unitReply);
    if (url.includes("/drafts")) return json(savedDrafts);
    if (url.includes("/comments")) return json([]);
    if (url.includes("/qc")) return json({ findings: [], error_count: 0, warn_count: 0, blocked: false, elapsed_ms: 1 });
    if (url.includes("/position")) return json({});
    if (/\/workspaces\/[^/?]+\?/.test(url)) return json(detail);
    return json({});
  });
  vi.stubGlobal("fetch", handler);
  return handler;
}

/**
 * jsdom 没有布局：虚拟列表靠滚动容器的 clientHeight 与各行的 offsetHeight 决定渲染哪些行。
 * 给滚动区一个 1200×800 的视口、每行 60px，列表才会像浏览器里那样出行。
 */
const SIZED = ["clientHeight", "clientWidth", "offsetHeight", "offsetWidth"] as const;
const originalSizes = new Map<string, PropertyDescriptor | undefined>();
function installLayout() {
  for (const name of SIZED) {
    originalSizes.set(name, Object.getOwnPropertyDescriptor(HTMLElement.prototype, name));
    Object.defineProperty(HTMLElement.prototype, name, {
      configurable: true,
      get(this: HTMLElement) {
        if (!this.classList.contains("scroll-area")) return name === "offsetHeight" ? 60 : 0;
        return name === "clientHeight" ? 800 : 1200;
      },
    });
  }
}
function restoreLayout() {
  for (const name of SIZED) {
    const original = originalSizes.get(name);
    if (original) Object.defineProperty(HTMLElement.prototype, name, original);
    else delete (HTMLElement.prototype as unknown as { [key: string]: unknown })[name];
  }
  // getBoundingClientRect 原本定义在 Element.prototype 上：删掉这里装的那份，自然回落到原来的实现。
  delete (HTMLElement.prototype as unknown as { getBoundingClientRect?: unknown }).getBoundingClientRect;
  delete (HTMLElement.prototype as unknown as { scrollHeight?: unknown }).scrollHeight;
  delete (Element.prototype as unknown as { scrollTo?: unknown }).scrollTo;
}
/**
 * jsdom 不排版：按「视口 800px 高、无审阅下每行 60px、审阅修订下每行 120px」现算行的位置。
 * 行在滚动区里的纵向位置取自虚拟列表写在行上的 translateY，再减去滚动区已经滚过的距离。
 */
function installRects() {
  Object.defineProperty(HTMLElement.prototype, "getBoundingClientRect", {
    configurable: true,
    value(this: HTMLElement) {
      const box = (top: number, height: number) => {
        const rect = { top, bottom: top + height, left: 0, right: 1200, width: 1200, height, x: 0, y: top };
        return { ...rect, toJSON: () => rect } as DOMRect;
      };
      if (this.classList.contains("scroll-area")) return box(0, 800);
      if (!this.dataset.blockId) return box(0, 0);
      const at = Number(/translateY\(([\d.]+)px\)/.exec(this.style.transform)?.[1] ?? 0)
        - (this.closest(".scroll-area")?.scrollTop ?? 0);
      return box(at, this.querySelector('[data-testid="step-rich-preview"][data-mode="review"]') ? 120 : 60);
    },
  });
  // 虚拟列表按 scrollHeight - clientHeight 算可滚动的上限：内容高度就是列表容器上写着的总高度。
  Object.defineProperty(HTMLElement.prototype, "scrollHeight", {
    configurable: true,
    get(this: HTMLElement) {
      if (!this.classList.contains("scroll-area")) return 0;
      return parseFloat((this.firstElementChild as HTMLElement | null)?.style.height ?? "0") || 0;
    },
  });
}

type Watched = { target: Element; callback: ResizeObserverCallback };
/** 记下虚拟列表登记要监听的行，测试里手动通知一次，相当于浏览器排版后 ResizeObserver 报告新尺寸。 */
function installResizeObserver() {
  const watched: Watched[] = [];
  vi.stubGlobal("ResizeObserver", class {
    constructor(private callback: ResizeObserverCallback) {}
    observe(target: Element) { watched.push({ target, callback: (this as unknown as { callback: ResizeObserverCallback }).callback }); }
    unobserve() {}
    disconnect() {}
  });
  return {
    resize: () => {
      for (const { target, callback } of watched.splice(0)) {
        const rect = target.getBoundingClientRect();
        callback([{ target, contentRect: rect, borderBoxSize: [{ blockSize: rect.height, inlineSize: rect.width }] } as unknown as ResizeObserverEntry],
          { observe() {}, unobserve() {}, disconnect() {} } as unknown as ResizeObserver);
      }
    },
  };
}

async function openPage() {
  const utils = render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TooltipProvider>
       <ToastProvider>
        <MemoryRouter initialEntries={[unitPath("w", "w1", UNIT)]}>
          <Routes>
            <Route path="/w/:wid/*" element={<WorkspacePage />} />
          </Routes>
        </MemoryRouter>
       </ToastProvider>
      </TooltipProvider>
    </QueryClientProvider>,
  );
  await waitFor(() => expect(utils.container.querySelector(".cm-editor")).toBeTruthy());
  return utils;
}

function editorView(container: HTMLElement): EditorView {
  const view = EditorView.findFromDOM(container.querySelector(".cm-editor") as HTMLElement);
  if (!view) throw new Error("页面里没有找到编辑器实例");
  return view;
}
const editorText = (container: HTMLElement) => editorView(container).state.doc.toString();
/** 在激活段末尾输入：走 CodeMirror 自己的 dispatch，与真实键入走同一条更新链路。 */
const typeAtEnd = (container: HTMLElement, text: string) => {
  const view = editorView(container);
  view.dispatch({ changes: { from: view.state.doc.length, insert: text } });
};
const bar = () => {
  const element = screen.getByTestId("step-bar");
  return element.dataset.step + "/" + element.dataset.mode;
};

describe("revealShift", () => {
  it("leaves a row that is already fully visible alone", () => {
    expect(revealShift(0, 120, 800)).toBe(0);
    expect(revealShift(300, 120, 800)).toBe(0);
    expect(revealShift(680, 120, 800)).toBe(0);
  });
  it("scrolls down just enough when the row runs past the bottom of the viewport", () => {
    expect(revealShift(780, 120, 800)).toBe(100);
  });
  it("scrolls back up to bring a row that is cut off at the top into view", () => {
    expect(revealShift(-40, 120, 800)).toBe(-40);
  });
  it("aligns the beginning of a row that is taller than the viewport with the top of the viewport", () => {
    expect(revealShift(300, 900, 800)).toBe(300);
    expect(revealShift(-100, 900, 800)).toBe(-100);
  });
});

describe("WorkspacePage · switching step or view mode", () => {
  beforeEach(() => {
    puts.length = 0;
    savedDrafts = [];
    unitReply = unit;
    putReply = { status: 200 };
    putGate = null;
    useUi.setState({ previewStep: "final", reviewViewMode: "clean", drawerOpen: false, lang: "zh" });
    installFetch();
    installLayout();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    restoreLayout();
  });

  it("saves the draft before leaving 审阅成品 for a history step, and restores it on the way back", async () => {
    const { container } = await openPage();
    typeAtEnd(container, " E2E typed before switching.");
    expect(editorText(container).endsWith(" E2E typed before switching.")).toBe(true);

    fireEvent.click(screen.getByTestId("step-tab-step3"));
    await waitFor(() => expect(bar()).toBe("step3/clean"));
    expect(puts).toHaveLength(1);
    expect(puts[0].body.text).toBe(STEP4 + " E2E typed before switching.");
    // 历史步骤只读：编辑器卸载，正文换成下划线标注的快照。
    expect(container.querySelector(".cm-editor")).toBeNull();
    expect(container.querySelector('[data-testid="step-rich-preview"]')).toBeTruthy();
    expect(screen.getByTestId("step-hint").textContent).toContain("当前视图：Step 3 易读性（历史快照只读）");

    fireEvent.click(screen.getByTestId("step-tab-final"));
    await waitFor(() => expect(bar()).toBe("final/clean"));
    await waitFor(() => expect(container.querySelector(".cm-editor")).toBeTruthy());
    expect(editorText(container)).toBe(STEP4 + " E2E typed before switching.");
    // 不触发与切换无关的额外写请求。
    expect(puts).toHaveLength(1);
  });

  it("saves before switching to 审阅修订 too", async () => {
    const { container } = await openPage();
    typeAtEnd(container, " before review.");
    fireEvent.click(screen.getByTestId("step-mode-review"));
    await waitFor(() => expect(bar()).toBe("final/review"));
    expect(puts).toHaveLength(1);
    expect(puts[0].body.text).toBe(STEP4 + " before review.");
    expect(container.querySelector(".cm-editor")).toBeNull();
    // 刚输入的那段以新文块的形式出现在行内 Diff 与摘要卡里。
    expect([...container.querySelectorAll(".step-ins")].some((node) => node.textContent === "before review.")).toBe(true);
    expect(container.querySelector('[data-testid="step-card"]')).toBeTruthy();
  });

  it("does not save or switch when the same view is requested again", async () => {
    const { container } = await openPage();
    typeAtEnd(container, " unchanged.");
    fireEvent.click(screen.getByTestId("step-mode-clean"));
    fireEvent.click(screen.getByTestId("step-tab-final"));
    expect(puts).toHaveLength(0);
    expect(bar()).toBe("final/clean");
  });

  it("stays in the editing state when the save is refused with a conflict, and keeps every character", async () => {
    putReply = { status: 409, error: { code: "draft_conflict", message: "草稿冲突", details: conflictDetails } };
    const { container } = await openPage();
    typeAtEnd(container, " E2E must not vanish.");
    fireEvent.click(screen.getByTestId("step-tab-step3"));
    await waitFor(() => expect(screen.getByTestId("conflict-modal")).toBeTruthy());
    // 落库失败：步骤与模式都没变，编辑器还在，改稿一字不丢。
    expect(bar()).toBe("final/clean");
    expect(container.querySelector(".cm-editor")).toBeTruthy();
    expect(editorText(container)).toBe(STEP4 + " E2E must not vanish.");
    expect(puts).toHaveLength(1);
  });

  it("stays put on any other save failure and surfaces the error", async () => {
    putReply = { status: 503, error: { code: "engine_offline", message: "引擎不可用" } };
    const { container } = await openPage();
    typeAtEnd(container, " keep me.");
    fireEvent.click(screen.getByTestId("step-mode-review"));
    await waitFor(() => expect(puts).toHaveLength(1));
    await waitFor(() => expect(document.body.textContent).toContain("引擎不可用"));
    expect(bar()).toBe("final/clean");
    expect(editorText(container)).toBe(STEP4 + " keep me.");
  });

  // 第 13 块在无审阅下顶在 720px：重测后仍在渲染范围内，走锚点还原 + 补滚；第 14 块顶在 780px：行高翻倍后被
  // 虚拟列表裁出渲染范围，走 scrollToIndex 兜底。两块最后都整段贴着视口下沿（行顶 680px）。
  it.each([["U01-P0013", 12, 760], ["U01-P0014", 13, 880]])(
    "locates %s after the popover switches it to 审阅修订", async (blockId, index, scrolled) => {
      unitReply = { ...unit, blocks: Array.from({ length: 40 }, (_, at) => makeBlock("U01-P" + String(at + 1).padStart(4, "0"), at + 1)) };
      installRects();
      const observer = installResizeObserver();
      // jsdom 没有 scrollTo：按浏览器的即时滚动语义补一个，直接落 scrollTop。
      Object.defineProperty(Element.prototype, "scrollTo", {
        configurable: true, writable: true,
        value(this: Element, options?: ScrollToOptions | number) {
          if (typeof options === "object" && options) this.scrollTop = options.top ?? this.scrollTop;
        },
      });
      const { container } = await openPage();
      fireEvent.click(screen.getByTestId("step-tab-step3"));
      await waitFor(() => expect(bar()).toBe("step3/clean"));
      const selector = '[data-block-id="' + blockId + '"]';
      const row = container.querySelector<HTMLElement>(selector);
      if (!row) throw new Error(blockId + " 没有渲染出来");
      // 夹具自检：这一块顶在 60 × 序号的位置，切到审阅修订后行高翻倍。
      expect(row.getBoundingClientRect().top).toBe(60 * index);
      const mark = row.querySelector<HTMLElement>('[data-testid="step-mark"]');
      if (!mark) throw new Error(blockId + " 没有改动标记");
      fireEvent.doubleClick(mark);
      // 双击选中的片段要有选中底色。
      expect(mark.dataset.selected).toBe("true");
      fireEvent.click(await screen.findByTestId("step-popover-review"));
      await waitFor(() => expect(bar()).toBe("step3/review"));
      observer.resize();
      const stage = container.querySelector<HTMLElement>(".scroll-area");
      if (!stage) throw new Error("页面里没有滚动区");
      await waitFor(() => expect(stage.scrollTop).toBe(scrolled));
      fireEvent.scroll(stage);                 // 浏览器里滚动会通知虚拟列表重排渲染范围
      await waitFor(() => {
        const rect = container.querySelector(selector)?.getBoundingClientRect();
        expect(rect).toBeTruthy();
        expect(rect!.top).toBeGreaterThanOrEqual(0);
        expect(rect!.bottom).toBeLessThanOrEqual(800);
      });
      // 定位的那一段不是激活段：它的摘要卡本来是折叠的，现在展开。
      expect(container.querySelector(selector + ' [data-testid="step-card"]')?.getAttribute("data-open")).toBe("true");
      expect(container.querySelector(".cm-editor")).toBeNull();
    });

  it("falls back to 审阅成品 when the selected step is missing from the unit", async () => {
    const legacy: UnitWorkspace = {
      ...unit, available_steps: ["step3", "step4"],
      blocks: blocks.map((block) => ({ ...block, steps: { step3: snapshot("step3", STEP3), step4: snapshot("step4", STEP4) } })),
    };
    unitReply = legacy;
    const { container } = await openPage();
    // 同一个工作区里换到缺步的章节：所选的 Step 2 在这一章没有产物。
    useUi.setState({ previewStep: "step2" });
    expect(bar()).toBe("final/clean");
    expect((screen.getByTestId("step-tab-step2") as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId("step-tab-step3") as HTMLButtonElement).disabled).toBe(false);
    expect(container.querySelector(".cm-editor")).toBeTruthy();
  });

  it("goes back to 审阅成品 whenever the workspace is (re)opened", async () => {
    useUi.setState({ previewStep: "step3" });
    const first = await openPage();
    expect(bar()).toBe("final/clean");
    expect(useUi.getState().previewStep).toBe("final");

    fireEvent.click(screen.getByTestId("step-tab-step3"));
    await waitFor(() => expect(bar()).toBe("step3/clean"));
    first.unmount();                      // 离开工作区页面（比如回到审校计划）
    expect(useUi.getState().previewStep).toBe("final");
    await openPage();                     // 再进来
    expect(bar()).toBe("final/clean");
  });

  it("lands on the view asked for last when shortcuts are pressed while the draft is still saving", async () => {
    let release!: () => void;
    putGate = new Promise<void>((resolve) => { release = resolve; });
    const { container } = await openPage();
    typeAtEnd(container, " typed.");
    fireEvent.keyDown(window, { key: "3", code: "Digit3", altKey: true });
    fireEvent.keyDown(window, { key: "4", code: "Digit4", altKey: true });
    await waitFor(() => expect(puts).toHaveLength(1));
    expect(bar()).toBe("final/clean");    // 落盘没回来之前不切
    release();
    await waitFor(() => expect(bar()).toBe("step4/clean"));
  });

  it("stays on 审阅成品 when the user switches back while the draft is still saving", async () => {
    let release!: () => void;
    putGate = new Promise<void>((resolve) => { release = resolve; });
    const { container } = await openPage();
    typeAtEnd(container, " typed.");
    fireEvent.keyDown(window, { key: "3", code: "Digit3", altKey: true });
    fireEvent.keyDown(window, { key: "5", code: "Digit5", altKey: true });
    await waitFor(() => expect(puts).toHaveLength(1));
    release();
    await waitFor(() => expect(document.body.textContent).not.toMatch(/保存中|有未同步修改/));
    expect(bar()).toBe("final/clean");
    expect(container.querySelector(".cm-editor")).toBeTruthy();
    expect(editorText(container)).toBe(STEP4 + " typed.");
  });

  it("toggles the view mode back when Alt+V is pressed twice while the draft is still saving", async () => {
    let release!: () => void;
    putGate = new Promise<void>((resolve) => { release = resolve; });
    const { container } = await openPage();
    typeAtEnd(container, " typed.");
    fireEvent.keyDown(window, { key: "v", code: "KeyV", altKey: true });
    fireEvent.keyDown(window, { key: "v", code: "KeyV", altKey: true });
    await waitFor(() => expect(puts).toHaveLength(1));
    release();
    await waitFor(() => expect(document.body.textContent).not.toMatch(/保存中|有未同步修改/));
    expect(bar()).toBe("final/clean");
    expect(container.querySelector(".cm-editor")).toBeTruthy();
  });

  it("switches with Alt+1～5 / Alt+V, including from inside the editor, but never while composing", async () => {
    const { container } = await openPage();
    fireEvent.keyDown(window, { key: "3", code: "Digit3", altKey: true });
    await waitFor(() => expect(bar()).toBe("step3/clean"));
    fireEvent.keyDown(window, { key: "v", code: "KeyV", altKey: true });
    await waitFor(() => expect(bar()).toBe("step3/review"));
    fireEvent.keyDown(window, { key: "5", code: "Digit5", altKey: true });
    await waitFor(() => expect(bar()).toBe("final/review"));
    fireEvent.keyDown(window, { key: "v", code: "KeyV", altKey: true });
    await waitFor(() => expect(container.querySelector(".cm-editor")).toBeTruthy());

    // 焦点在正文编辑器里也能切（改稿途中一键看差异）……
    typeAtEnd(container, " typed.");
    const content = container.querySelector(".cm-content") as HTMLElement;
    fireEvent.keyDown(content, { key: "v", code: "KeyV", altKey: true });
    await waitFor(() => expect(bar()).toBe("final/review"));
    // ……但组字期间不触发，按键原样留给输入法。
    const composing = new KeyboardEvent("keydown", { key: "3", code: "Digit3", altKey: true, isComposing: true, bubbles: true });
    content.dispatchEvent(composing);
    expect(composing.defaultPrevented).toBe(false);
    expect(bar()).toBe("final/review");
  });
});
