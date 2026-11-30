"""外部 Word / Excel 双向往返（WBS 5.1 / 5.2 / 5.3）。

导出：面向母语编辑的两列对照 Word（左中文只读、右英文），工作台相对基线的英文改动写成
Word 原生修订（w:ins / w:del），未决批注写成原生批注；审核表按书目轨道导出。
导入：解包 docx / xlsx，优先按左格书签里的稳定块标识对块，没有标识时按左列中文指纹对块
（同章重复中文不猜，交给人工定位）；工作台自己导出的批注原样回传时不重复提案，只把外部
新增批注与回复交给审校人。所有外部改动只生成提案，由负责人逐条处置后再走标准草稿与落稿链；
网页读取与写入都不依赖任何一次性脚本。
"""
from __future__ import annotations

import difflib
import hashlib
import io
import json
import re
import shutil
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from xml.etree import ElementTree as ET

from ..config import Settings, get_settings
from ..db import Repository, get_database
from ..domain.errors import Forbidden, NotFound, Unprocessable, WorkbenchError
from ..domain.models import (
    CommentCreate, DraftPutRequest, DocxComment, DocxRow, ExchangeDecision, ExportRequest,
    SheetImportReport, SheetProposal, UnitWorkspace, WordImportReport, WordProposal,
)
from ..gateway.runner import EngineGateway, get_gateway
from ..util import now, now_iso, sha256_file, sha256_text, short_id
from .editing import EditingService, get_editing_service
from .workspaces import WorkspaceService, get_workspace_service

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MAX_UNCOMPRESSED = 100 * 1024 * 1024
WORD_TOKEN = re.compile(r"\S+\s*", re.S)
# 工作台自己写出的修订作者带此前缀；导入时据此区分「工作台导出的草稿改动」与「外部编辑的改动」。
WB_AUTHOR_PREFIX = "工作台导出:"
# 工作台导出的批注所带的 Word 缩写；配合导出记录区分「工作台原有批注」与「外部新增批注 / 回复」。
WB_INITIALS = "WB"
# 导出稿左格书签名前缀：书签名 = 前缀 + 块 ID 的 SHA-256 前 32 位，Word 往返会保留。
WB_BOOKMARK_PREFIX = "wb_"
# 每个单元累计登记过的「工作台导出批注」指纹（块 ID + 批注正文），回读时据此排除原件。
EXPORTED_COMMENTS_KEY = "word-exported-comments"
EXPORTED_COMMENTS_KEEP = 5000
HUMAN_COLUMNS = ("K", "L", "M", "N", "O", "P", "Q", "R", "S", "T")
HUMAN_HEADERS = ("人工复核项目编号及说明（不同意）", "人工复核项目编号及说明（不确定）",
                 "人工复核（俗语/成语）", "人工复核（其他说明）", "二审义工", "三审改稿",
                 "AI初审意见采纳情况", "二次审核意见采纳情况", "其他修改说明", "三审义工")


def normalize_cn(text: str) -> str:
    """左列中文指纹：NFKC 归一后去掉全部空白，容忍外部编辑改动空格与换行。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


def _tokens(text: str) -> list[str]:
    return WORD_TOKEN.findall(text or "")


def comment_text(comment: dict) -> str:
    """工作台批注写进 Word 的正文；导出与登记导出记录共用同一拼法。"""
    return f"[{comment['kind']}] {comment['body']}"


def comment_fingerprint(block_id: str, text: str) -> str:
    """批注指纹 = 块 ID + 正文（空白归一）。正文被外部改过就是另一条批注，不会误判成原件。"""
    return sha256_text(f"{block_id}\x1f" + " ".join((text or "").split()))


def block_bookmark(block_id: str) -> str:
    """块 ID → 合法书签名（字母开头，仅字母数字下划线，≤ 40 字符）。"""
    return WB_BOOKMARK_PREFIX + hashlib.sha256(block_id.encode("utf-8")).hexdigest()[:32]


def word_revisions(base: str, current: str) -> list[tuple[str, str]]:
    """词级 Diff → [(eq|ins|del, text)]；相邻同类型片段合并。"""
    out: list[tuple[str, str]] = []
    matcher = difflib.SequenceMatcher(a=_tokens(base), b=_tokens(current), autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            out.append(("eq", "".join(matcher.a[i1:i2])))
        else:
            if i2 > i1:
                out.append(("del", "".join(matcher.a[i1:i2])))
            if j2 > j1:
                out.append(("ins", "".join(matcher.b[j1:j2])))
    merged: list[tuple[str, str]] = []
    for kind, text in out:
        if not text:
            continue
        if merged and merged[-1][0] == kind:
            merged[-1] = (kind, merged[-1][1] + text)
        else:
            merged.append((kind, text))
    return merged


# ---------------- 5.1 导出：带修订与批注的两列对照 Word ----------------


class ExchangeService:
    def __init__(self, workspaces: WorkspaceService | None = None, editing: EditingService | None = None,
                 repo: Repository | None = None, gateway: EngineGateway | None = None,
                 settings: Settings | None = None):
        self.workspaces = workspaces or get_workspace_service()
        self.editing = editing or get_editing_service()
        self.repo = repo or Repository(get_database())
        self.gateway = gateway or get_gateway()
        self.settings = settings or get_settings()

    def _dir(self, ws: UnitWorkspace, tag: str) -> Path:
        stamp = now().strftime("%Y%m%d-%H%M%S-%f")
        target = self.settings.exports_dir / _safe(Path(ws.batch_root).name) / f"{stamp}-{tag}"
        target.mkdir(parents=True, exist_ok=True)
        return target

    def _effective(self, ws: UnitWorkspace) -> tuple[dict[str, str], dict[str, Any]]:
        drafts = {row["block_id"]: row for row in
                  self.repo.list_drafts(ws.workspace_id, ws.unit_id, status="active")}
        texts = {b.id: drafts[b.id]["text"] if b.id in drafts else b.en for b in ws.blocks}
        return texts, drafts

    def export_word(self, wid: str, unit_id: str, actor: str) -> dict:
        ws = self.workspaces.unit(wid, unit_id)
        texts, _drafts = self._effective(ws)
        comments = self.repo.list_comments(wid, unit_id)
        target = self._dir(ws, "校对用修订对照Word")
        path = target / f"校对用修订对照-{_safe(ws.label)}.docx"
        stats = write_review_docx(ws, texts, comments, path, actor=actor)
        self._remember_exported_comments(wid, unit_id, comments)
        self.repo.append_audit(action="word.export", actor=actor, wid=wid, unit_id=unit_id,
                               detail={"file": str(path), **stats})
        return {"file": _file_entry(path, "review_docx"), **stats}

    def _remember_exported_comments(self, wid: str, unit_id: str, comments: list[dict]) -> None:
        """登记本次写进 Word 的工作台批注指纹，回读时据此排除原件。

        累计保留而不是只留最后一次导出：批注之后被答复或标记已解决，外部稍后才回传更早的
        稿子时，那条批注仍是原件，不能又变回一条待采纳提案。
        """
        exported = [comment_fingerprint(c["block_id"], comment_text(c))
                    for c in comments if c["status"] == "open"]
        if not exported:
            return
        key = f"{EXPORTED_COMMENTS_KEY}:{wid}:{unit_id}"
        known = list((self.repo.cache_get(key) or {}).get("fingerprints") or [])
        merged = list(dict.fromkeys([*known, *exported]))
        self.repo.cache_put(key, "word_exported_comments",
                            {"fingerprints": merged[-EXPORTED_COMMENTS_KEEP:], "updated_at": now_iso()})

    def _exported_comment_fingerprints(self, wid: str, unit_id: str) -> set[str]:
        doc = self.repo.cache_get(f"{EXPORTED_COMMENTS_KEY}:{wid}:{unit_id}") or {}
        return set(doc.get("fingerprints") or [])

    # ---------------- 5.2 导入 ----------------
    def import_word(self, wid: str, unit_id: str, data: bytes, filename: str, actor: str) -> WordImportReport:
        if len(data) > self.settings.max_upload_mb * 1024 * 1024:
            raise Unprocessable(f"文件超过 {self.settings.max_upload_mb}MB 上限", code="UPLOAD_TOO_LARGE")
        ws = self.workspaces.unit(wid, unit_id)
        if ws.readonly:
            raise Forbidden("只读批次不能导入校对稿", code="BATCH_READONLY")
        texts, _drafts = self._effective(ws)
        try:
            rows, comments = parse_review_docx(data, block_ids=[b.id for b in ws.blocks])
        except Unprocessable:
            raise
        except Exception as exc:  # noqa: BLE001
            raise Unprocessable(f"无法解析 Word：{exc}", code="DOCX_UNREADABLE") from exc
        report = build_word_proposals(rows, comments, ws, texts,
                                      exported_comments=self._exported_comment_fingerprints(wid, unit_id))
        report.import_id = short_id("wi_")
        report.workspace_id, report.unit_id = wid, unit_id
        report.file_sha256 = hashlib.sha256(data).hexdigest()
        report.filename = filename
        report.generated_at = now_iso()
        # 上传件留在 runtime/imports 以备复核；提案存库，逐条处置。
        imports = self.settings.runtime_dir / "imports" / report.import_id
        imports.mkdir(parents=True, exist_ok=True)
        (imports / _safe(filename or "upload.docx")).write_bytes(data)
        self.repo.cache_put(f"word-import:{report.import_id}", "word_import",
                            {"report": report.model_dump(), "actor": actor,
                             "baseline": texts})
        self.repo.append_audit(action="word.import", actor=actor, wid=wid, unit_id=unit_id,
                               detail={"import": report.import_id, "filename": filename,
                                       "sha256": report.file_sha256, "rows": report.rows,
                                       "matched": report.matched, "unmatched": report.unmatched,
                                       "split_rows": report.split_rows,
                                       "original_comments": report.original_comments,
                                       "proposals": len(report.proposals)})
        return report

    def list_word_imports(self, wid: str, unit_id: str) -> list[WordImportReport]:
        out = [WordImportReport(**doc["report"]) for doc in self._imports(wid, unit_id, "word_import")]
        for report in out:
            report.proposals = [p for p in report.proposals if p.status == "pending"]
        return [r for r in out if r.proposals]

    def _imports(self, wid: str, unit_id: str, kind: str) -> Iterator[dict]:
        for row in self.repo.query_audit(action="word.import" if kind == "word_import" else "sheet.import",
                                         wid=wid, unit_id=unit_id, limit=50):
            import_id = str((row.get("detail") or {}).get("import") or "")
            doc = self.repo.cache_get(f"{kind.replace('_', '-')}:{import_id}") if import_id else None
            if doc and doc.get("report", {}).get("workspace_id") == wid:
                yield doc

    def _find_proposal(self, wid: str, unit_id: str, import_id: str, proposal_id: str):
        doc = self.repo.cache_get(f"word-import:{import_id}")
        if not doc or doc["report"]["workspace_id"] != wid or doc["report"]["unit_id"] != unit_id:
            raise NotFound("导入记录不存在", code="IMPORT_NOT_FOUND")
        report = WordImportReport(**doc["report"])
        proposal = next((p for p in report.proposals if p.id == proposal_id), None)
        if proposal is None:
            raise NotFound("提案不存在", code="PROPOSAL_NOT_FOUND")
        if proposal.status != "pending":
            raise Unprocessable("该提案已处置", code="PROPOSAL_ALREADY_DECIDED")
        return doc, report, proposal

    def decide_word(self, wid: str, unit_id: str, import_id: str, proposal_id: str,
                    req: ExchangeDecision, actor: str) -> dict:
        doc, report, proposal = self._find_proposal(wid, unit_id, import_id, proposal_id)
        ws = self.workspaces.unit(wid, unit_id)
        block = ws.block(proposal.block_id) if proposal.block_id else None
        result: dict[str, Any] = {"proposal": proposal.id, "action": req.action}
        if req.action == "reject":
            proposal.status = "rejected"
        elif proposal.kind in {"comment", "move_request"}:
            if block is None:
                raise NotFound("批注对应的块不存在", code="BLOCK_NOT_FOUND")
            # 人工没另写文字时，沿用外部批注原文。
            external = proposal.comments[0] if proposal.comments else None
            text = req.text if req.text is not None else (external.text if external else proposal.new_text)
            if proposal.kind == "move_request":
                created = self.editing.add_comment(wid, unit_id, CommentCreate(
                    block_id=block.id, kind="structure", body=f"[结构调整申请] {text}",
                    anchor_text=block.cn[:40]), actor)
            else:
                created = self.editing.add_comment(wid, unit_id, CommentCreate(
                    block_id=block.id, kind="objection" if "？" in text or "?" in text else "supplement",
                    body=f"[校对稿·{external.author if external and external.author else '外部'}] {text}",
                    anchor_text=block.en[:40]), actor)
            result["comment"] = created.model_dump()
            proposal.status = "accepted"
        else:  # replace / split_merge → 草稿
            if block is None:
                raise NotFound("块不存在", code="BLOCK_NOT_FOUND")
            new_text = req.text if req.text is not None else proposal.new_text
            if not new_text.strip():
                raise Unprocessable("采纳的文本为空", code="EMPTY_BLOCK")
            draft = self.repo.get_draft(wid, unit_id, block.id)
            current_rev = int(draft["rev"]) if draft else 0
            # 导入后这段在网页里改过、或导入时已标冲突：外部改稿不能直接覆盖，必须由人给出合并后的
            # 文本。比较的是「当前生效稿 ↔ 导入基线」，而不是只看活动草稿：导入后这段若已正式落稿，
            # 活动草稿没了但磁盘正文已经是新的，只盯草稿会误判成「没改过」，旧外部文本就绕过合并
            # 覆盖了新落稿。
            current_text = str(draft["text"]) if draft else block.en
            baseline = str(doc.get("baseline", {}).get(block.id) or "")
            changed_since_import = current_text != baseline
            if req.text is None and (proposal.conflict or changed_since_import):
                raise Unprocessable("这段在导出后已在网页里改过或落稿，请粘贴合并后的文本再采纳",
                                    code="WORD_IMPORT_CONFLICT")
            response = self.editing.put_draft(wid, unit_id, block.id, DraftPutRequest(
                text=new_text, base_rev=current_rev, base_output_version=block.output_version), actor)
            result["draft"] = response.draft.model_dump()
            proposal.status = "accepted"
        proposal.decided_by = actor
        proposal.decided_at = now_iso()
        doc["report"] = report.model_dump()
        self.repo.cache_put(f"word-import:{import_id}", "word_import", doc)
        self.repo.append_audit(action="word.decide", actor=actor, wid=wid, unit_id=unit_id,
                               block_id=proposal.block_id or "",
                               detail={"import": import_id, "proposal": proposal.id,
                                       "kind": proposal.kind, "decision": req.action})
        result["status"] = proposal.status
        return result

    # ---------------- 5.3 审核表 ----------------
    def export_sheet(self, wid: str, unit_id: str, actor: str) -> dict:
        ws = self.workspaces.unit(wid, unit_id)
        ref = self.workspaces.find_unit(wid, unit_id)
        target = self._dir(ws, "审核表")
        files: list[dict[str, str]] = []
        if ws.track == "ledger":
            args = ["--book=" + (ref.book_slug or ws.book_slug), "artifacts", "--purpose=review",
                    f"--out={target}", f"--batch=R{now().strftime('%Y%m%d%H%M%S')}"]
            args.append(f"--chapter={ref.unit}" if not ref.volume else f"--volume={ref.volume}")
            res = self.gateway.run_tool("ledger_cli", args, book_slug=ref.book_slug, output_root=Path(ws.batch_root),
                                       mode=ws.batch_kind, timeout=600, writable=True)
            if not res.ok:
                raise Unprocessable(f"台账审核表导出失败（exit={res.returncode}）：{(res.stderr or res.stdout)[-400:].strip()}",
                                    code="SHEET_EXPORT_FAILED")
            for path in sorted(target.iterdir()):
                if path.is_file():
                    files.append(_file_entry(path, "review_sheet" if path.suffix == ".xlsx" else "sheet_manifest"))
        else:
            prefix = f"{ref.volume}-译稿审核输出表" if ref.volume else f"{ref.unit}-译稿审核输出表"
            def latest(paths):
                return sorted((p for p in paths if p.is_file() and ".bak" not in p.name),
                              key=lambda p: p.stat().st_mtime, reverse=True)

            candidates = list(Path(ws.batch_root).glob("*.xlsx"))
            source = latest(p for p in candidates if
                            f"-{ref.unit}-单章-译稿审核输出表-" in p.name)
            if not source:
                source = latest(p for p in candidates if p.name.startswith(prefix + "-"))
            if not source:
                raise NotFound("批次里没有找到旧轨审核表", code="SHEET_NOT_FOUND")
            product = target / source[0].name
            shutil.copy2(source[0], product)
            self._prefill_legacy_sheet(ws, ref.unit, product)
            sidecar = Path(str(source[0]) + ".manifest.json")
            if sidecar.is_file():
                shutil.copy2(sidecar, target / sidecar.name)
            files.append(_file_entry(target / source[0].name, "review_sheet"))
            if sidecar.is_file():
                files.append(_file_entry(target / sidecar.name, "sheet_manifest"))
        self.repo.append_audit(action="sheet.export", actor=actor, wid=wid, unit_id=unit_id,
                               detail={"files": files})
        return {"files": files}

    def _prefill_legacy_sheet(self, ws: UnitWorkspace, chapter: str, product: Path) -> None:
        import openpyxl

        notes: dict[str, list[dict]] = {}
        for note in self.repo.list_comments(ws.workspace_id, ws.unit_id):
            if note["status"] != "needs_reattach":
                notes.setdefault(note["block_id"], []).append(note)
        if not notes:
            return
        workbook = openpyxl.load_workbook(product, rich_text=True)
        try:
            if chapter not in workbook.sheetnames:
                return
            sheet = workbook[chapter]
            if not any(sheet.cell(2, col).value is not None for col in range(11, 21)):
                return
            anchors = _sheet_anchors(ws.blocks)
            placed: set[str] = set()
            for row in sheet.iter_rows(min_row=3, max_col=20):
                match = anchors.get(normalize_cn(_cell(row[5].value)))
                if match is None:
                    continue
                block, sentence_no = match
                for note in notes.get(block.id, []):
                    if note["id"] in placed or sentence_no not in (None, note["sentence_no"] or 1):
                        continue
                    col = {"objection": 11, "query_source": 12, "query_term": 12,
                           "idiom": 13}.get(note["kind"], 14)
                    cell = row[col - 1]
                    if isinstance(cell, openpyxl.cell.cell.MergedCell) or cell.data_type == "f":
                        continue
                    cell.value = "\n".join(filter(None, (_cell(cell.value), note["body"])))
                    cell.data_type = "s"
                    placed.add(note["id"])
            if placed:
                workbook.save(product)
        finally:
            workbook.close()

    def import_sheet(self, wid: str, unit_id: str, data: bytes, filename: str,
                     product_path: str, actor: str) -> SheetImportReport:
        if len(data) > self.settings.max_upload_mb * 1024 * 1024:
            raise Unprocessable(f"文件超过 {self.settings.max_upload_mb}MB 上限", code="UPLOAD_TOO_LARGE")
        ws = self.workspaces.unit(wid, unit_id)
        if ws.readonly:
            raise Forbidden("只读批次不能导入审核表", code="BATCH_READONLY")
        ref = self.workspaces.find_unit(wid, unit_id)
        if not (product_path or "").strip():
            # 没指定原件：默认用本章最近一次导出的审核表。
            product_path = self._latest_sheet_product(wid, unit_id)
            if not product_path:
                raise NotFound("请先导出审核表，再导入填好的表", code="SHEET_PRODUCT_REQUIRED")
        uploaded = self.settings.exports_dir / "_uploads" / (short_id("up_") + ".xlsx")
        uploaded.parent.mkdir(parents=True, exist_ok=True)
        uploaded.write_bytes(data)
        try:
            if ws.track == "ledger":
                report = self._import_ledger_sheet(ws, ref, uploaded, product_path)
            else:
                report = self._import_legacy_sheet(ws, ref, uploaded, product_path)
        finally:
            uploaded.unlink(missing_ok=True)
        report.import_id = short_id("si_")
        report.workspace_id, report.unit_id = wid, unit_id
        report.filename = filename
        report.file_sha256 = hashlib.sha256(data).hexdigest()
        report.generated_at = now_iso()
        self.repo.cache_put(f"sheet-import:{report.import_id}", "sheet_import",
                            {"report": report.model_dump(), "actor": actor})
        self.repo.append_audit(action="sheet.import", actor=actor, wid=wid, unit_id=unit_id,
                               detail={"import": report.import_id, "filename": filename,
                                       "sha256": report.file_sha256, "rows": report.rows,
                                       "accepted_rows": report.accepted_rows,
                                       "rejected_rows": report.rejected_rows,
                                       "proposals": len(report.proposals)})
        return report

    def _latest_sheet_product(self, wid: str, unit_id: str) -> str:
        for row in self.repo.query_audit(action="sheet.export", wid=wid, unit_id=unit_id, limit=1):
            files = (row.get("detail") or {}).get("files") or []
            return str(next((f["path"] for f in files if f.get("kind") == "review_sheet"), "")) if files and isinstance(files[0], dict) else ""
        return ""

    def _import_ledger_sheet(self, ws, ref, filled: Path, product_path: str) -> SheetImportReport:
        product, manifest = self._resolve_product(product_path, filled, suffix=".xlsx")
        res = self.gateway.run_tool("ledger_cli", [
            "--book=" + (ref.book_slug or ws.book_slug), "review", "readback",
            f"--product={product}", f"--filled={filled}", f"--manifest={manifest}",
        ], book_slug=ref.book_slug, output_root=Path(ws.batch_root), mode=ws.batch_kind, timeout=600)
        try:
            parsed = json.loads(res.stdout or "{}")
        except ValueError:
            parsed = {}
        accepted = parsed.get("accepted") or []
        rejected = parsed.get("rejected") or []
        unread = parsed.get("unread") or []
        report = SheetImportReport(
            rows=len(accepted) + len(rejected) + len(unread), accepted_rows=len(accepted),
            rejected_rows=len(rejected), unread_rows=len(unread),
            rejected=[{"loc_key": r.get("loc_key"), "reason": r.get("reason")} for r in rejected][:200],
            rejected_all=bool(rejected) or res.returncode != 0)
        index = {b.id: b for b in ws.blocks}
        for row in accepted:
            block = index.get(str(row.get("block_id") or ""))
            if block is None or not str(row.get("text") or "").strip():
                continue
            report.proposals.append(SheetProposal(
                id=short_id("sp_"), block_id=block.id, e_id=str(row.get("e_id") or ""),
                kind="note", text=str(row["text"]), loc_key=str(row.get("loc_key") or "")))
        if rejected or res.returncode != 0:
            report.warnings.append("有受审内容被改动或无法回读的行（见 rejected）；这些行不会进入提案。")
        if unread:
            report.warnings.append(f"{len(unread)} 行未回读（清单里有、表里没有）。")
        return report

    def _import_legacy_sheet(self, ws, ref, filled: Path, product_path: str) -> SheetImportReport:
        import openpyxl

        product, _manifest = self._resolve_product(product_path, filled, suffix=".xlsx")
        try:
            original = openpyxl.load_workbook(product, rich_text=True, data_only=True)
            current = openpyxl.load_workbook(filled, rich_text=True, data_only=True)
        except Exception as exc:  # noqa: BLE001
            raise Unprocessable(f"无法读取审核表：{exc}", code="SHEET_UNREADABLE") from exc
        report = SheetImportReport()
        index = _sheet_anchors(ws.blocks)
        for sheet in current.worksheets:
            if sheet.title.strip().startswith("填表说明"):
                continue
            origin = original[sheet.title] if sheet.title in original.sheetnames else None
            if origin is None:
                report.rejected.append({"loc_key": sheet.title, "reason": "上传表里多出了原件没有的工作表"})
                report.rejected_all = True
                continue
            if ref.unit in original.sheetnames and sheet.title != ref.unit:
                continue
            max_col = max((c.column for row in origin.iter_rows(min_row=1, max_row=2) for c in row if c.value is not None),
                          default=0)
            if max_col <= 10:
                report.warnings.append(f"{sheet.title}：只有 A–J 列（10 列书目的只读审核表），没有人工列可回读。")
                continue
            origin_rows: dict[tuple, list] = {}
            for row in origin.iter_rows(min_row=3):
                key = tuple(_cell(c.value) for c in row[:10])
                if any(key):
                    origin_rows.setdefault(key, []).append(row)
            for row in sheet.iter_rows(min_row=3):
                cells = list(row)
                key = tuple(_cell(c.value) for c in cells[:10])
                human = [(HUMAN_COLUMNS[i - 10], _cell(cells[i].value)) for i in range(10, min(len(cells), 20))
                         if i < len(cells) and _cell(cells[i].value)]
                if not any(key) and not human:
                    continue
                report.rows += 1
                matches = origin_rows.get(key)
                if not matches:
                    report.rejected_rows += 1
                    report.rejected.append({"loc_key": f"{sheet.title}!{row[0].row}",
                                           "reason": "受审内容被修改：A–J 与原件不一致"})
                    report.rejected_all = True
                    continue
                origin_row = matches[0]
                before = {col: _cell(origin_row[10 + HUMAN_COLUMNS.index(col)].value)
                          for col, _ in human}
                changed = [(col, text) for col, text in human if text != before.get(col, "")]
                if not changed:
                    report.accepted_rows += 1
                    continue
                match = index.get(normalize_cn(_cell(cells[5].value)))
                if match is None:
                    report.rejected_rows += 1
                    report.rejected.append({"loc_key": f"{sheet.title}!{row[0].row}",
                                           "reason": "按中文原文找不到对应块"})
                    continue
                block, sentence_no = match
                report.accepted_rows += 1
                notes = [f"{col}: {text}" for col, text in changed if col != "P"]
                p_text = next((text for col, text in changed if col == "P"), "")
                if p_text and sentence_no is not None:
                    # 旧轨每行可能只覆盖一个中文句，不能用其 P 列覆盖整个段。
                    notes.append(f"P: {p_text}")
                    p_text = ""
                has_state = block.has_draft or block.confirmed
                if notes:
                    report.proposals.append(SheetProposal(
                        id=short_id("sp_"), block_id=block.id, kind="note", text="\n".join(notes),
                        loc_key=f"{sheet.title}!{row[0].row}", sentence_no=sentence_no, conflict=False))
                if p_text:
                    report.proposals.append(SheetProposal(
                        id=short_id("sp_"), block_id=block.id, kind="replace", text=p_text,
                        loc_key=f"{sheet.title}!{row[0].row}",
                        # 防双源改稿冲突：这段在网页里已有草稿或确认时，外部 P 列不得直接覆盖。
                        conflict=has_state))
        original.close()
        current.close()
        return report

    def _resolve_product(self, product_path: str, fallback: Path, *, suffix: str) -> tuple[Path, Path | None]:
        """原件必须是我们自己导出到 runtime/exports 的产物，防止拿任意文件当「原件」。"""
        target = Path(product_path or "").resolve()
        root = self.settings.exports_dir.resolve()
        try:
            target.relative_to(root)
            inside = target != root
        except ValueError:
            inside = False
        if not inside or target.suffix != suffix or not target.is_file():
            raise Forbidden("原件必须是本工作台导出到 runtime/exports 的文件", details={"path": str(target)})
        manifest = Path(str(target) + ".manifest.json")
        return target, manifest if manifest.is_file() else None

    def decide_sheet(self, wid: str, unit_id: str, import_id: str, proposal_id: str,
                     req: ExchangeDecision, actor: str) -> dict:
        doc = self.repo.cache_get(f"sheet-import:{import_id}")
        if not doc or doc["report"]["workspace_id"] != wid or doc["report"]["unit_id"] != unit_id:
            raise NotFound("导入记录不存在", code="IMPORT_NOT_FOUND")
        report = SheetImportReport(**doc["report"])
        proposal = next((p for p in report.proposals if p.id == proposal_id), None)
        if proposal is None or proposal.status != "pending":
            raise NotFound("提案不存在或已处置", code="PROPOSAL_NOT_FOUND")
        ws = self.workspaces.unit(wid, unit_id)
        block = ws.block(proposal.block_id)
        if block is None:
            raise NotFound("块不存在", code="BLOCK_NOT_FOUND")
        result: dict[str, Any] = {"proposal": proposal.id, "action": req.action}
        if req.action == "reject":
            proposal.status = "rejected"
        elif proposal.kind == "note":
            created = self.editing.add_comment(wid, unit_id, CommentCreate(
                block_id=block.id, kind="supplement",
                body=f"[审核表 {proposal.loc_key}] {req.text if req.text is not None else proposal.text}",
                anchor_text=block.en[:40], sentence_no=proposal.sentence_no), actor)
            result["comment"] = created.model_dump()
            proposal.status = "accepted"
        else:
            # 防双源改稿覆盖：P 列与网页草稿/确认冲突时，外部改稿不能直接落草稿，
            # 必须由人给出合并后的文本（与 Word 导入同一纪律；服务端拦截，不靠按钮置灰）。
            draft = self.repo.get_draft(wid, unit_id, block.id)
            conflict = proposal.conflict or block.confirmed or bool(draft)
            if conflict and req.text is None:
                raise Unprocessable("这段在网页已有草稿或确认，外部 P 列改稿必须粘贴合并文本后再采纳",
                                    code="SHEET_IMPORT_CONFLICT")
            new_text = req.text if req.text is not None else proposal.text
            if not new_text.strip():
                raise Unprocessable("采纳的文本为空", code="EMPTY_BLOCK")
            response = self.editing.put_draft(wid, unit_id, block.id, DraftPutRequest(
                text=new_text, base_rev=int(draft["rev"]) if draft else 0,
                base_output_version=block.output_version), actor)
            result["draft"] = response.draft.model_dump()
            result["conflict"] = conflict
            proposal.status = "accepted"
        proposal.decided_by, proposal.decided_at = actor, now_iso()
        doc["report"] = report.model_dump()
        self.repo.cache_put(f"sheet-import:{import_id}", "sheet_import", doc)
        self.repo.append_audit(action="sheet.decide", actor=actor, wid=wid, unit_id=unit_id,
                               block_id=block.id, detail={"import": import_id, "proposal": proposal.id,
                                                          "kind": proposal.kind, "decision": req.action})
        result["status"] = proposal.status
        return result

    def list_sheet_imports(self, wid: str, unit_id: str) -> list[SheetImportReport]:
        out = []
        for doc in self._imports(wid, unit_id, "sheet_import"):
            report = SheetImportReport(**doc["report"])
            report.proposals = [p for p in report.proposals if p.status == "pending"]
            if report.proposals:
                out.append(report)
        return out


def _cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def _sheet_anchors(blocks) -> dict:
    """Resolve a source excerpt only when it identifies one block and sentence."""
    anchors = {}
    for block in blocks:
        whole = normalize_cn(block.cn)
        entries = [(whole, None)]
        entries.extend((key, n) for n, sentence in enumerate(block.cn_sentences, 1)
                       if (key := normalize_cn(sentence)) != whole)
        for key, sentence_no in entries:
            if key:
                anchors[key] = (block, sentence_no) if key not in anchors else None
    return anchors


def _safe(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]+", "-", name).strip() or "unit"


_service: ExchangeService | None = None


def get_exchange_service() -> ExchangeService:
    global _service
    if _service is None:
        _service = ExchangeService()
    return _service


def _file_entry(path: Path, kind: str) -> dict[str, str]:
    return {"kind": kind, "name": path.name, "path": str(path), "sha256": sha256_file(path),
            "bytes": str(path.stat().st_size)}


# ---------------- docx 写出（原生修订 + 原生批注） ----------------


def write_review_docx(ws: UnitWorkspace, texts: dict[str, str], comments: list[dict],
                      path: Path, *, actor: str = "workbench", external: bool = False) -> dict:
    """写出两列对照校对稿。external=True 时修订作者不带工作台前缀（模拟外部编辑器，仅测试用）。"""
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    author = actor or "工作台"
    revision_author = author if external else WB_AUTHOR_PREFIX + author
    date = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    doc = Document()
    if any(c["status"] == "open" for c in comments) and not hasattr(doc, "add_comment"):
        # Document.add_comment 自 python-docx 1.2 才提供；依赖约束已提到 1.2，这里是升级后
        # 旧环境仍被保留时的显式失败，而不是在写批注时抛 AttributeError。
        raise Unprocessable("当前 python-docx 不支持批注（需 1.2 及以上），无法导出带批注的校对稿",
                            code="DOCX_COMMENT_UNSUPPORTED")
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    normal.paragraph_format.line_spacing = 1.5
    heading = doc.add_heading(f"{ws.book_name} · {ws.label}（校对用修订对照稿）", level=1)
    note = doc.add_paragraph(
        "左列为中文只读基准，右列为英文当前稿。工作台相对基线的改动以 Word 修订（插入/删除）呈现，"
        "未决批注以批注气泡呈现；请直接在右列以修订模式修改并回复批注，发回后由工作台逐条导入。")
    table = doc.add_table(rows=1, cols=2)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    header_props = OxmlElement("w:trPr")
    header_props.append(OxmlElement("w:tblHeader"))
    table.rows[0]._tr.insert(0, header_props)
    for cell, label in zip(table.rows[0].cells, ("中文（只读基准）", "英文（请以修订模式修改）")):
        cell.text = label
        _shade(cell, "E6E6E6")
    by_block: dict[str, list[dict]] = {}
    for comment in comments:
        by_block.setdefault(comment["block_id"], []).append(comment)
    counter = iter(range(1, 100000))
    inserted = deleted = commented = 0
    for block in ws.blocks:
        row = table.add_row().cells
        row[0].text = block.cn
        # 稳定块标识写进左格书签：对块时优先于中文指纹，同章两段中文相同也不会认错。
        # 书签不可见、不占字数，Word 往返会保留；被外部删掉时退回中文指纹对块。
        _bookmark(row[0].paragraphs[0], block_bookmark(block.id), next(counter))
        if block.kind == "title":
            _shade(row[0], "F4F4F4")
            _shade(row[1], "F4F4F4")
        paragraph = row[1].paragraphs[0]
        current = texts.get(block.id, block.en)
        for kind, text in word_revisions(block.en, current):
            if kind == "eq":
                paragraph.add_run(text)
            else:
                wrapper = OxmlElement("w:ins" if kind == "ins" else "w:del")
                wrapper.set(qn("w:id"), str(next(counter)))
                wrapper.set(qn("w:author"), revision_author)
                wrapper.set(qn("w:date"), date)
                run = OxmlElement("w:r")
                node = OxmlElement("w:t" if kind == "ins" else "w:delText")
                node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
                node.text = text
                run.append(node)
                wrapper.append(run)
                paragraph._p.append(wrapper)
                if kind == "ins":
                    inserted += 1
                else:
                    deleted += 1
        open_comments = [c for c in by_block.get(block.id, []) if c["status"] == "open"]
        if not open_comments:
            continue
        anchor = paragraph.add_run("")
        for comment in open_comments:
            doc.add_comment(runs=anchor, text=comment_text(comment),
                            author=comment.get("actor") or author, initials=WB_INITIALS)
            commented += 1
    for row in table.rows:
        row.cells[0].width = Cm(7.9)
        row.cells[1].width = Cm(7.9)
    doc.save(str(path))
    return {"insertions": inserted, "deletions": deleted, "comments": commented,
            "rows": len(table.rows) - 1}


def _shade(cell, color: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), color)
    cell._tc.get_or_add_tcPr().append(shd)


def _bookmark(paragraph, name: str, ident: int) -> None:
    """在段落首尾放一对书签（w:bookmarkStart / w:bookmarkEnd），不改变任何可见文字。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(ident))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(ident))
    # w:p 的第一个子元素若是 w:pPr 必须留在最前，书签起点放在它之后。
    if paragraph._p.pPr is not None:
        paragraph._p.pPr.addnext(start)
    else:
        paragraph._p.insert(0, start)
    paragraph._p.append(end)


# ---------------- docx 解析（stdlib，只读修订与批注） ----------------


def _check_zip(data: bytes) -> None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            total = sum(info.file_size for info in archive.infolist())
            if total > MAX_UNCOMPRESSED:
                raise Unprocessable("解压后超过 100MB，疑似压缩炸弹", code="DOCX_TOO_LARGE")
    except zipfile.BadZipFile as exc:
        raise Unprocessable("不是有效的 docx 文件", code="DOCX_INVALID") from exc


def _xml(archive: zipfile.ZipFile, name: str) -> ET.Element | None:
    if name not in archive.namelist():
        return None
    raw = archive.read(name)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise Unprocessable("文档含有 DTD / 实体声明，已拒绝解析", code="DOCX_ENTITY_FORBIDDEN")
    return ET.fromstring(raw)


def _walk(el: ET.Element, state: str, emit, mark=None, author: str = "", mark_block=None) -> None:
    """按文档顺序遍历：w:ins / w:del 内的文本分别标记（含修订作者），其它容器原样下钻。"""
    for child in el:
        tag = child.tag
        if tag == W_NS + "ins":
            _walk(child, "ins", emit, mark, child.get(W_NS + "author") or "", mark_block)
        elif tag == W_NS + "del":
            _walk(child, "del", emit, mark, child.get(W_NS + "author") or "", mark_block)
        elif tag == W_NS + "r":
            for node in child:
                if node.tag == W_NS + "t":
                    emit(state, node.text or "", author)
                elif node.tag == W_NS + "delText":
                    emit("del", node.text or "", author)
                elif node.tag == W_NS + "tab":
                    emit(state, "\t", author)
                elif node.tag == W_NS + "br":
                    emit(state, "\n", author)
                elif node.tag == W_NS + "commentReference":
                    if mark is not None:
                        mark(node.get(W_NS + "id"))
        elif tag in (W_NS + "pPr", W_NS + "rPr", W_NS + "sdtPr"):
            continue
        else:
            if tag == W_NS + "bookmarkStart" and mark_block is not None:
                mark_block(child.get(W_NS + "name") or "")
            if tag == W_NS + "commentRangeStart" and mark is not None:
                mark(child.get(W_NS + "id"))
            _walk(child, state, emit, mark, author, mark_block)


def _paragraph_text(p: ET.Element, mark=None, mark_block=None) -> tuple[str, list[tuple[str, str, str]], bool]:
    revisions: list[tuple[str, str, str]] = []

    def emit(kind: str, text: str, author: str = "") -> None:
        if not text:
            return
        if revisions and revisions[-1][0] == kind and revisions[-1][2] == author:
            revisions[-1] = (kind, revisions[-1][1] + text, author)
        else:
            revisions.append((kind, text, author))

    _walk(p, "eq", emit, mark, mark_block=mark_block)
    final = "".join(text for kind, text, _ in revisions if kind != "del")
    ppr = p.find(W_NS + "pPr")
    mark_deleted = False
    if ppr is not None:
        rpr = ppr.find(W_NS + "rPr")
        mark_deleted = rpr is not None and rpr.find(W_NS + "del") is not None
    return final, revisions, mark_deleted


def parse_review_docx(data: bytes, block_ids: list[str] | None = None) -> tuple[list[DocxRow], dict[str, DocxComment]]:
    """解包 docx，读出表格行（最终态、修订、批注、块标识）与全部批注。

    block_ids 是本章的块 ID 集合：导出稿左格书签里存的是块 ID 的摘要，用它反查回块 ID。
    """
    _check_zip(data)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        document = _xml(archive, "word/document.xml")
        if document is None:
            raise Unprocessable("docx 缺少 document.xml", code="DOCX_INVALID")
        comments_el = _xml(archive, "word/comments.xml")
    comments: dict[str, DocxComment] = {}
    if comments_el is not None:
        for item in comments_el.iter(W_NS + "comment"):
            text, _rev, _m = _paragraph_text(item)
            comments[item.get(W_NS + "id") or ""] = DocxComment(
                id=item.get(W_NS + "id") or "", author=item.get(W_NS + "author") or "",
                initials=item.get(W_NS + "initials") or "",
                date=item.get(W_NS + "date") or "", text=text)
    known_blocks = {block_bookmark(block_id): block_id for block_id in block_ids or []}
    body = document.find(W_NS + "body")
    rows: list[DocxRow] = []
    if body is None:
        return rows, comments

    def take(left: ET.Element | None, right: ET.Element | None) -> None:
        comment_ids: list[str] = []
        block_marks: list[str] = []
        cn_text = en_final = ""
        cn_rev: list[tuple[str, str, str]] = []
        en_rev: list[tuple[str, str, str]] = []
        mark_deleted = False
        for el, side in ((left, "cn"), (right, "en")):
            if el is None:
                continue
            parts_final: list[str] = []
            for p in el.iter(W_NS + "p"):
                final, revisions, deleted_mark = _paragraph_text(
                    p, mark=comment_ids.append,
                    mark_block=block_marks.append if side == "cn" else None)
                parts_final.append(final)
                (en_rev if side == "en" else cn_rev).extend(revisions)
                mark_deleted = mark_deleted or deleted_mark
            if side == "en":
                en_final = "\n".join(parts_final)
            else:
                cn_text = "\n".join(parts_final)
        # 左格里出现多个不同的块标识（例如外部把两行并成了一格）时不猜，退回中文对块。
        marked = {known_blocks[name] for name in block_marks if name in known_blocks}
        rows.append(DocxRow(
            index=len(rows), cn_text=cn_text, en_final=en_final,
            revisions=[{"kind": k, "text": t, "author": a} for k, t, a in en_rev],
            cn_revisions=[{"kind": k, "text": t, "author": a} for k, t, a in cn_rev],
            merged_with_next=mark_deleted,
            comments=[comments[cid].model_dump() for cid in dict.fromkeys(comment_ids) if cid in comments],
            block_id=next(iter(marked)) if len(marked) == 1 else ""))

    has_table = any(child.tag == W_NS + "tbl" for child in body)
    for child in body:
        if child.tag == W_NS + "tbl":
            for position, tr in enumerate(child.findall(W_NS + "tr")):
                if _is_header_row(tr, position == 0):
                    continue
                cells = tr.findall(W_NS + "tc")
                take(cells[0] if cells else None, cells[1] if len(cells) > 1 else None)
        elif child.tag == W_NS + "p" and not has_table:
            take(None, child)      # 单栏文档：只有英文；两列稿里表外的说明段不算行
        elif child.tag == W_NS + "sdt" and not has_table:
            content = child.find(W_NS + "sdtContent")
            if content is not None:
                for p in content.findall(W_NS + "p"):
                    take(None, p)
    return rows, comments


HEADER_WORDS = re.compile(r"^(中文|汉语|英文|英语|原文|译文|来源|目标|只读|基准|修订|校对|对照|段|序号|块|ID|Chinese|English|"
                         r"Source|Target|Original|Translation|Paragraph|Text|Please|read|only|\s|[（）()：:·/\-—])+$", re.I)


def _is_header_row(tr: ET.Element, first: bool) -> bool:
    """表头行：带 w:tblHeader 标记，或位于表首且两格文字只由表头用语组成。"""
    props = tr.find(W_NS + "trPr")
    if props is not None and props.find(W_NS + "tblHeader") is not None:
        return True
    if not first:
        return False
    texts = [(node.text or "") for node in tr.iter(W_NS + "t")]
    joined = "".join(texts).strip()
    return bool(joined) and all(HEADER_WORDS.match(text.strip()) for text in texts if text.strip())


def build_word_proposals(rows: list[DocxRow], comments: dict[str, DocxComment],
                        ws: UnitWorkspace, texts: dict[str, str],
                        exported_comments: set[str] | None = None) -> WordImportReport:
    index = cn_index(ws.blocks)
    by_id = {block.id: block for block in ws.blocks}
    originals = exported_comments or set()
    report = WordImportReport(rows=len(rows), workspace_id=ws.workspace_id, unit_id=ws.unit_id)
    proposals: list[WordProposal] = []
    pending_split: WordProposal | None = None
    single_column = bool(rows) and not any(normalize_cn(row.cn_text) for row in rows)
    if single_column:
        # 单栏英文校对稿（历史真实样本的形态）：没有左列可对，按顺序与块做相似度对齐。
        _align_single_column(rows, ws)
    for row in rows:
        block = row_block(row, index, by_id)
        if block is None:
            if pending_split is not None and not normalize_cn(row.cn_text):
                # 上一段的续行（拆段）：并入同一个提案，软换行合并。
                pending_split.parts.append(row)
                pending_split.new_text = _join_soft(pending_split.parts)
                report.split_rows += 1
                continue
            report.unmatched += 1
            if len(report.warnings) < 20:
                _explain_unmatched(row, ws, report.warnings)
            continue
        report.matched += 1
        base = block.en
        current = texts.get(block.id, base)
        final = row.en_final.strip()
        own = [r for r in row.revisions if r["author"].startswith(WB_AUTHOR_PREFIX)]
        changed = [r for r in row.revisions if r["kind"] != "eq" and r not in own]
        if any(r["kind"] != "eq" for r in row.cn_revisions) and len(report.warnings) < 20:
            report.warnings.append(f"第 {row.index + 1} 行左列中文被改动，对块与采纳都以工作台原文为准")
        pending_split = None
        moved_from = _moved_from(final, block, ws.blocks, texts)
        if moved_from is not None:
            # 外部把另一段的整段内容搬到了本段：冻结块界不能直接改，登记结构调整申请交由人裁决。
            proposals.append(WordProposal(
                id=short_id("wp_"), kind="move_request", block_id=block.id, base_text=base,
                current_text=current, new_text=final, parts=[row],
                summary=(f"疑似把「{moved_from.cn[:18]}…」整段搬到本段；"
                         "登记结构调整申请，不直接改写草稿")))
        # 最终态与网页当前稿相同就没有可采纳的内容（例如导出稿原样返回）。
        elif final != current.strip():
            proposal = WordProposal(
                id=short_id("wp_"), kind="replace", block_id=block.id, base_text=base,
                current_text=current, new_text=final, parts=[row],
                summary=f"插入 {sum(1 for r in changed if r['kind'] == 'ins')} 处，删除 {sum(1 for r in changed if r['kind'] == 'del')} 处")
            proposals.append(proposal)
            pending_split = proposal
        for item in row.comments:
            comment = DocxComment(**item)
            if comment_fingerprint(block.id, comment.text) in originals:
                # 工作台自己导出的批注原样回来：原件已经在工作台里，再提一遍采纳就会重复创建。
                report.original_comments += 1
                continue
            summary = f"{comment.author or '外部'}：{comment.text[:80]}"
            if comment.initials == WB_INITIALS:
                # 带工作台批注标记却没有导出记录：正文被外部改过，或记录缺失。交给人判断。
                summary += "（带工作台批注标记但无导出记录，请核对是否为原件）"
            proposals.append(WordProposal(
                id=short_id("wp_"), kind="comment", block_id=block.id, base_text=base, new_text="",
                summary=summary, comments=[comment]))
    report.proposals = proposals
    for proposal in proposals:
        if proposal.kind in {"replace", "split_merge"} and proposal.block_id in texts:
            block = ws.block(proposal.block_id)
            # 外部编辑拿到的底稿（应用工作台导出的修订、拒绝外部修订）≠ 网页当前稿 → 两边各自改过，不能直接覆盖。
            if block is not None and proposal.parts:
                proposal.conflict = _external_conflict(proposal.parts[0], texts[proposal.block_id], base_text=block.en)
        if proposal.kind == "replace" and len(proposal.parts) > 1:
            proposal.kind = "split_merge"
            proposal.summary += f"；外部拆成 {len(proposal.parts)} 行，可合并软换行应用"
    return report


def cn_index(blocks) -> dict[str, Any]:
    """左列中文指纹 → 块。同一章里两段中文完全相同（英文不同）时指纹撞车，记为 None：
    宁可交给人工定位，也不默认挂到最后一个块上。"""
    index: dict[str, Any] = {}
    for block in blocks:
        key = normalize_cn(block.cn)
        index[key] = block if key not in index else None
    return index


def _explain_unmatched(row: DocxRow, ws: UnitWorkspace, warnings: list[str]) -> None:
    """没对上块的行：说清楚原因。中文在多个块里重复时列出候选块，交给人工定位。"""
    excerpt = row.cn_text[:30] or row.en_final[:30] or ""
    same_cn = [b.id for b in ws.blocks if normalize_cn(b.cn) == normalize_cn(row.cn_text)]
    if normalize_cn(row.cn_text) and len(same_cn) > 1:
        warnings.append(
            f"第 {row.index + 1} 行的中文与本章 {len(same_cn)} 个块相同（{'、'.join(same_cn[:6])}），"
            f"无法唯一对块，未生成任何提案；请人工定位：{excerpt}")
    else:
        warnings.append(f"第 {row.index + 1} 行找不到对应的块：{excerpt!r}")


def _moved_from(final: str, block, blocks: list, texts: dict[str, str]):
    """识别「整段搬移」：本段中文对得上，但英文与另一个块高度一致、与本段几乎无关。

    只做保守判定（长度足够、与别块相似度 ≥ 0.85、与本段 < 0.5），避免把普通改译误判成搬移；
    真正的去留与结构变更由人工在「结构调整申请」上裁决，绝不静默改块界。
    """
    probe = normalize_cn(final)
    if len(probe) < 20:
        return None
    own = normalize_cn(texts.get(block.id, block.en))
    if difflib.SequenceMatcher(None, probe, own).ratio() >= 0.5:
        return None
    best, best_ratio = None, 0.0
    for other in blocks:
        if other.id == block.id:
            continue
        ratio = difflib.SequenceMatcher(None, probe, normalize_cn(texts.get(other.id, other.en))).ratio()
        if ratio > best_ratio:
            best, best_ratio = other, ratio
    return best if best is not None and best_ratio >= 0.85 else None


def _external_conflict(part: DocxRow, current: str, *, base_text: str) -> bool:
    own = [r for r in part.revisions if r["author"].startswith(WB_AUTHOR_PREFIX)]
    external = [r for r in part.revisions if r["kind"] != "eq" and r not in own]
    if not own and not external:
        # 没有任何修订痕迹：看不出外部稿基于哪一版；网页已有草稿就按冲突处理。
        return current.strip() != base_text.strip()
    received = "".join(r["text"] for r in part.revisions
                       if r["kind"] == "eq" or r in own and r["kind"] == "ins" or r in external and r["kind"] == "del")
    return received.strip() != current.strip()


def row_block(row: DocxRow, index: dict[str, Any], by_id: dict[str, Any] | None = None):
    """取一行对应的块：稳定块标识优先，其次左列中文指纹，最后相似度兜底（阈值 0.92）。

    导出稿左格书签带块 ID（row.block_id），Word 往返会保留，优先用它。没有标识时只能靠
    中文：指纹撞车（同章重复中文）的键在 index 里是 None，相似度兜底若落在这样的键上
    同样返回 None——不猜，交给人工定位。
    """
    if row.block_id and by_id is not None:
        return by_id.get(row.block_id)
    if row.block_hint is not None:
        return index.get(row.block_hint)
    cn_norm = normalize_cn(row.cn_text)
    block = index.get(cn_norm)
    if block is None and cn_norm and index:
        best_key, _ = max(index.items(), key=lambda kv: difflib.SequenceMatcher(None, kv[0], cn_norm).ratio())
        if difflib.SequenceMatcher(None, best_key, cn_norm).ratio() >= 0.92:
            block = index[best_key]
    return block


def _align_single_column(rows: list[DocxRow], ws: UnitWorkspace) -> None:
    """单栏稿顺序对齐：块与行都去掉空白后比较相似度；一行可能对应多块（外部并段）或反之。"""
    blocks = ws.blocks
    bi = 0
    for row in rows:
        text = normalize_cn(row.en_final)
        if not text:
            continue
        best = None
        for j in range(bi, min(bi + 6, len(blocks))):
            ratio = difflib.SequenceMatcher(None, normalize_cn(blocks[j].en), text).ratio()
            if ratio >= 0.55 and (best is None or ratio > best[1]):
                best = (j, ratio)
        if best is None:
            continue
        bi = best[0]
        # 顺序对齐已经确定是哪个块：直接记块 ID，不再绕中文指纹（重复中文会撞车）。
        row.block_id = blocks[bi].id
        row.block_hint = normalize_cn(blocks[bi].cn)
        bi += 1


def _join_soft(parts: list[DocxRow]) -> str:
    return " ".join(part.en_final.strip() for part in parts if part.en_final.strip())
