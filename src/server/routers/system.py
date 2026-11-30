from __future__ import annotations

from fastapi import APIRouter, Request

from .. import __version__
from ..config import get_settings
from ..db import Repository, get_database
from ..domain.audit import (
    AUDIT_CATEGORIES, HIGH_SENSITIVITY, audit_summary, category_of, matches_category,
)
from ..domain.models import (
    AuditCategory, AuditIntegrity, AuditRow, ProductionUnlockRequest, ProductionWriteStatus,
)
from ..gateway.runner import get_gateway
from ..services.production_gate import get_production_gate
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
        "version": __version__,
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
        "allow_production_write": settings.allow_production_write,
        "db_path": str(settings.db_path),
        "exports_dir": str(settings.exports_dir),
        "books": [{k: b.get(k) for k in ("slug", "name", "mode", "preface_unit")}
                  for b in get_gateway().books()],
    }


@router.get("/production/write-status", response_model=ProductionWriteStatus)
def production_write_status() -> ProductionWriteStatus:
    """WBS 3.8：生产写入闸门的只读状态，供底部真相条展示。"""
    return get_production_gate().status()


@router.post("/production/unlock", response_model=ProductionWriteStatus)
def production_unlock(req: ProductionUnlockRequest, request: Request) -> ProductionWriteStatus:
    actor = ensure_write(request, "production")
    return get_production_gate().unlock(req, actor)


@router.post("/production/lock", response_model=ProductionWriteStatus)
def production_lock(request: Request) -> ProductionWriteStatus:
    actor = ensure_write(request, "production")
    return get_production_gate().lock(actor)


def _audit_row(row: dict) -> AuditRow:
    row = dict(row)
    chained = bool(row.pop("chain_hash", None))
    category = category_of(str(row.get("action") or ""))
    return AuditRow(
        **{key: row.get(key) for key in (
            "id", "ts", "actor", "action", "workspace_id", "unit_id", "block_id", "result")},
        detail=row.get("detail") or {},
        category=category,
        category_label=AUDIT_CATEGORIES[category]["label"] if category else "",
        summary=audit_summary(str(row.get("action") or ""), row.get("detail") or {}),
        chained=chained,
    )


@router.get("/audit", response_model=list[AuditRow])
def audit(action: str | None = None, workspace_id: str | None = None,
          unit_id: str | None = None, block_id: str | None = None,
          actor: str | None = None, since: str | None = None,
          until: str | None = None, category: str | None = None,
          job_id: str | None = None, limit: int = 200) -> list[AuditRow]:
    rows = Repository(get_database()).query_audit(
        action=action, wid=workspace_id, unit_id=unit_id, block_id=block_id,
        actor=actor, since=since, until=until, category=category, job_id=job_id,
        limit=min(limit, 1000),
    )
    return [_audit_row(row) for row in rows]


@router.get("/audit/categories", response_model=list[AuditCategory])
def audit_categories() -> list[AuditCategory]:
    counts = Repository(get_database()).audit_action_counts()
    out: list[AuditCategory] = []
    for key, spec in AUDIT_CATEGORIES.items():
        count = sum(n for action, n in counts.items() if matches_category(action, key))
        out.append(AuditCategory(key=key, label=str(spec["label"]), count=count,
                                 high_sensitivity=key in HIGH_SENSITIVITY))
    out.sort(key=lambda item: (not item.high_sensitivity, -item.count))
    return out


@router.get("/audit/integrity", response_model=AuditIntegrity)
def audit_integrity() -> AuditIntegrity:
    """审计链完整性：改写或中途删除任一记录都会在这里断链；同时核对 JSONL 镜像。"""
    repo = Repository(get_database())
    return AuditIntegrity(**repo.verify_audit_chain(),
                          mirror=repo.verify_audit_mirror())


@router.get("/audit/{audit_id}/context", response_model=list[AuditRow])
def audit_context(audit_id: int, around: int = 5) -> list[AuditRow]:
    """某条记录前后的记录（最多 around 条），用于查前因后果。"""
    rows = Repository(get_database()).audit_context(
        audit_id, before=max(0, min(around, 50)), after=max(0, min(around, 50)))
    return [_audit_row(row) for row in rows]


@router.post("/cache/clear")
def clear_cache(request: Request) -> dict:
    actor = ensure_write(request, "admin")
    from ..services.workspaces import get_workspace_service

    removed = get_workspace_service().clear_cache()
    Repository(get_database()).append_audit(
        action="cache.clear", actor=actor, detail={"removed": removed})
    return {"removed": removed}
