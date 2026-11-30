from __future__ import annotations

from fastapi import APIRouter, Request

from ..config import get_settings
from ..db import Repository, get_database
from ..domain.models import AuditEntry
from ..gateway.runner import get_gateway
from .common import ensure_write

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> dict:
    settings = get_settings()
    status = get_gateway().doctor()
    db_ok = True
    try:
        Repository(get_database()).list_workspaces()
    except Exception:  # noqa: BLE001
        db_ok = False
    return {
        "status": "ok" if status.available else "degraded",
        "version": "0.8.0",
        "engine": status.to_dict(),
        "db": {"ok": db_ok, "path": str(settings.db_path)},
        "write_allowed": bool(status.available and not status.readonly),
    }


@router.get("/doctor")
def doctor(force: bool = False) -> dict:
    return get_gateway().doctor(force=force).to_dict()


@router.get("/config")
def config() -> dict:
    settings = get_settings()
    status = get_gateway().doctor()
    return {
        "pipeline_root": str(settings.pipeline_root or ""),
        "output_roots": [str(p) for p in settings.output_roots],
        "pipeline_version": settings.pipeline_version,
        "engine_version": status.version,
        "readonly": status.readonly,
        "allow_write": settings.allow_write,
        "db_path": str(settings.db_path),
        "exports_dir": str(settings.exports_dir),
        "books": [{k: b.get(k) for k in ("slug", "name", "mode", "preface_unit")}
                  for b in get_gateway().books()],
    }


@router.get("/audit", response_model=list[AuditEntry])
def audit(action: str | None = None, workspace_id: str | None = None,
          unit_id: str | None = None, block_id: str | None = None,
          actor: str | None = None, since: str | None = None,
          until: str | None = None, limit: int = 200) -> list[AuditEntry]:
    rows = Repository(get_database()).query_audit(
        action=action, wid=workspace_id, unit_id=unit_id, block_id=block_id,
        actor=actor, since=since, until=until, limit=min(limit, 1000),
    )
    return [AuditEntry(**row) for row in rows]


@router.post("/cache/clear")
def clear_cache(request: Request) -> dict:
    actor = ensure_write(request, "admin")
    from ..services.workspaces import get_workspace_service

    removed = get_workspace_service().clear_cache()
    Repository(get_database()).append_audit(
        action="cache.clear", actor=actor, detail={"removed": removed})
    return {"removed": removed}
