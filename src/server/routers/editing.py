from __future__ import annotations

from fastapi import APIRouter, Header, Request
from pydantic import BaseModel

from ..db import Repository, get_database
from ..domain.errors import Conflict
from ..domain.models import (
    BorrowRequest, Comment, CommentCreate, CommentPatch, ConfirmRequest, ConfirmResponse,
    Decision, DecisionRequest, Draft, DraftPutRequest, DraftResolveRequest, DraftResponse,
    ParkRequest, QCRequest, QCResponse,
)
from ..services.editing import get_editing_service
from ..services.qc import get_qc_service
from ..services.workspaces import get_workspace_service
from .common import actor_of, ensure_write

router = APIRouter(prefix="/workspaces", tags=["editing"])


class GuardRescueRequest(BaseModel):
    action: str
    note: str = ""
    opinion_id: str = ""
    overwrite: bool = False


class CandidateSelectRequest(BaseModel):
    candidate: str
    basis: str = ""


@router.get("/{wid}/units/{unit_id:path}/drafts", response_model=list[Draft])
def list_drafts(wid: str, unit_id: str) -> list[Draft]:
    return get_editing_service().list_drafts(wid, unit_id)


def _audit_conflict(exc: Conflict, actor: str, wid: str, unit_id: str, block_id: str) -> None:
    """409 冲突一律留痕：谁、在哪一段、带着哪个版本号被拒绝，以及三方的指纹。"""
    details = exc.details if isinstance(exc.details, dict) else {}

    def side(key: str, field: str) -> object:
        value = details.get(key)
        return value.get(field) if isinstance(value, dict) else None

    Repository(get_database()).append_audit(
        action="conflict.rejected", actor=actor, wid=wid, unit_id=unit_id, block_id=block_id,
        result="rejected",
        detail={"code": exc.code, "message": exc.message,
                "base_rev": side("base", "rev"), "disk_rev": side("disk", "rev"),
                "draft_rev": side("draft", "rev"),
                "base_sha256": str(side("base", "sha256") or "")[:12],
                "disk_sha256": str(side("disk", "sha256") or "")[:12],
                "draft_sha256": str(side("draft", "sha256") or "")[:12]})


@router.put("/{wid}/units/{unit_id:path}/drafts/{block_id}", response_model=DraftResponse)
def put_draft(wid: str, unit_id: str, block_id: str, req: DraftPutRequest,
              request: Request, if_match: str | None = Header(None, alias="If-Match")) -> DraftResponse:
    actor = ensure_write(request, "draft")
    if if_match:
        value = if_match.removeprefix("W/").strip('"')
        if value.isdigit():
            req.base_rev = int(value)
    try:
        return get_editing_service().put_draft(wid, unit_id, block_id, req, actor)
    except Conflict as exc:
        _audit_conflict(exc, actor, wid, unit_id, block_id)
        raise


@router.post("/{wid}/units/{unit_id:path}/drafts/{block_id}/resolve",
             response_model=DraftResponse)
def resolve_draft(wid: str, unit_id: str, block_id: str, req: DraftResolveRequest,
                  request: Request) -> DraftResponse:
    actor = ensure_write(request, "draft")
    try:
        return get_editing_service().resolve_conflict(wid, unit_id, block_id, req, actor)
    except Conflict as exc:
        _audit_conflict(exc, actor, wid, unit_id, block_id)
        raise


@router.get("/{wid}/units/{unit_id:path}/comments", response_model=list[Comment])
def list_comments(wid: str, unit_id: str, block_id: str | None = None) -> list[Comment]:
    return get_editing_service().list_comments(wid, unit_id, block_id)


@router.post("/{wid}/units/{unit_id:path}/comments", response_model=Comment)
def add_comment(wid: str, unit_id: str, req: CommentCreate, request: Request) -> Comment:
    actor = ensure_write(request, "comment")
    return get_editing_service().add_comment(wid, unit_id, req, actor)


@router.patch("/{wid}/units/{unit_id:path}/comments/{cid}", response_model=Comment)
def patch_comment(wid: str, unit_id: str, cid: str, req: CommentPatch,
                  request: Request) -> Comment:
    actor = ensure_write(request, "comment")
    return get_editing_service().patch_comment(wid, unit_id, cid, req, actor)


@router.post("/{wid}/units/{unit_id:path}/blocks/{block_id}/park")
def park_block(wid: str, unit_id: str, block_id: str, req: ParkRequest,
               request: Request) -> dict:
    actor = ensure_write(request, "comment")
    req.block_id = block_id
    return get_editing_service().set_park(wid, unit_id, req, actor)


@router.post("/{wid}/units/{unit_id:path}/confirmations", response_model=ConfirmResponse)
def confirm(wid: str, unit_id: str, req: ConfirmRequest, request: Request) -> ConfirmResponse:
    actor = ensure_write(request, "confirm")
    return get_editing_service().confirm(wid, unit_id, req, actor)


@router.get("/{wid}/units/{unit_id:path}/decisions", response_model=list[Decision])
def list_decisions(wid: str, unit_id: str) -> list[Decision]:
    return get_editing_service().list_decisions(wid, unit_id)


@router.post("/{wid}/units/{unit_id:path}/decisions", response_model=Decision)
def put_decision(wid: str, unit_id: str, req: DecisionRequest, request: Request) -> Decision:
    actor = ensure_write(request, "decide")
    return get_editing_service().put_decision(wid, unit_id, req, actor)


@router.post("/{wid}/units/{unit_id:path}/qc", response_model=QCResponse)
def qc(wid: str, unit_id: str, req: QCRequest) -> QCResponse:
    service = get_qc_service()
    text = req.text
    cn = ""
    if req.block_id:
        ws = get_workspace_service().unit(wid, unit_id)
        block = ws.block(req.block_id)
        if block:
            cn = block.cn
            if not text:
                draft = get_editing_service().get_draft(wid, unit_id, req.block_id)
                text = draft.text if draft else block.en
    return service.check(text, cn=cn, block_id=req.block_id)


@router.post("/{wid}/units/{unit_id:path}/guard-rescue")
def guard_rescue(wid: str, unit_id: str, req: GuardRescueRequest,
                 request: Request) -> dict:
    actor = ensure_write(request, "decide")
    block_id = request.query_params.get("block_id", "")
    if not block_id:
        from ..domain.errors import Unprocessable

        raise Unprocessable("必须提供 block_id", code="BLOCK_ID_REQUIRED")
    return get_editing_service().guard_rescue(
        wid, unit_id, block_id, action=req.action, note=req.note, actor=actor,
        opinion_id=req.opinion_id, overwrite=req.overwrite)


@router.get("/{wid}/units/{unit_id:path}/candidates")
def candidates(wid: str, unit_id: str, include_blocks: bool = True) -> dict:
    return get_editing_service().candidates(wid, unit_id, include_blocks=include_blocks).model_dump()


@router.post("/{wid}/units/{unit_id:path}/candidates/select")
def select_candidate(wid: str, unit_id: str, req: CandidateSelectRequest,
                     request: Request) -> dict:
    actor = ensure_write(request, "decide")
    return get_editing_service().select_candidate(
        wid, unit_id, req.candidate, actor, basis=req.basis)


@router.post("/{wid}/units/{unit_id:path}/borrow")
def borrow(wid: str, unit_id: str, req: BorrowRequest, request: Request) -> dict:
    actor = ensure_write(request, "draft")
    return get_editing_service().borrow(wid, unit_id, req, actor)
