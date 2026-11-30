"""审计动作分类、脱敏与摘要：写入口、审计面板与完整性校验共用这一张清单。

分类对应 WBS 4.6 列出的检索维度（草稿提交、核定落稿、正式端点解锁、冲突覆盖、
发布批准、正式导出 等）。新增高敏写操作时必须在这里登记，否则面板上无法按类别筛出。
"""
from __future__ import annotations

import re
from typing import Any

# 类别键 -> (中文名, 动作前缀或精确动作名)。前缀以 "." 结尾时按前缀匹配。
AUDIT_CATEGORIES: dict[str, dict[str, Any]] = {
    "draft": {"label": "草稿提交", "prefixes": ["draft."],
              "actions": ["guard.apply_to_draft", "candidate.borrow", "drafts.export"]},
    "decision": {"label": "裁决与确认", "prefixes": ["opinion.", "block."],
                 "actions": ["guard.decline", "comment.create", "comment.patch"]},
    "commit": {"label": "核定落稿", "prefixes": ["commit."],
               "actions": ["job.command"]},
    "conflict": {"label": "冲突覆盖", "prefixes": ["conflict."], "actions": []},
    "endpoint": {"label": "正式端点解锁", "prefixes": ["endpoint."], "actions": []},
    "production": {"label": "生产写入解锁", "prefixes": ["production."], "actions": []},
    "proposal": {"label": "AI 提案", "prefixes": ["ai.", "mark."], "actions": []},
    # 正式导出排在批准之前：release.export 精确命中本类，其余 release.* 归「发布批准」。
    "export": {"label": "正式导出", "prefixes": [], "actions": ["export.create", "export.l0", "release.export"]},
    "approve": {"label": "发布批准", "prefixes": ["release."], "actions": []},
    "admin": {"label": "系统与登记", "prefixes": [], "actions": ["cache.clear", "workspace.register"]},
    "exchange": {"label": "Word/Excel 往返", "prefixes": ["word.", "sheet."], "actions": []},
}

# 高敏写操作：必须 100% 留痕，面板默认优先展示。
HIGH_SENSITIVITY = ("commit", "conflict", "endpoint", "production", "approve", "export")

_SECRET_KEY_RE = re.compile(r"(api[_-]?key|token|secret|password|passwd|authorization|credential)", re.I)
_SECRET_ENV_RE = re.compile(
    r"\b([A-Z][A-Z0-9_]*(?:_API_KEY|_TOKEN|_SECRET|_SECRET_KEY|_PASSWORD|_AUTHORIZATION))=(\S+)"
)
_BEARER_RE = re.compile(r"\b(Bearer|sk-ant-|sk-)[A-Za-z0-9._\-]{8,}", re.I)


def redact(value: Any) -> Any:
    """递归脱敏：命中密钥样式键名的值一律替换；字符串里的密钥赋值与令牌片段打码。"""
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(key, str) and _SECRET_KEY_RE.search(key) and not str(key).endswith("_sha256"):
                out[key] = "[已脱敏]"
            else:
                out[key] = redact(item)
        return out
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    if isinstance(value, str):
        text = _SECRET_ENV_RE.sub(lambda m: f"{m.group(1)}=[已脱敏]", value)
        return _BEARER_RE.sub("[已脱敏]", text)
    return value


def category_of(action: str) -> str | None:
    # 先看精确动作名（排在前的类别优先），再看前缀，保证一个动作只归一类。
    for key, spec in AUDIT_CATEGORIES.items():
        if action in spec["actions"]:
            return key
    for key, spec in AUDIT_CATEGORIES.items():
        if any(action.startswith(prefix) for prefix in spec["prefixes"]):
            return key
    return None


def category_exclusions(category: str) -> list[str]:
    """被本类前缀命中、但已精确归入其它类别的动作，SQL 筛选时要排除。"""
    prefixes = [p.rstrip(".") + "." for p in (AUDIT_CATEGORIES.get(category) or {}).get("prefixes", [])]
    return [action for key, spec in AUDIT_CATEGORIES.items() if key != category
            for action in spec["actions"] if any(action.startswith(p) for p in prefixes)]


def actions_for_category(category: str) -> list[str]:
    """类别的匹配规则：返回精确动作名与前缀，供仓储层构造筛选条件。"""
    spec = AUDIT_CATEGORIES.get(category)
    if not spec:
        return []
    return list(spec["actions"])


def category_prefixes(category: str) -> list[str]:
    spec = AUDIT_CATEGORIES.get(category) or {}
    return [p.rstrip(".") for p in spec.get("prefixes", [])]


def matches_category(action: str, category: str) -> bool:
    return category_of(action) == category


def audit_summary(action: str, detail: dict[str, Any] | None) -> str:
    """审计面板用的一句话摘要；未识别的动作退回键值对。"""
    detail = detail or {}
    if action == "job.command":
        script = str(detail.get("script") or "")
        args = detail.get("args") or []
        exit_code = detail.get("returncode")
        changed = detail.get("changed") or []
        if isinstance(changed, (list, tuple)):
            changed = ", ".join(str(item) for item in changed)
        tail = f" → 改动 {changed}" if changed else ""
        return f"{script} {' '.join(str(a) for a in args)}；退出码 {exit_code}{tail}"
    if action == "conflict.rejected":
        return f"{detail.get('code', '')}：{detail.get('message', '')}".strip("：")
    if action.startswith("commit."):
        return "；".join(
            f"{key}={value}" for key, value in detail.items()
            if key not in {"preflight"} and not isinstance(value, (dict, list))
        )
    if action == "release.approve":
        return f"批准人 {detail.get('approver', '')}；绑定 {len(detail.get('files') or [])} 个文件"
    if action == "release.export":
        return f"导出 {detail.get('file', '')}；批准指纹 {str(detail.get('approval_sha256', ''))[:12]}"
    if action == "endpoint.unlock":
        return f"正式端点解锁至 {detail.get('until', '')}；理由：{detail.get('reason', '')}"
    if action == "production.unlock":
        return f"生产写入解锁至 {detail.get('until', '')}；理由：{detail.get('reason', '')}"
    if action == "production.lock":
        return "生产写入已重新锁定"
    parts = []
    for key, value in detail.items():
        if isinstance(value, (dict, list)):
            continue
        parts.append(f"{key}={value}")
    return "；".join(parts)


__all__ = [
    "AUDIT_CATEGORIES", "HIGH_SENSITIVITY", "redact", "category_of",
    "actions_for_category", "category_prefixes", "matches_category", "audit_summary",
]
