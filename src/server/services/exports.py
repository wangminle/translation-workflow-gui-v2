"""L0 过程稿导出：六种格式，全部落在 runtime/exports，强制工作预览水印。"""
from __future__ import annotations

import difflib
import json
import re
import shutil
from pathlib import Path

from ..config import Settings, get_settings
from ..db import Repository, get_database
from ..domain.errors import Unprocessable
from ..domain.models import ExportRequest, ExportResult, UnitWorkspace
from ..util import atomic_write_text, now, now_iso, sha256_file
from .workspaces import WorkspaceService, get_workspace_service

WATERMARK = "工作预览稿 · 非正式交付"


def export_filename(ws, kind: str) -> str:
    """文件名必须含卷名：不同卷的同名章节不能互相覆盖。"""
    return f"{WATERMARK}-{_safe(ws.label or ws.name)}-{KINDS[kind]}"
KINDS = {
    "final_md": "校对稿-最终态.md",
    "revision_md": "校对稿-带修订.md",
    "comment_md": "校对稿-批注.md",
    "paragraph_json": "校对稿-段落.json",
    "bilingual_docx": "对照稿-中英.docx",
    "checklist_xlsx": "复核清单.xlsx",
    "checklist_md": "复核清单.md",
}


def _safe(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]+", "-", name).strip() or "unit"


def _inline_diff(old: str, new: str) -> str:
    old_words = re.findall(r"\S+\s*", old)
    new_words = re.findall(r"\S+\s*", new)
    matcher = difflib.SequenceMatcher(a=old_words, b=new_words, autojunk=False)
    out: list[str] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            out.append("".join(old_words[i1:i2]))
        else:
            if i1 != i2:
                out.append("~~" + "".join(old_words[i1:i2]).strip() + "~~")
            if j1 != j2:
                out.append("++" + "".join(new_words[j1:j2]).strip() + "++")
    return " ".join(piece for piece in out if piece).replace("~~ ", "~~").replace("++ ", "++")


class ExportService:
    def __init__(self, workspaces: WorkspaceService | None = None,
                 repo: Repository | None = None, settings: Settings | None = None):
        self.workspaces = workspaces or get_workspace_service()
        self.repo = repo or Repository(get_database())
        self.settings = settings or get_settings()

    def _dir(self, ws: UnitWorkspace) -> Path:
        stamp = now().strftime("%Y%m%d-%H%M%S-%f")
        batch = _safe(Path(ws.batch_root).name)
        target = self.settings.exports_dir / batch / stamp
        target.mkdir(parents=True, exist_ok=True)
        try:
            target.resolve().relative_to(self.settings.exports_dir.resolve())
        except ValueError as exc:
            raise Unprocessable("导出目录越界", code="EXPORT_PATH_FORBIDDEN") from exc
        return target

    def export(self, wid: str, req: ExportRequest) -> ExportResult:
        kinds = req.kinds or ["final_md"]
        for kind in kinds:
            if kind not in KINDS:
                raise Unprocessable(f"未知导出类型：{kind}", code="UNKNOWN_EXPORT_KIND")
        detail = self.workspaces.detail(wid)
        unit_ids = req.unit_ids or [u.unit_id for u in detail.units]
        target = None
        files: list[dict[str, str]] = []
        warnings: list[str] = []
        for unit_id in unit_ids:
            ws = self.workspaces.unit(wid, unit_id)
            target = target or self._dir(ws)
            drafts = {row["block_id"]: row["text"]
                      for row in self.repo.list_drafts(wid, unit_id, status="active")}
            texts = {b.id: drafts.get(b.id, b.en) for b in ws.blocks}
            comments = self.repo.list_comments(wid, unit_id)
            for kind in kinds:
                path = target / export_filename(ws, kind)
                if kind == "final_md":
                    atomic_write_text(path, self._final_md(ws, texts))
                elif kind == "revision_md":
                    atomic_write_text(path, self._revision_md(ws, texts))
                elif kind == "comment_md":
                    atomic_write_text(path, self._comment_md(ws, texts, comments))
                elif kind == "paragraph_json":
                    atomic_write_text(path, self._paragraph_json(ws, texts))
                elif kind == "bilingual_docx":
                    self._bilingual_docx(ws, texts, path)
                elif kind == "checklist_xlsx":
                    self._checklist_xlsx(ws, texts, path)
                elif kind == "checklist_md":
                    atomic_write_text(path, self._checklist_md(ws, texts))
                files.append({"kind": kind, "name": path.name, "path": str(path),
                              "sha256": sha256_file(path), "bytes": str(path.stat().st_size)})
        if not files:
            raise Unprocessable("没有可导出的单元", code="NO_UNITS")
        self.repo.append_audit(action="export.l0", actor="local-reviewer", wid=wid,
                               detail={"kinds": kinds, "files": len(files)})
        return ExportResult(export_dir=str(target), files=files, warnings=warnings,
                            created_at=now_iso())

    # ---------------- 各格式 ----------------
    def _final_md(self, ws: UnitWorkspace, texts: dict[str, str]) -> str:
        lines = [f"<!-- {WATERMARK}｜{ws.book_name}·{ws.label} -->", ""]
        for block in ws.blocks:
            if block.kind == "title":
                lines.append("# " + (texts[block.id] or block.en).strip())
            else:
                lines.append((texts[block.id] or block.en).strip())
                lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def _revision_md(self, ws: UnitWorkspace, texts: dict[str, str]) -> str:
        lines = [f"<!-- {WATERMARK}（带修订：~~删~~ / ++增++）｜{ws.label} -->", ""]
        for block in ws.blocks:
            new = (texts[block.id] or block.en).strip()
            if block.kind == "title":
                lines.append("# " + new)
                continue
            lines.append(_inline_diff(block.en_step3, new))
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def _comment_md(self, ws: UnitWorkspace, texts: dict[str, str], comments: list[dict]) -> str:
        by_block: dict[str, list[dict]] = {}
        for comment in comments:
            by_block.setdefault(comment["block_id"], []).append(comment)
        lines = [f"<!-- {WATERMARK}｜批注稿 -->", ""]
        for block in ws.blocks:
            text = (texts[block.id] or block.en).strip()
            lines.append(("# " + text) if block.kind == "title" else text)
            for comment in by_block.get(block.id, []):
                lines.append(f"> [批注｜{comment['kind']}｜{comment['status']}] {comment['body']}")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def _paragraph_json(self, ws: UnitWorkspace, texts: dict[str, str]) -> str:
        payload = {
            "watermark": WATERMARK,
            "workspace_id": ws.workspace_id,
            "unit": ws.label,
            "book": ws.book_name,
            "generated_at": now_iso(),
            "title": (texts.get(ws.blocks[0].id) if ws.blocks else "") or "",
            "paragraphs": [
                {"id": b.id, "source_id": b.source_id, "cn": b.cn,
                 "step3": b.en_step3, "en": texts.get(b.id, b.en),
                 "fingerprint": b.fingerprint, "confirmed": b.confirmed}
                for b in ws.blocks if b.kind != "title"
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    def _bilingual_docx(self, ws: UnitWorkspace, texts: dict[str, str], path: Path) -> None:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Pt

        doc = Document()
        style = doc.styles["Normal"]
        style.font.name = "Times New Roman"
        style.font.size = Pt(12)
        header = doc.sections[0].header.paragraphs[0]
        header.text = WATERMARK
        header.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in header.runs:
            run.font.size = Pt(9)
            run.font.color.rgb = None
        title = doc.add_heading(f"{ws.book_name} · {ws.label}", level=0)
        title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        table = doc.add_table(rows=1, cols=2)
        table.style = "Table Grid"
        table.rows[0].cells[0].text = "中文（只读基准）"
        table.rows[0].cells[1].text = "英文（当前稿）"
        for block in ws.blocks:
            if block.kind == "title":
                continue
            row = table.add_row().cells
            row[0].text = block.cn
            row[1].text = texts.get(block.id, block.en)
            for cell in row:
                for p in cell.paragraphs:
                    for run in p.runs:
                        run.font.name = "Times New Roman"
                        run.font.size = Pt(12)
        doc.save(path)

    def _checklist_xlsx(self, ws: UnitWorkspace, texts: dict[str, str], path: Path) -> None:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill

        wb = Workbook()
        sheet = wb.active
        sheet.title = "复核清单"
        headers = ["块ID", "序号", "类型", "状态", "中文（首句）", "英文（当前稿）",
                   "意见数", "红线未决", "已确认", "备注"]
        sheet.append([WATERMARK] + [""] * (len(headers) - 1))
        sheet.append(headers)
        for cell in sheet[2]:
            cell.font = Font(bold=True)
            cell.fill = PatternFill("solid", fgColor="FFF2CC")
        for block in ws.blocks:
            sheet.append([
                block.id, block.seq, block.kind, block.state,
                (block.cn or "")[:80], texts.get(block.id, block.en),
                len(block.opinions),
                sum(1 for op in block.opinions if op.severity == "redline" and not op.decision),
                "是" if block.confirmed else "否",
                "；".join(block.stale_reasons),
            ])
        widths = [16, 6, 8, 10, 50, 80, 8, 10, 8, 30]
        for idx, width in enumerate(widths, start=1):
            sheet.column_dimensions[chr(64 + idx)].width = width
        for row in sheet.iter_rows(min_row=3):
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        sheet.freeze_panes = "A3"
        wb.save(path)

    def _checklist_md(self, ws: UnitWorkspace, texts: dict[str, str]) -> str:
        lines = [f"<!-- {WATERMARK}｜复核清单 -->", "",
                 f"# {ws.book_name} · {ws.label}", "",
                 "| 块ID | 状态 | 已确认 | 意见数 | 中文首句 | 英文当前稿 |",
                 "| --- | --- | --- | --- | --- | --- |"]
        for block in ws.blocks:
            cn = (block.cn or "").replace("|", "\\|")[:40]
            en = (texts.get(block.id, block.en) or "").replace("|", "\\|")[:60]
            lines.append(f"| {block.id} | {block.state} | {'是' if block.confirmed else '否'} "
                         f"| {len(block.opinions)} | {cn} | {en} |")
        return "\n".join(lines) + "\n"


_service: ExportService | None = None


def get_export_service() -> ExportService:
    global _service
    if _service is None:
        _service = ExportService()
    return _service
