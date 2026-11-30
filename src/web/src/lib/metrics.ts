/**
 * 本机注意力埋点（WBS 3.11 / 5.5）。
 *
 * 只上报指标名、数值与少量上下文，绝不携带正文；接口失败一律静默，不能影响审校。
 * 开关在服务端配置（metrics_enabled），关闭后服务端不落任何事件。
 */
import { API_BASE } from "../api/client";

export type MetricName =
  | "space.ratio"
  | "confirm.keystrokes"
  | "scroll.unexpected"
  | "state.unexplained"
  | "modal.nonconflict"
  | "resume.clicks"
  | "throughput.blocks_per_hour"
  | "qc.dismiss_rate";

const ACTOR = "local-reviewer";

/** 上报一条指标；fire-and-forget，任何异常都不冒泡到交互。 */
export function logMetric(metric: MetricName, value = 1,
                          context: Record<string, unknown> = {}): void {
  try {
    void fetch(API_BASE + "/attention/events", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Actor": ACTOR },
      body: JSON.stringify({ metric, value, context }),
      keepalive: true,
    }).catch(() => undefined);
  } catch {
    /* 埋点失败不影响审校 */
  }
}
