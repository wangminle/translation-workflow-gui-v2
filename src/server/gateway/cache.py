"""按全输入指纹的组装缓存，可随时全量重建（不造第二套真相）。"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

from .. import __version__
from ..util import atomic_write_text

# 缓存载荷结构一旦变化就要递增：旧版本写出的 JSON 不会以新结构被重新解读。
# 2：块内新增 steps（Step 1～4 快照）与单元级 available_steps / step_notes / step_sources。
CACHE_FORMAT = 2
# 进程运行期间顺带清理过期文件的节流间隔（秒）。
PURGE_INTERVAL = 3600.0


class AssemblyCache:
    # 缓存键覆盖全部输入文件的 (mtime_ns, size) 指纹，输入一变即自然失效；
    # 另外绑定代码版本（工作台版本 + 绑定的流水线版本），升级后不会命中旧结构。
    # 默认保留 7 天只限制磁盘占用，避免审稿 5 分钟后整批变冷重跑。
    def __init__(self, directory: Path, ttl: float = 7 * 86400.0,
                 version: str = __version__):
        self.directory = directory
        self.ttl = ttl
        self.version = version
        self._purge_guard = threading.Lock()
        self._last_purge = 0.0

    def key(self, *, book: str, output_root: str, volume: str, unit: str,
            candidate: str, inputs: list[Path]) -> str:
        h = hashlib.sha256()
        h.update(f"format={CACHE_FORMAT}|version={self.version}".encode())
        h.update("|".join([book, str(Path(output_root).resolve()), volume, unit, candidate]).encode())
        for path in sorted(inputs, key=lambda p: str(p)):
            stat = path.stat() if path.exists() else None
            fingerprint = f"{path}|{stat.st_mtime_ns}|{stat.st_size}" if stat else f"{path}|missing"
            h.update(fingerprint.encode())
        return h.hexdigest()

    def get(self, key: str) -> dict | None:
        path = self.directory / f"{key}.json"
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
        if (time.time() - mtime) > self.ttl:
            # 过期条目立即删除，避免长 TTL 让无人访问的旧文件永久堆积。
            path.unlink(missing_ok=True)
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("data")
        except (OSError, ValueError):
            path.unlink(missing_ok=True)
            return None

    def put(self, key: str, data: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {"at": time.time(), "data": data}
        atomic_write_text(self.directory / f"{key}.json", json.dumps(payload, ensure_ascii=False))
        now = time.time()
        if now - self._last_purge > PURGE_INTERVAL:
            self.purge()

    def purge(self) -> int:
        """删除全部过期缓存文件；返回删除数量。启动时调用一次，运行中按小时节流。"""
        if not self._purge_guard.acquire(blocking=False):
            return 0
        try:
            self._last_purge = time.time()
            if not self.directory.exists():
                return 0
            cutoff = self._last_purge - self.ttl
            removed = 0
            for path in self.directory.glob("*.json"):
                try:
                    if path.stat().st_mtime < cutoff:
                        path.unlink(missing_ok=True)
                        removed += 1
                except OSError:
                    continue
            return removed
        finally:
            self._purge_guard.release()

    def clear(self) -> int:
        count = 0
        if not self.directory.exists():
            return 0
        for path in self.directory.glob("*.json"):
            path.unlink(missing_ok=True)
            count += 1
        return count
