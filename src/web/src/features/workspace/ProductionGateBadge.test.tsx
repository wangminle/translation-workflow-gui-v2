import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../../api/client";
import { ProductionGateBadge } from "./ProductionGateBadge";

vi.mock("../../api/client", () => ({
  api: { productionStatus: vi.fn(), productionUnlock: vi.fn(), productionLock: vi.fn() },
}));

const unit = { batch_kind: "production" } as never;

function renderGate() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <ProductionGateBadge wid="w1" unit={unit} readonly={false} />
    </QueryClientProvider>,
  );
}

describe("ProductionGateBadge", () => {
  beforeEach(() => {
    vi.mocked(api.productionStatus).mockReset();
  });

  it("管理员开关关闭时显示关闭原因，不提供解锁入口", async () => {
    vi.mocked(api.productionStatus).mockResolvedValue({
      admin_enabled: false, unlocked: false, unlocked_by: "", unlocked_reason: "",
      unlocked_until: "", confirm_phrase: "解锁生产写入", production_roots: ["/p/7-成果输出"],
      locked_reason: "管理员未开启生产写入开关（allow_production_write=false）",
    });
    renderGate();
    await waitFor(() => expect(screen.getByText("管理员关闭")).toBeTruthy());
    expect(screen.queryByText("解锁生产写入")).toBeNull();
  });

  it("管理员已开启但未解锁时显示已锁与解锁按钮", async () => {
    vi.mocked(api.productionStatus).mockResolvedValue({
      admin_enabled: true, unlocked: false, unlocked_by: "", unlocked_reason: "",
      unlocked_until: "", confirm_phrase: "解锁生产写入", production_roots: ["/p/7-成果输出"],
      locked_reason: "生产写入默认锁定",
    });
    renderGate();
    await waitFor(() => expect(screen.getByText("已锁")).toBeTruthy());
    expect(screen.getByText("解锁生产写入")).toBeTruthy();
  });

  it("测试批次不显示生产写入状态条", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={client}>
        <ProductionGateBadge wid="w1" unit={{ batch_kind: "test" } as never} readonly={false} />
      </QueryClientProvider>,
    );
    expect(container.textContent).toBe("");
    expect(api.productionStatus).not.toHaveBeenCalled();
  });

  it("首页全局内嵌模式无单元也显示状态，且不带真相条分隔符", async () => {
    vi.mocked(api.productionStatus).mockResolvedValue({
      admin_enabled: true, unlocked: false, unlocked_by: "", unlocked_reason: "",
      unlocked_until: "", confirm_phrase: "解锁生产写入", production_roots: ["/p/7-成果输出"],
      locked_reason: "生产写入默认锁定",
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={client}>
        <ProductionGateBadge wid="" global inline />
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.getByText("已锁")).toBeTruthy());
    expect(container.querySelector(".truth-sep")).toBeNull();
    expect(screen.getByTestId("production-gate")).toBeTruthy();
  });
});