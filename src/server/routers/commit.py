from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, StreamingResponse

from ..config import get_settings
from ..domain.errors import Forbidden, NotFound

from ..db import Repository, get_database
from ..domain.models import (
    CommitRequest, ExportRequest, ExportResult, Job, PreflightReport,
)
from ..services.exports import get_export_service
from ..services.jobs import get_job_service
from ..services.preflight import get_preflight_service
from ..services.release import get_release_service
from .common import actor_of, ensure_write

router = APIRouter(tags=["commit"])


@router.post("/workspaces/{wid}/commit/preflight", response_model=PreflightReport)
def preflight(wid: str, req: CommitRequest) -> PreflightReport:
    return get_preflight_service().run(wid, req)


@router.post("/workspaces/{wid}/commit", response_model=Job)
def commit(wid: str, req: CommitRequest, request: Request) -> Job:
    actor = ensure_write(request, "commit")
    job = get_job_service().submit_commit(wid, req, actor)
    Repository(get_database()).append_audit(
        action="commit.enqueue", actor=actor, wid=wid, unit_id=req.unit_id,
        detail={"job": job.id})
    return job


@router.post("/workspaces/{wid}/exports", response_model=ExportResult)
def export(wid: str, req: ExportRequest, request: Request) -> ExportResult:
    actor = ensure_write(request, "draft")
    result = get_export_service().export(wid, req)
    Repository(get_database()).append_audit(
        action="export.create", actor=actor, wid=wid,
        detail={"dir": result.export_dir, "files": len(result.files)})
    return result


@router.get("/workspaces/{wid}/drafts/export")
def export_drafts(wid: str):
    import io
    import json as jsonlib
    import zipfile

    from ..db import Repository, get_database
    from ..util import now_iso

    repo = Repository(get_database())
    drafts = repo.list_drafts(wid, status=None)
    units: dict[str, list] = {}
    for row in drafts:
        units.setdefault(row["unit_id"], []).append(row)
    confirmations = repo.list_confirmations(wid)
    for row in confirmations:
        units.setdefault(row["unit_id"], [])
    payload = {"workspace_id": wid, "exported_at": now_iso(), "units": units}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("drafts.json", jsonlib.dumps(payload, ensure_ascii=False, indent=2))
        archive.writestr("confirmations.json",
                         jsonlib.dumps(confirmations, ensure_ascii=False, indent=2))
    buffer.seek(0)
    repo.append_audit(action="drafts.export", actor="local-reviewer", wid=wid,
                      detail={"drafts": len(drafts)})
    return StreamingResponse(
        iter([buffer.getvalue()]), media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="workbench-drafts.zip"'},
    )


@router.get("/exports/download")
def download_export(path: str):
    settings = get_settings()
    target = Path(path).resolve()
    exports_root = settings.exports_dir.resolve()
    if exports_root not in target.parents:
        raise Forbidden("只允许下载 runtime/exports 下的预览件", details={"path": str(target)})
    if not target.is_file():
        raise NotFound("预览件不存在", code="EXPORT_FILE_NOT_FOUND")
    # 正式交付件与工作预览件共用这个下载口。预览件只要求仍在 exports 目录内；正式件还必须
    # 在每次下载时复核它关联的批准（WBS 4.5：批准失效即阻断下载）——生成时核对过不够，
    # 正式 Word 生成之后源稿仍可能被改动，旧链接不能继续交付旧文件。
    release = get_release_service()
    record = release.formal_delivery_record(target)
    if record is not None:
        release.ensure_formal_download(target, record)
    return FileResponse(target, filename=target.name)


@router.get("/jobs", response_model=list[Job])
def list_jobs(workspace_id: str | None = None, limit: int = 50) -> list[Job]:
    return get_job_service().list(workspace_id, limit=min(limit, 200))


@router.get("/jobs/{job_id}", response_model=Job)
def get_job(job_id: str) -> Job:
    return get_job_service().get(job_id)


@router.post("/jobs/{job_id}/retry-refresh", response_model=Job)
def retry_refresh(job_id: str, request: Request) -> Job:
    actor = ensure_write(request, "commit")
    return get_job_service().retry_refresh(job_id, actor)


@router.post("/jobs/{job_id}/rollback", response_model=Job)
def rollback(job_id: str, request: Request) -> Job:
    actor = ensure_write(request, "commit")
    return get_job_service().rollback(job_id, actor)


@router.get("/jobs/{job_id}/stream")
async def stream(job_id: str, request: Request):
    last_event = 0
    header = request.headers.get("last-event-id")
    if header and header.isdigit():
        last_event = int(header)
    generator = get_job_service().stream_async(job_id, last_event=last_event)
    return StreamingResponse(generator, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})
