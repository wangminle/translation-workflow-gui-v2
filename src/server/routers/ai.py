"""AI 定点提案、人工标记、端点防呆与句组重对齐路由（WBS 4.1 / 4.2 / 4.3）。"""
from __future__ import annotations

from fastapi import APIRouter, Request

from ..domain.models import (
    AdoptProposalRequest, AiProposal, AlignmentConfirmRequest, AlignmentOverride, BlockMark,
    BlockMarkRequest, EndpointStatus, EndpointUnlockRequest, ProposalRequest,
)
from ..services.ai import get_ai_service
from .common import ensure_write

router = APIRouter(prefix="/workspaces", tags=["ai"])


@router.get("/{wid}/ai/endpoint", response_model=EndpointStatus)
def endpoint_status(wid: str) -> EndpointStatus:
    return get_ai_service().endpoint_status()


@router.post("/{wid}/ai/endpoint/unlock", response_model=EndpointStatus)
def endpoint_unlock(wid: str, req: EndpointUnlockRequest, request: Request) -> EndpointStatus:
    actor = ensure_write(request, "endpoint")
    return get_ai_service().unlock(req, actor)


@router.post("/{wid}/ai/endpoint/lock", response_model=EndpointStatus)
def endpoint_lock(wid: str, request: Request) -> EndpointStatus:
    actor = ensure_write(request, "endpoint")
    return get_ai_service().lock(actor)


@router.get("/{wid}/units/{unit_id:path}/marks", response_model=list[BlockMark])
def list_marks(wid: str, unit_id: str) -> list[BlockMark]:
    return get_ai_service().list_marks(wid, unit_id)


@router.put("/{wid}/units/{unit_id:path}/marks", response_model=BlockMark)
def set_mark(wid: str, unit_id: str, req: BlockMarkRequest, request: Request) -> BlockMark:
    actor = ensure_write(request, "comment")
    return get_ai_service().set_mark(wid, unit_id, req, actor)


@router.delete("/{wid}/units/{unit_id:path}/marks/{block_id}", response_model=dict)
def clear_mark(wid: str, unit_id: str, block_id: str, request: Request) -> dict:
    actor = ensure_write(request, "comment")
    return get_ai_service().clear_mark(wid, unit_id, block_id, actor)


@router.get("/{wid}/units/{unit_id:path}/proposals", response_model=list[AiProposal])
def list_proposals(wid: str, unit_id: str, block_id: str | None = None) -> list[AiProposal]:
    return get_ai_service().list_proposals(wid, unit_id, block_id)


@router.post("/{wid}/units/{unit_id:path}/proposals", response_model=AiProposal)
def request_proposal(wid: str, unit_id: str, req: ProposalRequest, request: Request) -> AiProposal:
    actor = ensure_write(request, "ai")
    return get_ai_service().request(wid, unit_id, req, actor)


@router.post("/{wid}/units/{unit_id:path}/proposals/{pid}/adopt")
def adopt_proposal(wid: str, unit_id: str, pid: str, req: AdoptProposalRequest,
                   request: Request) -> dict:
    actor = ensure_write(request, "draft")
    result = get_ai_service().adopt(wid, unit_id, pid, req, actor)
    return {"draft": result["draft"].model_dump(), "proposal": result["proposal"].model_dump()}


@router.post("/{wid}/units/{unit_id:path}/proposals/{pid}/discard", response_model=AiProposal)
def discard_proposal(wid: str, unit_id: str, pid: str, request: Request) -> AiProposal:
    actor = ensure_write(request, "ai")
    return get_ai_service().discard(wid, unit_id, pid, actor)


@router.get("/{wid}/units/{unit_id:path}/alignment", response_model=list[AlignmentOverride])
def list_alignment(wid: str, unit_id: str) -> list[AlignmentOverride]:
    return get_ai_service().list_alignment_overrides(wid, unit_id)


@router.post("/{wid}/units/{unit_id:path}/alignment/suggest", response_model=AiProposal)
def suggest_alignment(wid: str, unit_id: str, req: ProposalRequest, request: Request) -> AiProposal:
    actor = ensure_write(request, "ai")
    req.kind = "align_suggest"
    return get_ai_service().request(wid, unit_id, req, actor)


@router.post("/{wid}/units/{unit_id:path}/alignment/confirm")
def confirm_alignment(wid: str, unit_id: str, req: AlignmentConfirmRequest, request: Request) -> dict:
    actor = ensure_write(request, "comment")
    return get_ai_service().confirm_alignment(wid, unit_id, req, actor)


@router.delete("/{wid}/units/{unit_id:path}/alignment/{block_id}", response_model=dict)
def clear_alignment(wid: str, unit_id: str, block_id: str, request: Request) -> dict:
    actor = ensure_write(request, "comment")
    return get_ai_service().clear_alignment(wid, unit_id, block_id, actor)
