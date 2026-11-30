r"""Step4 最小改动写入器：未改段逐字节保留，改段重算 <u> 并原子替换。

约束（WBS 3.3）：
  * 备份不得放原章目录，不得以 .md 结尾（防 find_step4_md 通配误扫）；
  * 三段式：标题行 / 空行分隔正文 / 分隔线之后的 AI 初审意见原样保留；
  * 未改段沿用原始片段（含原始分隔符），保证逐字节不变；
  * <u> 区间一律由流水线 diff_underline_spans 计算，不另写差异算法。
"""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from ..domain.errors import Unprocessable
from ..domain.models import UnitWorkspace
from ..gateway.runner import EngineGateway
from ..util import now, sha256_text

U_TOKEN = re.compile(r"(</?u>)")


def strip_u(text: str) -> tuple[str, list[tuple[int, int]]]:
    out: list[str] = []
    spans: list[list[int]] = []
    stack: list[int] = []
    length = 0
    for token in U_TOKEN.split(text or ""):
        if token == "<u>":
            stack.append(length)
        elif token == "</u>":
            if stack:
                start = stack.pop()
                spans.append([start, length])
        else:
            out.append(token)
            length += len(token)
    while stack:
        start = stack.pop()
        spans.append([start, length])
    merged: list[list[int]] = []
    for start, end in sorted(spans):
        if end <= start:
            continue
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return "".join(out), [(a, b) for a, b in merged]


def apply_underline(text: str, spans: list[list[int]]) -> str:
    if not spans:
        return text
    out, cursor = [], 0
    for start, end in sorted(spans):
        start, end = max(cursor, int(start)), min(len(text), int(end))
        if end <= start:
            continue
        out.append(text[cursor:start])
        out.append("<u>")
        out.append(text[start:end])
        out.append("</u>")
        cursor = end
    out.append(text[cursor:])
    return "".join(out)


def _split_segments(body: str) -> list[str]:
    return re.split(r"((?:\r?\n)[ \t]*(?:\r?\n)+)", body)


def _balanced_u(text: str) -> bool:
    depth = 0
    for token in U_TOKEN.findall(text or ""):
        depth += 1 if token == "<u>" else -1
        if depth < 0:
            return False
    return depth == 0


FOOTER_RE = re.compile(r"\r?\n[ \t]*---[ \t]*\r?\n(?=(?:\r?\n|[ \t])*##\s*AI\s*初审意见)")
HORIZONTAL_RULE_RE = re.compile(r"(?:^|\r?\n)[ \t]*---[ \t]*(?:\r?\n|$)")


@dataclass
class Step4Plan:
    step4_path: Path
    new_text: str
    changed: list[str] = field(default_factory=list)
    unchanged: int = 0
    backup_file: Path | None = None
    backup_cert: Path | None = None
    old_text: str = ""
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "step4_path": str(self.step4_path),
            "changed_blocks": self.changed,
            "unchanged": self.unchanged,
            "backup": str(self.backup_file) if self.backup_file else "",
        }


class Step4Writer:
    def __init__(self, gateway: EngineGateway):
        self.gateway = gateway

    def plan(self, workspace: UnitWorkspace, texts: dict[str, str]) -> Step4Plan:
        path = Path(workspace.step4_path)
        if not path.exists():
            raise Unprocessable(f"Step4 文件不存在：{path}", code="STEP4_MISSING")
        raw = path.read_bytes().decode("utf-8")
        footer = FOOTER_RE.search(raw)
        if footer:
            body, tail = raw[:footer.start()], raw[footer.start():]
        else:
            body, tail = raw, ""

        segments = _split_segments(body)
        para_positions = [i for i, seg in enumerate(segments)
                          if seg and not re.fullmatch(r"(?:\r?\n)[ \t]*(?:\r?\n)+", seg)]
        paragraphs = [segments[i] for i in para_positions]
        if len(paragraphs) != len(workspace.blocks):
            raise Unprocessable(
                f"段数不守恒：Step4 正文 {len(paragraphs)} 段 / 工作区 {len(workspace.blocks)} 块",
                code="PARAGRAPH_COUNT_MISMATCH",
            )

        plan = Step4Plan(step4_path=path, new_text="", old_text=raw)
        for seg_index, block in zip(para_positions, workspace.blocks):
            original = segments[seg_index]
            clean, _ = strip_u(original.strip())
            incoming = texts.get(block.id)
            if incoming is None:
                plan.unchanged += 1
                continue
            if not _balanced_u(incoming):
                raise Unprocessable(f"块 {block.id} 的 <u> 标记顺序或配对无效",
                                    code="U_TAGS_UNBALANCED")
            if HORIZONTAL_RULE_RE.search(incoming) or re.search(r"(?:\r?\n)[ \t]*(?:\r?\n)", incoming):
                raise Unprocessable(f"块 {block.id} 含空行或尾部标记，可能破坏段界",
                                    code="BLOCK_BOUNDARY_VIOLATION")
            new_clean = strip_u(incoming)[0].strip()
            if block.kind == "title":
                if "\n" in new_clean or "\r" in new_clean:
                    raise Unprocessable("标题必须保持单行", code="TITLE_MULTILINE")
                if new_clean.lstrip("#").strip() == clean.lstrip("#").strip():
                    plan.unchanged += 1
                    continue
                new_clean = new_clean.lstrip("#").strip()
                if not new_clean:
                    raise Unprocessable("标题不能为空", code="TITLE_EMPTY")
                replacement = "# " + new_clean
            else:
                if new_clean == clean:
                    plan.unchanged += 1
                    continue
                if not new_clean:
                    raise Unprocessable(f"块 {block.id} 为空白，拒绝写盘", code="EMPTY_BLOCK")
                replacement = self._underline(block.en_step3, new_clean)
            leading = original[:len(original) - len(original.lstrip())]
            trailing = original[len(original.rstrip()):]
            segments[seg_index] = leading + replacement + trailing
            plan.changed.append(block.id)

        plan.new_text = "".join(segments) + tail
        if not _balanced_u(plan.new_text):
            raise Unprocessable("<u> 标记配平失败", code="U_TAGS_UNBALANCED")
        new_body = plan.new_text[:len(plan.new_text) - len(tail)] if tail else plan.new_text
        new_segments = _split_segments(new_body)
        if len([seg for seg in new_segments if seg
                and not re.fullmatch(r"(?:\r?\n)[ \t]*(?:\r?\n)+", seg)]) != len(workspace.blocks):
            raise Unprocessable("写后段数不守恒", code="PARAGRAPH_COUNT_MISMATCH")
        return plan

    def _underline(self, old_clean: str, new_clean: str) -> str:
        """调用流水线 diff 规则；失败时退化为无下划线纯净文本（不臆造差异）。"""
        try:
            data = self.gateway.bridge("text", {
                "action": "diff_underline", "old": old_clean or "", "new": new_clean,
            }, timeout=60)
            text = str(data.get("text") or new_clean)
            if not _balanced_u(text):
                raise ValueError("unbalanced")
            return text
        except Exception:  # noqa: BLE001
            return new_clean

    def backup(self, plan: Step4Plan, batch_root: Path) -> Step4Plan:
        stamp = now().strftime("%Y%m%d-%H%M%S-%f")
        backup_dir = Path(batch_root) / "_work" / "workbench" / "backup"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_file = backup_dir / f"{plan.step4_path.stem}-{stamp}.bak"
        shutil.copy2(plan.step4_path, backup_file)
        cert = Path(str(plan.step4_path) + ".alignment.json")
        backup_cert = None
        if cert.exists():
            backup_cert = backup_dir / f"{plan.step4_path.stem}-{stamp}.bak.cert.json"
            shutil.copy2(cert, backup_cert)
        plan.backup_file = backup_file
        plan.backup_cert = backup_cert
        return plan

    def write(self, plan: Step4Plan) -> Step4Plan:
        from ..util import atomic_write_text

        atomic_write_text(plan.step4_path, plan.new_text)
        return plan

    def restore(self, plan: Step4Plan) -> None:
        if plan.backup_file and plan.backup_file.exists():
            shutil.copy2(plan.backup_file, plan.step4_path)
        if plan.backup_cert and plan.backup_cert.exists():
            cert = Path(str(plan.step4_path) + ".alignment.json")
            shutil.copy2(plan.backup_cert, cert)
