"""注意力度量路由（WBS 3.11 / 5.5）：本机埋点上报与试点体检卡。

埋点不是批次写操作，只写工作台自己的库与日志；因此不过 ensure_write，
只读演示实例也能积累基线。开关在配置 `metrics_enabled`（默认 true）。
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ..domain.models import AttentionEventRequest, AttentionEventResult, AttentionReport
from ..services.attention import get_attention_service
from .common import actor_of

router = APIRouter(tags=["attention"])


@router.get("/attention/report", response_model=AttentionReport)
def attention_report(since: str | None = None) -> AttentionReport:
    return get_attention_service().report(since)


@router.post("/attention/events", response_model=AttentionEventResult)
def attention_event(req: AttentionEventRequest, request: Request) -> AttentionEventResult:
    return get_attention_service().record(req, actor_of(request))
