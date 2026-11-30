from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from ..config import get_settings
from ..db import Repository, get_database
from ..domain.errors import Forbidden, NotFound
from ..domain.models import (
    CheckupReport, GlossaryHit, ReadingPosition, SearchResponse, UnitWorkspace,
    WorkspaceDetail, WorkspaceInfo,
)
from ..gateway.runner import get_gateway
from ..services.checkup import get_checkup_service
from ..services.workspaces import get_workspace_service
from .common import actor_of, ensure_write

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class RegisterRequest(BaseModel):
    path: str


class PositionRequest(BaseModel):
    unit_id: str
    block_id: str
    unit_name: str = ""


@router.get("", response_model=list[WorkspaceInfo])
def list_workspaces(force: bool = False) -> list[WorkspaceInfo]:
    return get_workspace_service().list_workspaces(force=force)


@router.post("", response_model=WorkspaceInfo)
def register(req: RegisterRequest, request: Request) -> WorkspaceInfo:
    actor = ensure_write(request, "admin")
    info = get_workspace_service().register(req.path)
    Repository(get_database()).append_audit(
        action="workspace.register", actor=actor, wid=info.id,
        detail={"path": req.path})
    return info


@router.get("/{wid}", response_model=WorkspaceDetail)
def detail(wid: str, daily_target: int = Query(12, ge=1, le=200)) -> WorkspaceDetail:
    return get_workspace_service().detail(wid, daily_target=daily_target)


@router.get("/{wid}/units/{unit_id:path}/workspace", response_model=UnitWorkspace)
def unit_workspace(wid: str, unit_id: str, cache: bool = True) -> UnitWorkspace:
    return get_workspace_service().unit(wid, unit_id, use_cache=cache)


@router.get("/{wid}/checkup", response_model=CheckupReport)
def checkup(wid: str, unit_ids: str | None = None) -> CheckupReport:
    ids = [u for u in (unit_ids or "").split(",") if u.strip()] or None
    return get_checkup_service().report(wid, unit_ids=ids)


@router.get("/{wid}/search", response_model=SearchResponse)
def search(wid: str, q: str, limit: int = 80) -> SearchResponse:
    return get_workspace_service().search(wid, q, limit=min(limit, 200))


@router.get("/{wid}/glossary", response_model=list[GlossaryHit])
def glossary(wid: str) -> list[GlossaryHit]:
    return get_workspace_service().glossary(wid)


@router.post("/{wid}/position", response_model=ReadingPosition)
def set_position(wid: str, req: PositionRequest, request: Request) -> ReadingPosition:
    # 阅读位置只写本地工作台数据库，不触碰批次；只读/归档批次也应能续接上次位置。
    actor_of(request)
    return get_workspace_service().set_position(wid, req.unit_id, req.block_id, req.unit_name)


@router.get("/{wid}/origin-pdf")
def origin_pdf(wid: str, request: Request):
    settings = get_settings()
    info = get_workspace_service().get_info(wid)
    book = get_gateway().book(info.book_slug)
    raw_pdf = str((book or {}).get("reference_pdf") or "").strip()
    if not raw_pdf:
        raise NotFound("该批次没有可用的原书 PDF", code="PDF_NOT_FOUND")
    pdf = Path(raw_pdf)
    if not pdf.is_file():
        raise NotFound("该批次没有可用的原书 PDF", code="PDF_NOT_FOUND")
    # 只信任书目配置里的 reference_pdf；路径必须落在流水线根内（不同书目的参照件
    # 可能在 1-待译文章/ 或 4-中间处理-md-files/，不能硬编码单一子目录）。
    base = settings.pipeline_root or Path("/")
    try:
        pdf.resolve().relative_to(base.resolve())
    except ValueError as exc:
        raise Forbidden("原书 PDF 不在流水线根目录内") from exc
    size = pdf.stat().st_size
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(pdf, media_type="application/pdf",
                            headers={"Accept-Ranges": "bytes"})
    match = re.match(r"bytes=(\d*)-(\d*)$", range_header.strip())
    if not match:
        return FileResponse(pdf, media_type="application/pdf")
    start_text, end_text = match.group(1), match.group(2)
    if not start_text:
        suffix = int(end_text or 0)
        if suffix <= 0:
            return StreamingResponse(iter([]), status_code=416,
                                     headers={"Content-Range": f"bytes */{size}"})
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(start_text)
        end = int(end_text) if end_text else size - 1
        end = min(end, size - 1)
    if start >= size or start > end:
        return StreamingResponse(iter([]), status_code=416,
                                 headers={"Content-Range": f"bytes */{size}"})
    length = end - start + 1

    def stream():
        with pdf.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining > 0:
                chunk = fh.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(stream(), status_code=206, media_type="application/pdf",
                             headers={"Content-Range": f"bytes {start}-{end}/{size}",
                                      "Accept-Ranges": "bytes",
                                      "Content-Length": str(length)})
