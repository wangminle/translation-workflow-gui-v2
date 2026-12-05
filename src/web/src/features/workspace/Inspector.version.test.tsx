import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Block, StepKey, UnitWorkspace } from "../../api/types";
import { TooltipProvider } from "../../components/ui";
import type { PreviewStep } from "../../lib/stepDiff";
import { VersionTab } from "./Inspector";

function makeBlock(steps: Partial<Record<StepKey, string>>): Block {
  return {
    id: "U01-P0001", seq: 1, kind: "body", cn: "中文", en_step3: steps.step3 ?? "", en: steps.step4 ?? "",
    en_spans: [], cn_sentences: [], en_sentences: [], groups: [], align_status: "ok",
    fingerprint: "fp", output_version: "v1", opinions: [], confirmed: false, parked: false,
    has_draft: false, draft_rev: 0, state: "generated", stale_reasons: [],
    steps: Object.fromEntries(Object.entries(steps).map(([key, en]) => [key, {
      step: key, en, available: true, source: "jsonl", output_version: "v1", model: "m", ts: "",
      notes: [], issues: [], related: [],
    }])),
  };
}

// 版本演进只用到章节说明与术语表两个字段。
const unitOf = (glossary: UnitWorkspace["glossary"] = []) =>
  ({ step_notes: {}, glossary }) as unknown as UnitWorkspace;

function renderTab(block: Block, step: PreviewStep, glossary: UnitWorkspace["glossary"] = []) {
  return render(
    <TooltipProvider>
      <VersionTab block={block} unit={unitOf(glossary)} step={step} onSelectStep={vi.fn()} onOpenOpinions={vi.fn()} />
    </TooltipProvider>,
  );
}

describe("Inspector · 版本演进", () => {
  it("shows the missing-base notice once", () => {
    renderTab(makeBlock({ step1: "Only the first draft." }), "step1");
    expect(screen.getAllByText("缺少上一步基准，仅显示本步原文")).toHaveLength(1);
  });

  it("flags a glossary change as a term block inside the drawer, like the main column", () => {
    const block = makeBlock({ step3: "He went to the market.", step4: "He went to the bazaar." });
    const { container } = renderTab(block, "step4", [{
      term: "集市", expected: "bazaar", applied: true, block_ids: [block.id], note: "", suspect_spelling: false,
    }]);
    expect(container.querySelector('.step-ins[data-term="true"]')?.textContent).toBe("bazaar");
  });
});
