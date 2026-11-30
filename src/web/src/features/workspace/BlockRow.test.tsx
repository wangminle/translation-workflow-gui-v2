import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Block } from "../../api/types";
import { logMetric } from "../../lib/metrics";
import { BlockRow } from "./BlockRow";

vi.mock("../../lib/metrics", () => ({ logMetric: vi.fn() }));

const block: Block = {
  id: "U01-P0002", seq: 1, kind: "body", cn: "第一段中文。",
  en: "The quick brown fox jumps.", en_step3: "A quick brown fox jumps.",
  en_spans: [], cn_sentences: ["第一段中文。"], en_sentences: ["The quick brown fox jumps."],
  groups: [{ cn_ids: [1], en_ids: [1], cn_text: "第一段中文。",
             en_text: "The quick brown fox jumps.", status: "exact", ratio: "1:1" }],
  align_status: "ok", origin_page: 2, fingerprint: "fp", output_version: "ov",
  opinions: [
    { id: "o1", block_id: "U01-P0002", e_id: "E1", code: "1.1.1", layer: 1, severity: "redline",
      reason: "1.1.1 原意完整性", note: "note", problem_span: "quick", before: "", after: "",
      apply_result: "applied", requires_explicit: true, patch_rejected: false },
  ],
  confirmed: false, parked: false, has_draft: false, draft_rev: 0, state: "blocked", stale_reasons: ["锁住：1 条红线意见未决定"],
};

function renderRow(overrides: Partial<Block> = {}, props: Partial<Parameters<typeof BlockRow>[0]> = {}) {
  return render(
    <BlockRow
      block={{ ...block, ...overrides }}
      active={false}
      readonly={false}
      reading={false}
      expanded={false}
      sentenceOpen={false}
      text={block.en}
      dirty={false}
      saveState="idle"
      glossary={[]}
      showStep3={false}
      onActivate={vi.fn()}
      onToggleExpand={vi.fn()}
      onToggleSentence={vi.fn()}
      onChange={vi.fn()}
      onBlur={vi.fn()}
      onOpenGuard={vi.fn()}
      onOpenOpinions={vi.fn()}
      onOpenPdf={vi.fn()}
      {...props}
    />,
  );
}

describe("BlockRow", () => {
  it("test_i13_exposes_status_as_text_not_colour_only", () => {
    renderRow({ confirmed: true, state: "confirmed" });
    expect(screen.getByText("已确认")).toBeTruthy();
    const status = screen.getByText("✓");
    expect(status).toBeTruthy();
  });

  it("collapses confirmed blocks into a single summary line", () => {
    const { container } = renderRow({ confirmed: true, state: "confirmed" });
    expect(container.querySelector(".block-row")).toBeNull();
    expect(container.textContent).toContain("U01-P0002");
  });

  it("shows alignment pending and guard badges with text", () => {
    renderRow({ align_status: "pending", align_reason: "无句组证据" });
    expect(screen.getByText("句级对齐待核验")).toBeTruthy();
  });

  it("renders sentence group badges and five-column table when opened", () => {
    renderRow({}, { sentenceOpen: true });
    expect(screen.getByText(/S1 ↔ E1/)).toBeTruthy();
    expect(screen.getByText("中文句")).toBeTruthy();
  });

  it("shows current text in the Step4 column, not Step3 again", () => {
    renderRow({
      en_sentences: ["The current edited sentence."],
      groups: [{ cn_ids: [1], en_ids: [1], cn_text: "第一段中文。",
                 en_text: "The step three sentence.", status: "exact", ratio: "1:1" }],
    }, { sentenceOpen: true });
    const table = document.querySelector(".sentence-table") as HTMLTableElement;
    const row = table.querySelectorAll("tbody tr")[0];
    const cells = row.querySelectorAll("td");
    expect(cells[1].textContent).toContain("The step three sentence.");
    expect(cells[2].textContent).toContain("The current edited sentence.");
  });

  it("test_i13_every_coloured_indicator_has_text_or_accessible_label", () => {
    const { container } = renderRow({
      has_draft: true, parked: true, align_status: "pending", align_reason: "句级对齐待核验",
      stale_reasons: ["因草稿修改导致原确认失效"],
    }, {
      active: true, readonly: true, dirty: true,
      qc: { findings: [{ code: "QC-1", message: "术语不一致", severity: "error", suggestion: "改用术语表译名" }],
            error_count: 1, warn_count: 0, blocked: false, elapsed_ms: 1 } as never,
    });
    // 状态文字都必须直接可见。
    for (const label of ["草稿", "等待答复", "有未同步修改", "句级对齐待核验", "因草稿修改导致原确认失效", "错误 1", "QC-1"]) {
      expect(container.textContent).toContain(label);
    }
    // 通用规则：所有带颜色的指示元素都必须有可见文字或 title / aria-label。
    const indicators = container.querySelectorAll(
      ".badge, .sentence-badge, .term-applied, .term-missing, [data-confirmed]");
    expect(indicators.length).toBeGreaterThan(3);
    indicators.forEach((el) => {
      const accessible = el.textContent?.trim() || el.getAttribute("title") || el.getAttribute("aria-label");
      expect(accessible).toBeTruthy();
    });
  });

  it("does not mount an editor while inactive", () => {
    const { container } = renderRow();
    expect(container.querySelector(".cm-editor")).toBeNull();
  });

  it("logs qc.dismiss_rate when the reviewer ignores or keeps a finding", () => {
    vi.mocked(logMetric).mockClear();
    const qc = {
      findings: [
        { code: "Q010", level: "warn" as const, message: "术语未落实",
          span: [0, 4] as [number, number], before: "", suggestion: "改用术语", rule: "Q010" },
        { code: "Q014", level: "warn" as const, message: "段末缺少句末标点",
          span: [10, 12] as [number, number], before: "", suggestion: "补标点", rule: "Q014" },
      ],
      error_count: 0, warn_count: 2, blocked: false, elapsed_ms: 1,
    };
    renderRow({}, { active: true, qc });
    fireEvent.click(screen.getAllByText("忽略")[0]);
    expect(logMetric).toHaveBeenCalledWith("qc.dismiss_rate", 100,
      expect.objectContaining({ code: "Q010", decision: "dismiss" }));
    expect(screen.getByText("已忽略")).toBeTruthy();
    fireEvent.click(screen.getByText("保留"));
    expect(logMetric).toHaveBeenCalledWith("qc.dismiss_rate", 0,
      expect.objectContaining({ code: "Q014", decision: "keep" }));
    expect(screen.getByText("已保留")).toBeTruthy();
  });
});
