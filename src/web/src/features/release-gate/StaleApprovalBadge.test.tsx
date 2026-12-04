import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { releaseApi } from "../../api/m4";
import { useUi } from "../../store/ui";
import { StaleApprovalBadge } from "./StaleApprovalBadge";

vi.mock("../../api/m4", () => ({
  releaseApi: { status: vi.fn() },
}));

describe("StaleApprovalBadge", () => {
  beforeEach(() => {
    vi.mocked(releaseApi.status).mockReset();
    useUi.setState({ lastWorkspace: "w1", lang: "zh" });
  });

  it("多个长目标名折叠为计数，完整列表保留在提示和无障碍名称中", async () => {
    const names = ["卷一·一个特别长的发布目标名称", "卷二·另一个特别长的发布目标名称", "卷三·第三个发布目标名称"];
    vi.mocked(releaseApi.status).mockResolvedValue({
      targets: names.map((key) => ({ key, stale: true })),
    } as never);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter>
          <StaleApprovalBadge />
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const link = await waitFor(() => screen.getByTestId("stale-approval"));
    expect(link.textContent).toBe("旧批准已失效：3");
    expect(link.textContent).not.toContain(names[0]);
    expect(link).toHaveAttribute("title", `旧批准已失效：${names.join("、")}`);
    expect(link).toHaveAttribute("aria-label", `旧批准已失效：${names.join("、")}`);
    expect(link).toHaveAttribute("href", "/release/w1");
  });
});
