"""服务端本地质检 Q001–Q016（单一真源，前端只渲染字符区间）。"""
from __future__ import annotations

import re
import time

from ..domain.models import QCFinding, QCResponse
from ..gateway.runner import EngineGateway, get_gateway

CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
CHINESE_PUNCT_RE = re.compile(r"[，。；：！？、（）【】《》]")
FLAT_WORDS = ("very", "really", "quite", "just", "actually", "basically", "totally")
ENTITY_RE = re.compile(r"&(?:nbsp|amp|lt|gt|quot|#\d+);")


def _span(text: str, start: int, end: int) -> list[int]:
    return [max(0, start), min(len(text), end)]


def _balanced_u(text: str) -> bool:
    depth = 0
    for token in re.findall(r"</?u>", text or ""):
        depth += 1 if token == "<u>" else -1
        if depth < 0:
            return False
    return depth == 0


class QCService:
    def __init__(self, gateway: EngineGateway | None = None):
        self.gateway = gateway or get_gateway()
        self._glossary: list[dict] | None = None

    def glossary_pairs(self) -> list[dict]:
        if self._glossary is not None:
            return self._glossary
        try:
            data = self.gateway.bridge("glossary", {}, timeout=120)
            self._glossary = list(data.get("pairs") or [])
        except Exception:  # noqa: BLE001
            return []
        return self._glossary

    def check(self, text: str, *, cn: str = "", block_id: str | None = None,
              glossaries: list[dict] | None = None) -> QCResponse:
        started = time.perf_counter()
        findings: list[QCFinding] = []

        def add(code, level, message, start=0, end=0, suggestion="", rule=""):
            findings.append(QCFinding(
                code=code, level=level, message=message,
                span=_span(text, start, end) if text else [0, 0],
                before=text[start:end] if text else "",
                suggestion=suggestion, rule=rule or message,
            ))

        stripped = (text or "").strip()
        if not stripped:
            add("Q001", "error", "空译：段落没有任何英文内容", 0, 0,
                "请补译或标记为待补")
        if CJK_RE.search(text or ""):
            match = CJK_RE.search(text or "")
            add("Q002", "error", "残留汉字：英文段落中出现中文字符",
                match.start() if match else 0, (match.end() if match else 0),
                "删除或改写为英文")
        if not _balanced_u(text or ""):
            add("Q003", "error", "<u> 标记未配平或顺序无效", 0, len(text or ""),
                "保存时自动配平，或手动检查下划线范围")
        if (text or "").count("“") != (text or "").count("”"):
            add("Q004", "warn", "中文弯引号未成对", 0, 0, "改用英文引号或补齐引号")
        if (text or "").count('"') % 2 == 1:
            add("Q004", "warn", "英文双引号数量为奇数", 0, 0, "检查引文闭合")
        for opener, closer, label in (("(", ")", "圆括号"), ("[", "]", "方括号"), ("{", "}", "花括号")):
            if (text or "").count(opener) != (text or "").count(closer):
                add("Q005", "warn", f"{label}未配平", 0, 0, f"补齐 {label}")
        match = re.match(r"^\s*(\d+)[.)]\s+", text or "")
        if match:
            add("Q006", "hint", "段首孤立编号", match.start(), match.end(),
                "正文不保留列表编号")
        match = re.search(r"(?<![\d.,])\d{1,3}\s*$", text or "")
        if match and len(text or "") > 40:
            add("Q006", "hint", "段尾孤立数字", match.start(), match.end(), "核对是否误留序号")
        residual_bold = re.sub(r"\*\*[^*\n]+\*\*", "", text or "")
        if "**" in residual_bold:
            add("Q008", "error", "孤立 ** 标记：Markdown 粗体未成对", 0, 0, "移除或成对使用")
        if re.search(r"\byou\b", text or "", re.I) and re.search(r"\bone\b", text or "", re.I):
            add("Q009", "warn", "you / one 视角混用", 0, 0, "统一第二人称或无人称")
        pairs = glossaries if glossaries is not None else self.glossary_pairs()
        lowered = (text or "").lower()
        for pair in pairs or []:
            term = str(pair.get("cn") or "")
            options = pair.get("options") or [str(pair.get("en") or "")]
            if not term or term not in (cn or ""):
                continue
            if not any(re.search(rf"(?<![A-Za-z]){re.escape(str(opt))}(?![A-Za-z])",
                                 text or "", re.I) for opt in options if opt):
                add("Q010", "warn", f"术语未落实：{term} → {pair.get('en')}", 0, 0,
                    f"改用术语表定译 {pair.get('en')}")
            if pair.get("suspect_spelling"):
                add("Q011", "hint", f"术语表自身疑似拼写异常：{pair.get('en')}", 0, 0,
                    "知悉即可，非本段错误")
        for word in FLAT_WORDS:
            match = re.search(rf"\b{word}\b", text or "", re.I)
            if match:
                add("Q012", "hint", f"平庸词：{word}", match.start(), match.end(),
                    "考虑更精确的动词或名词")
        match = re.search(r"[ \t]{2,}", text or "")
        if match:
            add("Q013", "hint", "连续空格", match.start(), match.end(), "保留单空格")
        plain_end = re.sub(r"</?u>|\*\*", "", stripped).rstrip()
        if (plain_end and not re.search(r"[.!?…”\"')\]]$", plain_end)
                and (len(plain_end.split()) > 8 or "\n" in plain_end)):
            add("Q014", "warn", "段末缺少句末标点", len(stripped) - 1, len(stripped),
                "补齐句末标点")
        match = CHINESE_PUNCT_RE.search(text or "")
        if match:
            add("Q015", "warn", f"中文标点残留：{match.group(0)}",
                match.start(), match.end(), "改用英文标点")
        match = ENTITY_RE.search(text or "")
        if match:
            add("Q016", "warn", f"HTML 实体残留：{match.group(0)}",
                match.start(), match.end(), "还原为普通字符")
        if re.search(r"</?(?!u>)[a-zA-Z][^>]*>", text or ""):
            add("Q016", "warn", "残留 HTML 标签", 0, 0, "粘贴时只保留纯文本与 <u>")

        error_count = sum(1 for f in findings if f.level == "error")
        warn_count = sum(1 for f in findings if f.level == "warn")
        return QCResponse(
            block_id=block_id, findings=findings, error_count=error_count,
            warn_count=warn_count, blocked=error_count > 0,
            elapsed_ms=round((time.perf_counter() - started) * 1000, 2),
        )


_qc: QCService | None = None


def get_qc_service() -> QCService:
    global _qc
    if _qc is None:
        _qc = QCService()
    return _qc
