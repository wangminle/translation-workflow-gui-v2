"""Word / Excel 双向往返路由（WBS 5.1 / 5.2 / 5.3）。上传限制 ≤ 20MB，提案一律人工处置。"""
from __future__ import annotations

from fastapi import APIRouter, File, Form, Request, UploadFile

from ..domain.models import (
    ExchangeDecision, SheetImportReport, WordImportReport,
)
from ..services.exchange import get_exchange_service
from .common import ensure_write

router = APIRouter(prefix="/workspaces", tags=["exchange"])


def _read(upload: UploadFile) -> tuple[bytes, str]:
    """同步路由里直接读上传文件；解析与写盘在线程池执行，不阻塞事件循环。"""
    return upload.file.read(), upload.filename or "upload"


@router.post("/{wid}/units/{unit_id:path}/exchange/word/export")
def export_word(wid: str, unit_id: str, request: Request) -> dict:
    actor = ensure_write(request, "draft")
    return get_exchange_service().export_word(wid, unit_id, actor)


@router.post("/{wid}/units/{unit_id:path}/exchange/word/import", response_model=WordImportReport)
def import_word(wid: str, unit_id: str, request: Request, file: UploadFile = File(...)) -> WordImportReport:
    actor = ensure_write(request, "draft")
    data, filename = _read(file)
    return get_exchange_service().import_word(wid, unit_id, data, filename, actor)


@router.get("/{wid}/units/{unit_id:path}/exchange/word/imports", response_model=list[WordImportReport])
def list_word_imports(wid: str, unit_id: str) -> list[WordImportReport]:
    return get_exchange_service().list_word_imports(wid, unit_id)


@router.post("/{wid}/units/{unit_id:path}/exchange/word/imports/{import_id}/proposals/{proposal_id}")
def decide_word(wid: str, unit_id: str, import_id: str, proposal_id: str, req: ExchangeDecision,
                request: Request) -> dict:
    actor = ensure_write(request, "draft")
    return get_exchange_service().decide_word(wid, unit_id, import_id, proposal_id, req, actor)


@router.post("/{wid}/units/{unit_id:path}/exchange/sheet/export")
def export_sheet(wid: str, unit_id: str, request: Request) -> dict:
    actor = ensure_write(request, "draft")
    return get_exchange_service().export_sheet(wid, unit_id, actor)


@router.post("/{wid}/units/{unit_id:path}/exchange/sheet/import", response_model=SheetImportReport)
def import_sheet(wid: str, unit_id: str, request: Request, file: UploadFile = File(...),
                product_path: str = Form("")) -> SheetImportReport:
    actor = ensure_write(request, "draft")
    data, filename = _read(file)
    return get_exchange_service().import_sheet(wid, unit_id, data, filename, product_path, actor)


@router.get("/{wid}/units/{unit_id:path}/exchange/sheet/imports", response_model=list[SheetImportReport])
def list_sheet_imports(wid: str, unit_id: str) -> list[SheetImportReport]:
    return get_exchange_service().list_sheet_imports(wid, unit_id)


@router.post("/{wid}/units/{unit_id:path}/exchange/sheet/imports/{import_id}/proposals/{proposal_id}")
def decide_sheet(wid: str, unit_id: str, import_id: str, proposal_id: str, req: ExchangeDecision,
                 request: Request) -> dict:
    actor = ensure_write(request, "draft")
    return get_exchange_service().decide_sheet(wid, unit_id, import_id, proposal_id, req, actor)
