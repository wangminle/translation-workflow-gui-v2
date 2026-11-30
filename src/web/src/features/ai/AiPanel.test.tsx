import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { aiApi } from "../../api/m4";
import { ToastProvider } from "../../components/ui";
import { AiPanel, AlignmentEditor } from "./AiPanel";

vi.mock("../../api/m4", () => ({
  aiApi: {
    endpoint: { status: vi.fn(), unlock: vi.fn(), lock: vi.fn() },
    marks: { list: vi.fn(), set: vi.fn(), clear: vi.fn() },
    proposals: { list: vi.fn(), request: vi.fn(), adopt: vi.fn(), discard: vi.fn() },
    alignment: { suggest: vi.fn(), confirm: vi.fn(), clear: vi.fn() },
  },
}));

function renderEditor(cn: string[], en: string[]) {
  return render(
    <ToastProvider>
      <AlignmentEditor wid="w1" unitId="卷一/章一" blockId="P0001" cn={cn} en={en}
        endpoint="test" proposals={[]} onChanged={vi.fn()} />
    </ToastProvider>,
  );
}

describe("AlignmentEditor", () => {
  it("任一侧没有句子时给出明确提示而不是越界崩溃", () => {
    renderEditor([], ["Only English remains."]);
    expect(screen.getByTestId("alignment-editor")).toBeTruthy();
    expect(screen.getByText(/缺少中文或英文句子/)).toBeTruthy();
    // 无法合法分组时确认按钮必须不可用。
    expect((screen.getByRole("button", { name: "确认这组句组对齐" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("两侧都有句子时生成默认一一对应分组", () => {
    renderEditor(["第一句。", "第二句。"], ["First.", "Second."]);
    expect(screen.queryByText(/缺少中文或英文句子/)).toBeNull();
    expect(screen.getByText(/S1 ↔ E1/)).toBeTruthy();
    expect(screen.getByText(/S2 ↔ E2/)).toBeTruthy();
  });
});

describe("AiPanel 的句组重对齐", () => {
  it("编辑器按生效句列（草稿切句）渲染，而不是磁盘 Step4 的句子", () => {
    // 把一句拆成两句并保存后：磁盘仍是一句，草稿是两句；确认接口按两句校验。
    vi.mocked(aiApi.endpoint.status).mockResolvedValue({
      production_unlocked: false, unlocked_by: "", unlocked_reason: "", unlocked_until: "",
      confirm_phrase: "解锁正式端点",
    });
    vi.mocked(aiApi.proposals.list).mockResolvedValue([]);
    const block = {
      id: "U01-P0004", cn: "甲。乙。", en: "One. Two.", output_version: "ov-3", draft_rev: 1,
      cn_sentences: ["甲。", "乙。"], en_sentences: ["One. Two."],
      effective_en_sentences: ["One.", "Two."],
      opinions: [],
    };
    render(
      <QueryClientProvider client={new QueryClient()}>
        <ToastProvider>
          <AiPanel wid="w1" unitId="卷一/章一" block={block} track="ledger" marked={false}
            markKind="" guard={false} pendingAlign onChanged={vi.fn()} />
        </ToastProvider>
      </QueryClientProvider>,
    );
    expect(screen.getByText("Two.")).toBeTruthy();
    expect(screen.getByText(/S2 ↔ E2/)).toBeTruthy();
    expect(screen.queryByText(/S2 ↔ E1/)).toBeNull();
  });
});
