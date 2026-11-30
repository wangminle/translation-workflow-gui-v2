"""生产写入闸门（WBS 3.8）。

两道锁，缺一不可：
  1. 管理员开关 ``allow_production_write``（默认 false，写在配置里）；
  2. 操作人在界面手输确认短语、填写理由，领取有时限的解锁（进程内状态，重启即锁）。

闸门只拦「改动 7-成果输出/ 下批次文件」的动作：落稿、回滚、重试刷新、发布批准与
正式交付；浏览、草稿、确认、AI 提案等不碰生产批次的动作不受影响。
"""
from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from ..config import PRODUCTION_CONTAINER, Settings, get_settings
from ..db import Repository, get_database
from ..domain.errors import Forbidden, Unprocessable
from ..domain.models import ProductionUnlockRequest, ProductionWriteStatus
from ..util import TZ

CONFIRM_PHRASE = "解锁生产写入"
MAX_UNLOCK_MINUTES = 240


class ProductionGate:
    def __init__(self, repo: Repository | None = None, settings: Settings | None = None):
        self.repo = repo or Repository(get_database())
        self.settings = settings or get_settings()
        self._unlock: dict | None = None

    # ---- 状态 ----
    @property
    def admin_enabled(self) -> bool:
        return bool(self.settings.allow_production_write)

    @property
    def production_roots(self) -> list[str]:
        return [str(root) for root in self.settings.output_roots
                if root.name == PRODUCTION_CONTAINER]

    def is_production_path(self, path: str | Path | None) -> bool:
        if not path:
            return False
        resolved = Path(path).resolve()
        # 以路径组件判断，防止把 output_roots 配成 7-成果输出/ 下的子目录后绕过闸门。
        if PRODUCTION_CONTAINER in resolved.parts:
            return True
        return self.settings.container_for(resolved) == PRODUCTION_CONTAINER

    def _active(self) -> dict | None:
        unlock = self._unlock
        if unlock and float(unlock["until"]) > time.time():
            return unlock
        return None

    def status(self) -> ProductionWriteStatus:
        unlock = self._active()
        if not self.admin_enabled:
            reason = "管理员未开启生产写入开关（allow_production_write=false）"
        elif unlock is None:
            reason = "生产写入默认锁定：请手输确认短语、填写理由后解锁"
        else:
            reason = ""
        return ProductionWriteStatus(
            admin_enabled=self.admin_enabled,
            unlocked=unlock is not None,
            unlocked_by=str(unlock["by"]) if unlock else "",
            unlocked_reason=str(unlock["reason"]) if unlock else "",
            unlocked_until=(datetime.fromtimestamp(unlock["until"], TZ).isoformat()
                            if unlock else ""),
            confirm_phrase=CONFIRM_PHRASE,
            production_roots=self.production_roots,
            locked_reason=reason,
        )

    # ---- 解锁 / 重新锁定 ----
    def unlock(self, req: ProductionUnlockRequest, actor: str) -> ProductionWriteStatus:
        if not self.admin_enabled:
            raise Forbidden(
                "管理员未开启生产写入开关（allow_production_write=false），不能解锁",
                code="PRODUCTION_WRITE_DISABLED",
            )
        if (req.confirm_phrase or "").strip() != CONFIRM_PHRASE:
            raise Unprocessable("确认短语不正确，生产写入保持锁定", code="PHRASE_MISMATCH")
        reason = (req.reason or "").strip()
        if not reason:
            raise Unprocessable("解锁生产写入必须填写理由", code="REASON_REQUIRED")
        minutes = max(1, min(int(req.unlock_minutes or 30), MAX_UNLOCK_MINUTES))
        self._unlock = {"by": actor, "reason": reason,
                        "until": time.time() + minutes * 60}
        status = self.status()
        self.repo.append_audit(
            action="production.unlock", actor=actor,
            detail={"until": status.unlocked_until, "minutes": minutes, "reason": reason},
        )
        return status

    def lock(self, actor: str) -> ProductionWriteStatus:
        was_unlocked = self._active() is not None
        self._unlock = None
        if was_unlocked:
            self.repo.append_audit(action="production.lock", actor=actor)
        return self.status()

    # ---- 闸门 ----
    def ensure_allowed(self, path: str | Path | None, actor: str = "") -> None:
        """生产路径必须同时满足管理员开关与有效解锁；非生产路径直接放行。"""
        if not self.is_production_path(path):
            return
        if not self.admin_enabled:
            raise Forbidden(
                "生产写入被管理员开关关闭（allow_production_write=false）；"
                "正式改动 7-成果输出/ 前必须先完成 3.8 闸门配置",
                code="PRODUCTION_WRITE_LOCKED",
                details={"reason": "ADMIN_DISABLED", "actor": actor,
                         "path": str(path), "production_roots": self.production_roots},
            )
        unlock = self._active()
        if unlock is None:
            raise Forbidden(
                "生产写入已锁定：请在界面解锁（确认短语 + 理由 + 时限）后重试",
                code="PRODUCTION_WRITE_LOCKED",
                details={"reason": "NOT_UNLOCKED", "actor": actor,
                         "path": str(path), "production_roots": self.production_roots},
            )


_gate: ProductionGate | None = None


def get_production_gate() -> ProductionGate:
    global _gate
    if _gate is None:
        _gate = ProductionGate()
    return _gate