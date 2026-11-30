"""双轨批次扫描器：不 import 流水线，只按文件名与书目目录判定。

输出 UnitRef 供服务层装配；台账轨与旧批次轨共用同一 CanonicalUnitWorkspace。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..config import PRODUCTION_CONTAINER, TEST_CONTAINER, Settings
from ..util import sha256_text

STEP4_RE = re.compile(r"^(?P<unit>.+)-第4步-AI初审-(?:(?P<cand>[A-Z])-)?(?P<date>\d{8})\.md$")
SKIP_DIRS = {"json", ".ledger", "_archive", "_work", "workbench", "backup", "__pycache__",
             "sentence-alignment", "node_modules", ".git", ".pytest_cache", "exports", "runtime"}
BACKUP_MARKS = (".old-", ".bak", "-旧稿", "-备份", "备份-", ".backup")


def _looks_like_backup(name: str) -> bool:
    lowered = name.lower()
    return any(mark in lowered for mark in BACKUP_MARKS)
MAX_DEPTH = 6


@dataclass
class UnitRef:
    batch_id: str
    batch_path: Path
    book_slug: str
    book_name: str
    volume: str
    unit: str
    candidate: str
    step4_path: Path
    batch_kind: str = "production"
    readonly: bool = True
    unit_id: str = ""
    date: str = ""
    review_json: Path | None = None
    blocks: int = 0
    opinions: int = 0

    def __post_init__(self):
        if not self.unit_id:
            self.unit_id = f"{self.volume}/{self.unit}" if self.volume else self.unit


@dataclass
class BatchRef:
    id: str
    path: Path
    book_slug: str
    book_name: str
    batch_kind: str
    readonly: bool
    units: list[UnitRef] = field(default_factory=list)
    date: str = ""


def batch_id(path: Path) -> str:
    return sha256_text(str(path.resolve()))[:20]


def _book_for(batch_path: Path, rel_parts: tuple[str, ...], unit: str,
              catalog: list[dict]) -> tuple[str, str]:
    haystack = " ".join([batch_path.name, *rel_parts])
    best: tuple[int, str, str] = (0, "", "")
    for book in catalog:
        score = 0
        name = str(book.get("name") or "")
        slug = str(book.get("slug") or "")
        if name and name in haystack:
            score += 4
        if slug and re.search(rf"(^|[^a-z]){re.escape(slug)}([^a-z]|$)", haystack):
            score += 2
        if unit and unit in [u for units in (book.get("volumes") or {}).values() for u in units]:
            score += 2
        if score > best[0]:
            best = (score, slug, name)
    if best[0] == 0:
        guess = unit or batch_path.name
        return "", guess
    return best[1], best[2]


def _walk_step4(batch: Path) -> list[Path]:
    found: list[Path] = []
    base_depth = len(batch.parts)
    for dirpath, dirnames, filenames in os.walk(batch):
        current = Path(dirpath)
        depth = len(current.parts) - base_depth
        if depth >= MAX_DEPTH:
            dirnames[:] = []
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS
                       and not d.startswith(".") and not _looks_like_backup(d)
                       and not (current / d).is_symlink()]
        for name in filenames:
            if name.endswith((".md",)) and "第4步-AI初审" in name and ".bak" not in name:
                candidate = current / name
                try:
                    candidate.resolve().relative_to(batch.resolve())
                except (OSError, ValueError):
                    continue
                found.append(candidate)
    return found


class WorkspaceScanner:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._cache: list[BatchRef] | None = None
        self._cache_at = 0.0

    def _review_index(self, batch: Path) -> dict[tuple[str, str], Path]:
        index: dict[tuple[str, str], Path] = {}
        json_dir = batch / "json"
        if not json_dir.exists():
            return index
        for path in json_dir.glob("step4-review-*.json"):
            if ".bak" in path.name:
                continue
            match = re.match(r"^step4-review-(.+?)__(.+?)(?:-[A-Z])?-\d{8}\.json$", path.name)
            if match:
                index[(match.group(1), match.group(2))] = path
                index.setdefault(("", match.group(2)), path)
        return index

    @staticmethod
    def _quick_stats(path: Path | None) -> tuple[int, int]:
        if not path or not path.exists():
            return 0, 0
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0, 0
        reviews = data.get("reviews") if isinstance(data, dict) else None
        if not isinstance(reviews, list):
            return 0, 0
        opinions = sum(
            len(s.get("opinions") or [])
            for review in reviews
            for s in (review.get("sentences") or [])
        )
        return len(reviews), opinions

    def scan_batch(self, batch: Path, catalog: list[dict], *, batch_kind: str,
                   readonly: bool) -> BatchRef | None:
        files = _walk_step4(batch)
        if not files:
            return None
        review_index = self._review_index(batch)
        grouped: dict[tuple[str, str], list[tuple[Path, str, str]]] = {}
        for path in files:
            match = STEP4_RE.match(path.name)
            if not match:
                continue
            unit = match.group("unit")
            cand = match.group("cand") or ""
            date = match.group("date")
            rel = path.relative_to(batch)
            parts = rel.parts[:-1]
            if parts and parts[-1] != unit:
                # 目录名与文件名不一致，说明是旧稿/备份副本或结构异常；
                # 桥接按单元目录名找不到文件，登记后必然 502，直接跳过。
                continue
            volume = parts[0] if len(parts) >= 2 else ""
            grouped.setdefault((volume, unit), []).append((path, cand, date))

        book_slug, book_name = _book_for(batch, (), next(iter(grouped))[1] if grouped else "", catalog)
        units: list[UnitRef] = []
        for (volume, unit), entries in grouped.items():
            entries.sort(key=lambda item: (item[2], item[1]))
            plain = [e for e in entries if not e[1]]
            chosen = plain[-1] if plain else entries[-1]
            path, cand, date = chosen
            review = review_index.get((volume, unit))
            blocks, opinions = self._quick_stats(review)
            units.append(UnitRef(
                batch_id=batch_id(batch), batch_path=batch, book_slug=book_slug,
                book_name=book_name, volume=volume, unit=unit, candidate=cand,
                step4_path=path, batch_kind=batch_kind, readonly=readonly,
                date=date, review_json=review, blocks=blocks, opinions=opinions,
            ))
        book_info = next((b for b in catalog if b.get("slug") == book_slug), None)
        volumes: dict[str, list[str]] = dict((book_info or {}).get("volumes") or {})
        volume_order = {key: index for index, key in enumerate(volumes)}
        chapter_order = {
            key: {name: index for index, name in enumerate(names)}
            for key, names in volumes.items()
        }

        def _sort_key(unit: UnitRef):
            if not unit.volume:
                return (-1, 0, unit.unit)
            return (
                volume_order.get(unit.volume, 10_000),
                chapter_order.get(unit.volume, {}).get(unit.unit, 10_000),
                unit.unit,
            )

        units.sort(key=_sort_key)
        if not book_slug:
            slug, name = _book_for(batch, (), units[0].unit if units else "", catalog)
            book_slug, book_name = slug, name
            for unit in units:
                unit.book_slug, unit.book_name = slug, name
        return BatchRef(
            id=batch_id(batch), path=batch, book_slug=book_slug, book_name=book_name,
            batch_kind=batch_kind, readonly=readonly, units=units,
            date=(units[0].date if units else ""),
        )

    def scan(self, *, force: bool = False, ttl: float = 60.0) -> list[BatchRef]:
        import time

        if self._cache is not None and not force and (time.time() - self._cache_at) < ttl:
            return self._cache
        catalog = []
        try:
            from .runner import get_gateway

            catalog = get_gateway().books()
        except Exception:  # noqa: BLE001
            catalog = []
        batches: list[BatchRef] = []
        for root in self.settings.output_roots:
            if not root.exists():
                continue
            container = root.name
            kind = "test" if container == TEST_CONTAINER else "production"
            candidates: list[Path] = []
            if any(root.glob("*第4步-AI初审*.md")):
                candidates.append(root)
            try:
                children = sorted([p for p in root.iterdir() if p.is_dir()])
            except OSError:
                continue
            for child in children:
                if (child.name in SKIP_DIRS or child.name.startswith(".")
                        or child.name == "_archive" or _looks_like_backup(child.name)):
                    continue
                candidates.append(child)
            for batch in candidates:
                readonly = ("_archive" in batch.parts
                            or (batch / "SHA256SUMS.txt").exists())
                ref = self.scan_batch(batch, catalog, batch_kind=kind, readonly=readonly)
                if ref:
                    if ref.batch_kind == "production" and ref.path.name.startswith("_"):
                        ref.readonly = True
                    batches.append(ref)
        batches.sort(key=lambda b: (b.batch_kind != "production", b.date or "", b.path.name), reverse=False)
        self._cache = batches
        self._cache_at = time.time()
        return batches

    def find(self, wid: str) -> BatchRef | None:
        return next((b for b in self.scan() if b.id == wid), None)

    def find_unit(self, wid: str, unit_id: str) -> UnitRef | None:
        batch = self.find(wid)
        if not batch:
            return None
        return next((u for u in batch.units if u.unit_id == unit_id or u.unit == unit_id), None)

    def invalidate(self) -> None:
        self._cache = None
