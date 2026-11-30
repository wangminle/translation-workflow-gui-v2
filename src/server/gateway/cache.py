"""按全输入指纹的组装缓存，可随时全量重建（不造第二套真相）。"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from ..util import atomic_write_text


class AssemblyCache:
    def __init__(self, directory: Path, ttl: float = 300.0):
        self.directory = directory
        self.ttl = ttl

    def key(self, *, book: str, output_root: str, volume: str, unit: str,
            candidate: str, inputs: list[Path]) -> str:
        h = hashlib.sha256()
        h.update("|".join([book, str(Path(output_root).resolve()), volume, unit, candidate]).encode())
        for path in sorted(inputs, key=lambda p: str(p)):
            stat = path.stat() if path.exists() else None
            fingerprint = f"{path}|{stat.st_mtime_ns}|{stat.st_size}" if stat else f"{path}|missing"
            h.update(fingerprint.encode())
        return h.hexdigest()

    def get(self, key: str) -> dict | None:
        path = self.directory / f"{key}.json"
        if not path.exists():
            return None
        if (time.time() - path.stat().st_mtime) > self.ttl:
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8")).get("data")
        except (OSError, ValueError):
            return None

    def put(self, key: str, data: dict) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        payload = {"at": time.time(), "data": data}
        atomic_write_text(self.directory / f"{key}.json", json.dumps(payload, ensure_ascii=False))

    def clear(self) -> int:
        count = 0
        if not self.directory.exists():
            return 0
        for path in self.directory.glob("*.json"):
            path.unlink(missing_ok=True)
            count += 1
        return count
