import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api/client";
import { EngineBadge, VersionPlate } from "./App";
import { AppStatusBar, StatusBarProvider, StatusBarSlot } from "./components/StatusBar";
import { TooltipProvider } from "./components/ui";
import { useUi } from "./store/ui";

vi.mock("./api/client", () => ({
  api: { health: vi.fn() },
}));

function renderWithProviders(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <TooltipProvider>{ui}</TooltipProvider>
    </QueryClientProvider>,
  );
}

describe("VersionPlate", () => {
  beforeEach(() => {
    vi.mocked(api.health).mockReset();
    useUi.setState({ lang: "zh" });
  });

  it("renders outer 版本 label with two independent engine and GUI version slots", async () => {
    vi.mocked(api.health).mockResolvedValue({
      version: "0.2.2",
      engine: { available: true, readonly: true, version: "V0.3.3", expected: "V0.3.2" },
    } as never);

    renderWithProviders(<VersionPlate />);

    expect(await screen.findByTestId("version-plate-title")).toHaveTextContent("版本");
    await waitFor(() => {
      expect(screen.getByTestId("engine-version").textContent).toBe("引擎：0.3.3");
      expect(screen.getByTestId("app-version").textContent).toBe("GUI：0.2.2");
    });
  });

  it("switches version plate labels cleanly in English mode", async () => {
    useUi.setState({ lang: "en" });
    vi.mocked(api.health).mockResolvedValue({
      version: "0.2.2",
      engine: { available: true, readonly: false, version: "V0.3.3" },
    } as never);

    renderWithProviders(<VersionPlate />);

    expect(await screen.findByTestId("version-plate-title")).toHaveTextContent("Version");
    await waitFor(() => {
      expect(screen.getByTestId("engine-version").textContent).toBe("Engine: 0.3.3");
      expect(screen.getByTestId("app-version").textContent).toBe("GUI: 0.2.2");
    });
  });
});

describe("EngineBadge & AppStatusBar", () => {
  beforeEach(() => {
    vi.mocked(api.health).mockReset();
    useUi.setState({ lang: "zh" });
  });

  it("shows inactive read-only state with compact label in status bar", async () => {
    vi.mocked(api.health).mockResolvedValue({
      engine: { available: true, readonly: true, reason: "流水线版本不匹配", version: "V0.3.3" },
    } as never);
    renderWithProviders(<EngineBadge />);

    const badge = await screen.findByTestId("engine-status");
    await waitFor(() => {
      expect(badge.getAttribute("data-engine-state")).toBe("readonly");
      expect(badge.querySelector(".engine-status-full")?.textContent).toBe("引擎：未激活（只读降级）");
      expect(badge.querySelector(".engine-status-compact")?.textContent).toBe("只读降级");
    });
  });

  it("shows active state when engine is available and writable", async () => {
    vi.mocked(api.health).mockResolvedValue({
      engine: { available: true, readonly: false, version: "V0.3.3" },
    } as never);
    renderWithProviders(<EngineBadge />);

    const badge = await screen.findByTestId("engine-status");
    await waitFor(() => {
      expect(badge.getAttribute("data-engine-state")).toBe("active");
      expect(badge.querySelector(".engine-status-full")?.textContent).toBe("引擎：已激活");
      expect(badge.querySelector(".engine-status-compact")?.textContent).toBe("已激活");
    });
  });

  it("shows offline state when engine is unavailable", async () => {
    vi.mocked(api.health).mockResolvedValue({
      engine: { available: false, readonly: true, reason: "流水线仓库不可用" },
    } as never);
    renderWithProviders(<EngineBadge />);

    const badge = await screen.findByTestId("engine-status");
    await waitFor(() => {
      expect(badge.getAttribute("data-engine-state")).toBe("offline");
      expect(badge.querySelector(".engine-status-full")?.textContent).toBe("引擎：未激活（不可用）");
      expect(badge.querySelector(".engine-status-compact")?.textContent).toBe("未激活");
    });
  });

  it("portals workspace truth items into the single global status bar alongside engine status", async () => {
    vi.mocked(api.health).mockResolvedValue({
      engine: { available: true, readonly: true, reason: "配置 allow_write=false", version: "V0.3.3" },
    } as never);
    renderWithProviders(
      <StatusBarProvider>
        <StatusBarSlot>
          <span className="truth-sep">|</span>
          <span>轨道: ledger</span>
        </StatusBarSlot>
        <AppStatusBar />
      </StatusBarProvider>,
    );

    const bar = await screen.findByTestId("status-bar");
    await waitFor(() => {
      expect(bar.textContent).toContain("引擎：未激活（只读降级）");
      expect(bar.textContent).toContain("轨道: ledger");
    });
    expect(bar.querySelector(".truthbar-reason")).toBeNull();
  });
});
