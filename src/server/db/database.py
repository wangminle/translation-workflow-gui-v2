"""SQLite WAL 连接管理：每次操作一条短连接，写事务串行化。"""
from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from ..config import get_settings
from ..util import now
from .migrations import migrate


class Database:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    @contextmanager
    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=8000")
            yield conn
        finally:
            conn.close()

    def initialize(self) -> int:
        with self.connect() as conn:
            return migrate(conn)

    def backup(self, backup_dir: str | Path, keep: int = 30) -> Path | None:
        """在线备份（sqlite backup API），并滚动清理旧备份。"""
        if not self.path.exists():
            return None
        target_dir = Path(backup_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        stamp = now().strftime("%Y%m%d-%H%M%S-%f")
        target = target_dir / f"workbench-{stamp}.db"
        with self.connect() as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
        backups = sorted(target_dir.glob("workbench-*.db"))
        for old in backups[:-keep]:
            old.unlink(missing_ok=True)
        return target

    def restore_from(self, backup: str | Path) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".workbench-restore-", dir=self.path.parent)
        os.close(fd)
        try:
            shutil.copy2(backup, temporary)
            for suffix in ("-wal", "-shm"):
                Path(str(self.path) + suffix).unlink(missing_ok=True)
            os.replace(temporary, self.path)
        finally:
            Path(temporary).unlink(missing_ok=True)


_db: Database | None = None


def get_database() -> Database:
    global _db
    if _db is None:
        settings = get_settings()
        settings.ensure_runtime_dirs()
        _db = Database(settings.db_path)
        _db.initialize()
    return _db


def reset_database() -> None:
    global _db
    _db = None


def parse_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None
