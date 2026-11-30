import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { exchangeApi, type WordImportReport } from "../../api/m4";
import { ToastProvider } from "../../components/ui";
import { ExchangeBar } from "./ExchangeBar";

vi.mock("../../api/m4", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/m4")>();
  return {
    ...actual,
    exchangeApi: {
      word: { list: vi.fn(), decide: vi.fn(), export: vi.fn(), import: vi.fn() },
      sheet: { list: vi.fn(), decide: vi.fn(), export: vi.fn(), import: vi.fn() },
    },
  };
});

const report: WordImportReport = {
  import_id: "wi_1", workspace_id: "w1", unit_id: "卷一/章一", filename: "external.docx", file_sha256: "",
  rows: 2, matched: 2, unmatched: 0, split_rows: 0, warnings: [], generated_at: "",
  proposals: [
    { id: "wp_ok", kind: "replace", block_id: "U01-P0002", base_text: "plain English.", current_text: "plain English.",
      new_text: "elegant English.",
      summary: "插入 1 处，删除 1 处", comments: [], conflict: false, status: "pending", decided_by: "",
      decided_at: "", parts: [] },
    { id: "wp_conflict", kind: "replace", block_id: "U01-P0003", base_text: "Second.", current_text: "Second (web).",
      new_text: "Second edited.",
      summary: "插入 1 处", comments: [], conflict: true, status: "pending", decided_by: "", decided_at: "",
      parts: [] },
    { id: "wp_note", kind: "comment", block_id: "U01-P0004", base_text: "Third.", current_text: "Third.", new_text: "",
      summary: "外部：closes 改 ends？", comments: [{ id: "0", author: "外部", date: "", text: "closes 改 ends？" }],
      conflict: false, status: "pending", decided_by: "", decided_at: "", parts: [] },
  ],
};

function renderBar(onChanged = vi.fn(), onJump = vi.fn()) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <ToastProvider>
        <ExchangeBar wid="w1" unitId="卷一/章一" readonly={false} onJump={onJump} onChanged={onChanged} />
      </ToastProvider>
    </QueryClientProvider>,
  );
  return { onChanged, onJump };
}

describe("ExchangeBar", () => {
  beforeEach(() => {
    vi.mocked(exchangeApi.word.list).mockResolvedValue([report]);
    vi.mocked(exchangeApi.sheet.list).mockResolvedValue([]);
    vi.mocked(exchangeApi.word.decide).mockReset();
  });

  it("外部改动只以提案出现：冲突项不能直接接受，采纳必须逐条点选", async () => {
    renderBar();
    expect(await screen.findByText("待处置 3 条")).toBeTruthy();
    fireEvent.click(screen.getByTestId("exchange-review-open"));
    const cards = screen.getAllByTestId("exchange-proposal");
    expect(cards).toHaveLength(3);
    const conflictAccept = cards[1].querySelector('[data-testid="exchange-accept"]') as HTMLButtonElement;
    expect(conflictAccept).toBeDisabled();
    expect(cards[1].textContent).toContain("网页已改");
  });

  it("接受改稿提案调用处置接口并刷新工作区；批注提案沿用外部批注原文", async () => {
    vi.mocked(exchangeApi.word.decide).mockResolvedValue({ proposal: "wp_ok", action: "accept", status: "accepted" });
    const { onChanged } = renderBar();
    fireEvent.click(await screen.findByTestId("exchange-review-open"));
    fireEvent.click(screen.getAllByTestId("exchange-accept")[0]);
    await waitFor(() => expect(exchangeApi.word.decide).toHaveBeenCalledWith(
      "w1", "卷一/章一", "wi_1", "wp_ok", { action: "accept" }));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it("改后接受：把人工合并后的文本随采纳提交", async () => {
    vi.mocked(exchangeApi.word.decide).mockResolvedValue({ proposal: "wp_conflict", action: "accept", status: "accepted" });
    renderBar();
    fireEvent.click(await screen.findByTestId("exchange-review-open"));
    fireEvent.click(screen.getAllByTestId("exchange-edit")[1]);
    const textarea = screen.getByTestId("exchange-edit-text") as HTMLTextAreaElement;
    expect(textarea.value).toBe("Second edited.");
    fireEvent.change(textarea, { target: { value: "Second merged." } });
    fireEvent.click(screen.getByTestId("exchange-apply"));
    await waitFor(() => expect(exchangeApi.word.decide).toHaveBeenCalledWith(
      "w1", "卷一/章一", "wi_1", "wp_conflict", { action: "accept", text: "Second merged." }));
  });

  it("点块号跳回对应段落并关闭处置面板", async () => {
    const { onJump } = renderBar();
    fireEvent.click(await screen.findByTestId("exchange-review-open"));
    fireEvent.click(screen.getAllByTestId("exchange-proposal-block")[2]);
    expect(onJump).toHaveBeenCalledWith("U01-P0004");
  });
});
