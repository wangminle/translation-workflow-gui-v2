import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { attentionApi } from "../../api/m4";
import { AttentionPage } from "./AttentionPage";

vi.mock("../../api/m4", () => ({
  attentionApi: { report: vi.fn() },
}));

const METRICS = [
  { metric: "space.ratio", label: "正文区占比", unit: "%", target: "≥60", n: 2, total: 158, avg: 79, peak: 94.2, value: 79, source: "events" as const },
  { metric: "confirm.keystrokes", label: "单段确认击键数", unit: "次", target: "≤1", n: 5, total: 5, avg: 1, peak: 1, value: 1, source: "events" as const },
  { metric: "scroll.unexpected", label: "非预期滚动位移", unit: "次", target: "0", n: 0, total: 0, avg: 0, peak: 0, value: null, source: "events" as const },
  { metric: "state.unexplained", label: "无解释状态失效", unit: "次", target: "0", n: 0, total: 0, avg: 0, peak: 0, value: 0, source: "derived" as const },
  { metric: "modal.nonconflict", label: "非冲突模态打断", unit: "次", target: "0", n: 0, total: 0, avg: 0, peak: 0, value: null, source: "events" as const },
  { metric: "resume.clicks", label: "续接点击", unit: "次", target: "≤1", n: 1, total: 1, avg: 1, peak: 1, value: 1, source: "events" as const },
  { metric: "throughput.blocks_per_hour", label: "段/小时吞吐", unit: "段", target: "—", n: 0, total: 0, avg: 0, peak: 0, value: 12, source: "derived" as const },
  { metric: "qc.dismiss_rate", label: "质检告警驳回率", unit: "%", target: "—", n: 0, total: 0, avg: 0, peak: 0, value: null, source: "events" as const },
];

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><AttentionPage /></QueryClientProvider>);
}

describe("AttentionPage", () => {
  beforeEach(() => {
    vi.mocked(attentionApi.report).mockResolvedValue({
      since: "2026-11-23T00:00:00+08:00", enabled: true, metrics: METRICS,
      card: Object.fromEntries(METRICS.map((row) => [row.metric, row.value])),
    });
  });

  it("展示 8 项指标、当前值与目标，无样本不虚报为 0", async () => {
    renderPage();
    await waitFor(() => expect(screen.getAllByText("正文区占比").length).toBeGreaterThan(0));
    expect(screen.getAllByText("79%").length).toBeGreaterThan(0);
    expect(screen.getAllByText("非预期滚动位移").length).toBeGreaterThan(0);
    // 无样本的指标显示「—」，而不是 0。
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(3);
    expect(screen.getAllByText(/服务端派生/).length).toBeGreaterThan(0);
  });

  it("埋点关闭时显示明确提示", async () => {
    vi.mocked(attentionApi.report).mockResolvedValue({
      since: "", enabled: false, metrics: METRICS, card: {},
    });
    renderPage();
    await waitFor(() => expect(screen.getByText(/metrics_enabled=false/)).toBeTruthy());
  });
});
