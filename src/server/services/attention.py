"""注意力度量（WBS 3.11 提前建立 / 5.5 试点体检卡）。

纪律：
  * 只写本机：SQLite `attention_events` + `runtime/logs/metrics.jsonl` 镜像，零外传；
  * 只收指标与脱敏上下文，正文、密钥、环境变量一律不落；
  * 开关 `metrics_enabled=false` 时零事件产生（接口返回 enabled=false，不写库不写日志）；
  * 8 项指标的名字与口径固定在本模块，口径与 WBS 4.2 节一致。
"""
from __future__ import annotations

import json
import math
from datetime import timedelta
from typing import Any

from ..config import Settings, get_settings
from ..db import Repository, get_database
from ..db.database import parse_ts
from ..domain.audit import redact
from ..domain.errors import Unprocessable
from ..domain.models import (
    AttentionEventRequest, AttentionEventResult, AttentionMetric, AttentionReport,
)
from ..util import TZ, now_iso

# 指标名 -> 口径。aggregate: avg 看均值、peak 看峰值、total 看累计、derived 由服务端从库派生。
METRICS: dict[str, dict[str, str]] = {
    "space.ratio": {"label": "正文区占比", "unit": "%", "target": "≥60", "aggregate": "avg"},
    "confirm.keystrokes": {"label": "单段确认击键数", "unit": "次", "target": "≤1", "aggregate": "avg"},
    "scroll.unexpected": {"label": "非预期滚动位移", "unit": "次", "target": "0", "aggregate": "total"},
    "state.unexplained": {"label": "无解释状态失效", "unit": "次", "target": "0", "aggregate": "derived"},
    "modal.nonconflict": {"label": "非冲突模态打断", "unit": "次", "target": "0", "aggregate": "total"},
    "resume.clicks": {"label": "续接点击", "unit": "次", "target": "≤1", "aggregate": "peak"},
    "throughput.blocks_per_hour": {"label": "段/小时吞吐", "unit": "段", "target": "—",
                                   "aggregate": "derived"},
    "qc.dismiss_rate": {"label": "质检告警驳回率", "unit": "%", "target": "—", "aggregate": "avg"},
}

# 这些键即使出现在 context 里也不落盘：埋点只描述交互，不承载正文。
_TEXT_KEYS = {"text", "cn", "en", "content", "draft", "body", "translation"}
MAX_CONTEXT_CHARS = 2000


def _safe_context(context: dict[str, Any] | None) -> dict[str, Any]:
    clean = {str(k): v for k, v in (context or {}).items()
             if str(k).lower() not in _TEXT_KEYS}
    clean = redact(clean)
    if len(json.dumps(clean, ensure_ascii=False)) > MAX_CONTEXT_CHARS:
        raise Unprocessable("埋点上下文过大：只允许指标与少量说明", code="METRIC_CONTEXT_TOO_LARGE")
    return clean


def _since(value: str | None) -> str:
    """接受 ISO 日期/时间戳；非法值直接 422，避免静默返回全量。

    统一折算到本机时区（+08:00）再比较：库里 ts 都是同一时区的 ISO 串，
    字符串比较才与时间先后一致（带 Z 的浏览器时间不能直接比）。
    """
    if not value:
        return ""
    parsed = parse_ts(value)
    if parsed is None:
        raise Unprocessable(f"时间格式不合法：{value}", code="INVALID_SINCE")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=TZ)
    return parsed.astimezone(TZ).isoformat()


class AttentionService:
    def __init__(self, repo: Repository | None = None, settings: Settings | None = None):
        self.repo = repo or Repository(get_database())
        self.settings = settings or get_settings()

    @property
    def enabled(self) -> bool:
        return bool(self.settings.metrics_enabled)

    @property
    def log_path(self):
        return self.settings.logs_dir / "metrics.jsonl"

    def record(self, req: AttentionEventRequest, actor: str = "") -> AttentionEventResult:
        if not self.enabled:
            return AttentionEventResult(id=0, accepted=False, enabled=False)
        if req.metric not in METRICS:
            raise Unprocessable(f"未知指标：{req.metric}", code="METRIC_UNKNOWN")
        value = float(req.value)
        if not math.isfinite(value):
            raise Unprocessable("指标值必须是有限数", code="METRIC_VALUE_INVALID")
        context = _safe_context(req.context)
        event_id = self.repo.add_attention_event(metric=req.metric, value=value,
                                                 actor=actor, context=context)
        self._mirror(event_id=event_id, metric=req.metric, value=value, actor=actor,
                     context=context)
        return AttentionEventResult(id=event_id, accepted=True, enabled=True)

    def _mirror(self, *, event_id: int, metric: str, value: float, actor: str,
                context: dict[str, Any]) -> None:
        """JSONL 镜像：与审计日志同一思路，库损坏时仍能汇总（失败不影响主流程）。"""
        try:
            self.settings.logs_dir.mkdir(parents=True, exist_ok=True)
            line = json.dumps({"id": event_id, "ts": now_iso(), "actor": actor,
                               "metric": metric, "value": value, "context": context},
                              ensure_ascii=False)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    def report(self, since: str | None = None) -> AttentionReport:
        boundary = _since(since)
        rows = self.repo.attention_summary(boundary or None)
        stats = self.repo.confirmation_metrics(boundary or None)
        return build_report(rows, stats, since=boundary, enabled=self.enabled)


def _derived(stats: dict) -> dict[str, float]:
    confirmed = int(stats.get("confirmed") or 0)
    first, last = parse_ts(stats.get("first") or ""), parse_ts(stats.get("last") or "")
    hours = 0.0
    if first and last:
        hours = max((last - first).total_seconds() / 3600.0, 0.1)  # 至少按 6 分钟计，避免极端放大
    return {
        "state.unexplained": float(stats.get("unexplained") or 0),
        "throughput.blocks_per_hour": round(confirmed / hours, 2) if hours else float(confirmed),
    }


def build_report(rows: list[dict], stats: dict, *, since: str = "",
                 enabled: bool = True) -> AttentionReport:
    """纯函数：把事件聚合行与确认派生统计拼成 8 项体检卡（路由与命令行共用）。"""
    by_metric = {row["metric"]: row for row in rows or []}
    derived = _derived(stats or {})
    metrics: list[AttentionMetric] = []
    card: dict[str, float | None] = {}
    for key, spec in METRICS.items():
        row = by_metric.get(key)
        n = int(row["n"]) if row else 0
        avg = float(row["avg"] or 0) if row else 0.0
        peak = float(row["peak"] or 0) if row else 0.0
        total = float(row["total"] or 0) if row else 0.0
        aggregate = spec["aggregate"]
        value: float | None
        source = "events"
        if key in derived:
            value = derived[key]
            source = "derived"
        elif n == 0:
            value = None
        elif aggregate == "total":
            value = total
        elif aggregate == "peak":
            value = peak
        else:
            value = avg
        metrics.append(AttentionMetric(
            metric=key, label=spec["label"], unit=spec["unit"], target=spec["target"],
            n=n, total=round(total, 3), avg=round(avg, 3), peak=round(peak, 3),
            value=round(value, 3) if value is not None else None,
            source="derived" if source == "derived" else "events"))
        card[key] = round(value, 3) if value is not None else None
    return AttentionReport(since=since, enabled=enabled, metrics=metrics, card=card)


_service: AttentionService | None = None


def get_attention_service() -> AttentionService:
    global _service
    if _service is None:
        _service = AttentionService()
    return _service
