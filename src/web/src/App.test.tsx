import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api/client";
import { EngineBadge } from "./App";
import { TooltipProvider } from "./components/ui";
import { useUi } from "./store/ui";

vi.mock("./api/client", () => ({
  api: { health: vi.fn() },
}));

describe("EngineBadge", () => {
  beforeEach(() => {
    vi.mocked(api.health).mockReset();
    useUi.setState({ lang: "zh" });
  });

  it("keeps a compact read-only status alongside the full reason-bearing badge", async () => {
    vi.mocked(api.health).mockResolvedValue({
      engine: { readonly: true, reason: "流水线版本不匹配", version: "V0.3.2" },
    } as never);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <TooltipProvider>
          <EngineBadge />
        </TooltipProvider>
      </QueryClientProvider>,
    );
    const badge = await screen.findByTestId("engine-status");
    expect(badge.querySelector(".engine-status-compact")?.textContent).toBe("只读降级");
    await waitFor(() => {
      expect(badge.querySelector(".engine-status-full")?.textContent).toContain("引擎 · 只读降级 · V0.3.2");
    });
  });
});
