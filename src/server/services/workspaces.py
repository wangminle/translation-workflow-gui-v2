"""工作区装配服务：批次/单元读取、双轨统一模型、状态投影与登记。"""
from __future__ import annotations

import json
import re
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..config import Settings, get_settings
from ..db import Repository, get_database
from ..db.database import Database
from ..domain.errors import NotFound
from .. import __version__
from ..domain.models import (
    Block, BlockStepSnapshot, CheckupReport, Confirmation, Decision, Draft, GlossaryHit,
    Opinion, ReadingPosition, SearchHit, SearchResponse, SentenceGroup, UnitStats, UnitSummary,
    UnitWorkspace, WorkspaceDetail, WorkspaceInfo, ContractCheck,
)
from ..domain.opinions import opinion_evidence_version, opinion_fingerprint
from ..domain.state import block_state, project_stats
from ..gateway.adapters import BatchRef, UnitRef, WorkspaceScanner, batch_id
from ..gateway.cache import AssemblyCache
from ..gateway.runner import EngineGateway, get_gateway
from ..util import now_iso, sha256_sentences, sha256_text, today

# 同时存在的装配键上限；users 归零即回收，正常只有并发中的键留在表里。
ASSEMBLE_LOCK_CAP = 512


class _AssemblyLock:
    """同一装配键的互斥锁 + 借用计数（含等待者），供池内回收判断。"""

    __slots__ = ("lock", "users")

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.users = 0


class WorkspaceService:
    def __init__(self, *, settings: Settings | None = None, gateway: EngineGateway | None = None,
                 repo: Repository | None = None):
        self.settings = settings or get_settings()
        self.gateway = gateway or get_gateway()
        self.repo = repo or Repository(get_database())
        self.scanner = WorkspaceScanner(self.settings)
        # 键里绑定工作台版本与绑定的流水线版本：升级后旧结构缓存自然失效。
        self.cache = AssemblyCache(
            self.settings.runtime_dir / "cache" / "assembled",
            version=f"{__version__}|{self.settings.pipeline_version}",
        )
        # 同一批草稿文本在每次 unit() 装配时都会重切句；按文本指纹缓存，
        # 避免为每个草稿/每次刷新都启动一个桥接子进程。
        self._split_cache: dict[str, list[str]] = {}
        # 按缓存键去重（singleflight）：冷加载同章并发请求只跑一次桥接装配。
        # 借用与等待者都计入 users，只有 users 归零时才回收条目——只看 locked()
        # 会把「已取到锁、尚未进入 with」的线程漏判为空闲。
        self._assemble_locks: dict[str, _AssemblyLock] = {}
        self._assemble_locks_guard = threading.Lock()

    def _split_en(self, text: str) -> list[str]:
        key = sha256_text(text)
        cached = self._split_cache.get(key)
        if cached is not None:
            return list(cached)
        data = self.gateway.bridge("text", {"action": "split_en", "text": text},
                                   timeout=30)
        sentences = list(data.get("sentences") or [])
        if len(self._split_cache) > 1024:
            self._split_cache.clear()
        self._split_cache[key] = sentences
        return list(sentences)

    # ---------------- 批次 ----------------
    def _upsert(self, batch: BatchRef) -> dict:
        info = self.repo.upsert_workspace(
            wid=batch.id, path=str(batch.path), book_slug=batch.book_slug,
            book_name=batch.book_name, track="", batch_kind=batch.batch_kind,
            readonly=batch.readonly, meta={"date": batch.date},
        )
        return info

    def list_workspaces(self, *, force: bool = False) -> list[WorkspaceInfo]:
        batches = self.scanner.scan(force=force)
        out: list[WorkspaceInfo] = []
        for batch in batches:
            row = self._upsert(batch)
            position = self.repo.get_position(batch.id)
            confirmed = sum(self.repo.count_confirmations(batch.id, u.unit_id)
                            for u in batch.units)
            total = sum(u.blocks for u in batch.units)
            stats = UnitStats(
                total=total,
                opinions=sum(u.opinions for u in batch.units),
                bodies=max(0, total - len(batch.units)),
                titles=len(batch.units),
                confirmed=confirmed,
                pending_confirm=max(0, total - confirmed),
                coverage=round(confirmed / total, 4) if total else 0.0,
            )
            out.append(WorkspaceInfo(
                id=batch.id, path=str(batch.path), book_slug=batch.book_slug,
                book_name=batch.book_name, batch_kind=batch.batch_kind,  # type: ignore[arg-type]
                readonly=batch.readonly or self.gateway.doctor().readonly,
                registered=True, unit_count=len(batch.units), stats=stats,
                last_opened_at=row.get("last_opened_at"),
                position=ReadingPosition(**{k: position[k] for k in
                                            ("unit_id", "block_id", "unit_name", "updated_at")})
                if position else None,
                batch_date=batch.date,
                scan_error=None,
            ))
        return out

    def get_info(self, wid: str) -> WorkspaceInfo:
        batch = self.scanner.find(wid)
        if not batch:
            raise NotFound(f"批次不存在：{wid}", code="WORKSPACE_NOT_FOUND")
        self._upsert(batch)
        position = self.repo.get_position(wid)
        return WorkspaceInfo(
            id=batch.id, path=str(batch.path), book_slug=batch.book_slug,
            book_name=batch.book_name, batch_kind=batch.batch_kind,  # type: ignore[arg-type]
            readonly=batch.readonly or self.gateway.doctor().readonly,
            unit_count=len(batch.units),
            stats=UnitStats(total=sum(u.blocks for u in batch.units),
                            opinions=sum(u.opinions for u in batch.units)),
            last_opened_at=(self.repo.get_workspace(wid) or {}).get("last_opened_at"),
            position=ReadingPosition(**{k: position[k] for k in
                                        ("unit_id", "block_id", "unit_name", "updated_at")})
            if position else None,
            batch_date=batch.date,
        )

    def register(self, path: str) -> WorkspaceInfo:
        """手动登记批次：校验容器与存在性后加入扫描结果。"""
        root, mode = self.gateway.validate_output_root(Path(path))
        # 校验通过即视为可登记；扫描器下次会自然收录
        self.scanner.invalidate()
        batch = next((b for b in self.scanner.scan(force=True) if b.path.resolve() == root),
                     None)
        if not batch:
            raise NotFound("该目录下未发现 step4 初审稿", code="BATCH_EMPTY")
        return self.get_info(batch.id)

    def detail(self, wid: str, *, daily_target: int = 12) -> WorkspaceDetail:
        batch = self.scanner.find(wid)
        if not batch:
            raise NotFound(f"批次不存在：{wid}", code="WORKSPACE_NOT_FOUND")
        info = self.get_info(wid)
        units: list[UnitSummary] = []
        for ref in batch.units:
            confirmed = self.repo.count_confirmations(wid, ref.unit_id)
            units.append(UnitSummary(
                unit_id=ref.unit_id, volume=ref.volume, name=ref.unit,
                label=f"{ref.volume}·{ref.unit}" if ref.volume else ref.unit,
                step4_path=str(ref.step4_path), candidate=ref.candidate,
                blocks=ref.blocks, opinions=ref.opinions,
                stats=UnitStats(total=ref.blocks, opinions=ref.opinions, confirmed=confirmed,
                                bodies=max(0, ref.blocks - 1) if ref.blocks else 0,
                                titles=1 if ref.blocks else 0),
                track="legacy",
            ))
        volumes = list(dict.fromkeys(u.volume for u in batch.units if u.volume))
        info.track = None
        return WorkspaceDetail(
            info=info, volumes=volumes, units=units, daily_target=daily_target,
            today_confirmed=self.repo.count_confirmed_today(wid),
            last_position=info.position,
        )

    def set_position(self, wid: str, unit_id: str, block_id: str, unit_name: str = "") -> ReadingPosition:
        batch = self.scanner.find(wid)
        if not batch:
            raise NotFound(f"批次不存在：{wid}", code="WORKSPACE_NOT_FOUND")
        ref = self.find_unit(wid, unit_id)
        workspace = self.unit(wid, ref.unit_id)
        if block_id and not workspace.block(block_id):
            raise NotFound(f"块不存在：{block_id}", code="BLOCK_NOT_FOUND")
        self.repo.touch_workspace(wid)
        self.repo.set_position(wid, unit_id, unit_name, block_id)
        row = self.repo.get_position(wid) or {}
        return ReadingPosition(unit_id=unit_id, block_id=block_id,
                               unit_name=unit_name, updated_at=row.get("updated_at", ""))

    # ---------------- 单元装配 ----------------
    def find_unit(self, wid: str, unit_id: str) -> UnitRef:
        ref = self.scanner.find_unit(wid, unit_id)
        if not ref:
            raise NotFound(f"单元不存在：{unit_id}", code="UNIT_NOT_FOUND")
        selected = self.repo.cache_get(f"candidate:{wid}:{unit_id}") or {}
        candidate = str(selected.get("candidate") or "")
        if candidate and candidate != ref.candidate and candidate != "单稿":
            import re
            from dataclasses import replace

            pattern = re.compile(
                rf"^{re.escape(ref.unit)}-第4步-AI初审-{re.escape(candidate)}-(\d{{8}})\.md$"
            )
            hits = [p for p in ref.step4_path.parent.glob(
                f"{ref.unit}-第4步-AI初审-{candidate}-*.md") if pattern.match(p.name)]
            if hits:
                hits.sort(key=lambda p: p.stat().st_mtime)
                chosen = hits[-1]
                review = None
                json_dir = ref.batch_path / "json"
                cand_reviews = sorted(json_dir.glob(
                    f"step4-review-{ref.volume}__{ref.unit}-{candidate}-*.json")
                    if json_dir.exists() else [])
                if cand_reviews:
                    review = cand_reviews[-1]
                ref = replace(ref, candidate=candidate, step4_path=chosen,
                              review_json=review)
        return ref

    def _cache_inputs(self, ref: UnitRef) -> list[Path]:
        paths = [ref.step4_path, Path(str(ref.step4_path) + ".alignment.json")]
        cert = paths[1]
        if cert.exists():
            try:
                upstream = str(json.loads(cert.read_text(encoding="utf-8")).get("upstream") or "").strip()
                if upstream:
                    paths.append(Path(upstream))
            except (OSError, ValueError):
                pass
        if ref.review_json:
            paths.append(ref.review_json)
        book = self.gateway.book(ref.book_slug) if ref.book_slug else None
        config_candidates: list[Path] = []
        if book:
            # 书目 TOML 决定书名、源稿路径与源段解析口径：正文与证书都不变时，
            # 只改配置也会改变装配结果，必须计入缓存指纹（缓存已持久化且 TTL 7 天）。
            configured = book.get("config_files")
            if not configured and book.get("config"):
                configured = [book["config"]]
            for item in configured or []:
                cfg_path = Path(str(item))
                config_candidates.append(cfg_path)
                # 实时扫主配置同级 <stem>/*.toml，避免运行期新增/删除覆盖文件受 gateway.books() 300s 缓存影响。
                extra_dir = cfg_path.parent / cfg_path.stem
                if extra_dir.is_dir():
                    config_candidates.extend(sorted(extra_dir.glob("*.toml")))
        if self.settings.pipeline_root and ref.book_slug:
            books_dir = self.settings.pipeline_root / "3-基础设施" / "books"
            main_toml = books_dir / f"{ref.book_slug}.toml"
            if main_toml.is_file():
                config_candidates.append(main_toml)
            extra_dir = books_dir / ref.book_slug
            if extra_dir.is_dir():
                config_candidates.extend(sorted(extra_dir.glob("*.toml")))
        paths.extend(config_candidates)
        if book and book.get("ledger_dir"):
            ledger = Path(str(book["ledger_dir"]))
            rev = int(book.get("structure_revision") or 0)
            if rev:
                paths.append(ledger / f"{ref.book_slug}.structure.r{rev}.jsonl")
            paths.append(ledger / f"{ref.book_slug}.events.jsonl")
        if book and book.get("source"):
            paths.append(Path(str(book["source"])))
        if self.settings.pipeline_root:
            paths.append(self.settings.pipeline_root / "4-中间处理-md-files" / "佛教术语表.md")
        # 步骤快照按批次隔离读台账：任何批次只要自带 .ledger 就读它，不再限于测试批次。
        ledger = ref.batch_path / ".ledger"
        if ledger.exists():
            paths.extend(ledger.glob("*.jsonl"))
        # Step 1～3 的译文与章节说明取自章节目录下的 *.md.step.json，同样计入指纹。
        for step in (1, 2, 3):
            paths.extend(path for path in ref.step4_path.parent.glob(f"*-第{step}步-*.md.step.json")
                         if path.is_file())
        alignment_dir = ref.batch_path / "json" / "sentence-alignment"
        if alignment_dir.exists():
            paths.extend(path for path in alignment_dir.glob("*.json") if path.is_file())
        return list(dict.fromkeys(paths))

    @contextmanager
    def _assembly_guard(self, key: str) -> Iterator[None]:
        """singleflight 守卫：借用与等待都计数，归零才回收，避免同键并发拿到两把锁。"""
        with self._assemble_locks_guard:
            entry = self._assemble_locks.get(key)
            if entry is None:
                if len(self._assemble_locks) >= ASSEMBLE_LOCK_CAP:
                    # 只清理确定无人持有/等待的条目（正常已随手回收，这里兜底）。
                    self._assemble_locks = {
                        k: v for k, v in self._assemble_locks.items() if v.users
                    }
                entry = _AssemblyLock()
                self._assemble_locks[key] = entry
            entry.users += 1
        try:
            with entry.lock:
                yield
        finally:
            with self._assemble_locks_guard:
                entry.users -= 1
                if entry.users == 0 and self._assemble_locks.get(key) is entry:
                    self._assemble_locks.pop(key, None)

    def assemble(self, ref: UnitRef, *, use_cache: bool = True) -> dict:
        key = self.cache.key(
            book=ref.book_slug or ref.book_name, output_root=str(ref.batch_path),
            volume=ref.volume, unit=ref.unit, candidate=ref.candidate,
            inputs=self._cache_inputs(ref),
        )
        if use_cache:
            cached = self.cache.get(key)
            if cached:
                return cached
        with self._assembly_guard(key):
            if use_cache:
                cached = self.cache.get(key)
                if cached:
                    return cached
            payload = {
                "book": ref.book_slug or ref.book_name,
                "output_root": str(ref.batch_path),
                "volume": ref.volume,
                "unit": ref.unit,
                "candidate": ref.candidate,
                "mode": ref.batch_kind if ref.batch_kind in {"test", "production"} else "production",
                "batch_date": ref.date or self.gateway.batch_date(ref.batch_path),
            }
            data = self.gateway.bridge("assemble", payload, timeout=300)
            data.pop("_elapsed_ms", None)
            if use_cache:
                self.cache.put(key, data)
            return data

    def unit(self, wid: str, unit_id: str, *, use_cache: bool = True) -> UnitWorkspace:
        ref = self.find_unit(wid, unit_id)
        data = self.assemble(ref, use_cache=use_cache)
        return self._to_model(ref, data)

    def _to_model(self, ref: UnitRef, data: dict) -> UnitWorkspace:
        unit = data.get("unit") or {}
        blocks: list[Block] = []
        for raw in data.get("blocks") or []:
            block = Block(
                id=str(raw.get("id")),
                source_id=raw.get("source_id"),
                seq=int(raw.get("seq") or 0),
                kind=raw.get("kind") or "body",
                cn=raw.get("cn") or "",
                en_step3=raw.get("en_step3") or "",
                en=raw.get("en") or "",
                en_spans=[list(s) for s in raw.get("en_spans") or []],
                cn_sentences=list(raw.get("cn_sentences") or []),
                en_sentences=list(raw.get("en_sentences") or []),
                groups=[SentenceGroup(**{**g, "ratio": g.get("ratio") or
                                         f"{len(g.get('cn_ids') or [])}:{len(g.get('en_ids') or [])}"})
                        for g in raw.get("groups") or []],
                align_status=raw.get("align_status") or "ok",
                align_reason=raw.get("align_reason"),
                origin_page=raw.get("origin_page"),
                fingerprint=raw.get("fingerprint") or "",
                output_version=raw.get("output_version") or "",
                opinions=[Opinion(**op) for op in raw.get("opinions") or []],
                steps={key: BlockStepSnapshot(**snap)
                       for key, snap in (raw.get("steps") or {}).items()},
            )
            block._alignment_evidence = sha256_text(json.dumps([
                block.cn_sentences, block.align_status,
                [(group.cn_ids, group.en_ids) for group in block.groups],
            ], ensure_ascii=False))
            blocks.append(block)

        decisions_rows = self.repo.list_decisions(ref.batch_id, ref.unit_id)
        decisions = [Decision(**row) for row in decisions_rows]
        by_opinion = {d.opinion_id: d for d in decisions}
        confirmations = self.repo.active_confirmations(ref.batch_id, ref.unit_id)
        conf_by_block = {c["block_id"]: c for c in confirmations}
        invalidated = {}
        for row in self.repo.invalidated_confirmations(ref.batch_id, ref.unit_id):
            invalidated.setdefault(row["block_id"], row)
        parks = {row["block_id"] for row in self.repo.list_parks(ref.batch_id, ref.unit_id)}
        drafts = {row["block_id"]: row for row in
                  self.repo.list_drafts(ref.batch_id, ref.unit_id, status="active")}
        overrides = {row["block_id"]: row for row in
                     self.repo.list_alignment_overrides(ref.batch_id, ref.unit_id)}

        for block in blocks:
            for op in block.opinions:
                row = by_opinion.get(op.id)
                if row is None:
                    continue
                # 同 ID 的新意见内容或基底已变：旧裁决失效，不能静默沿用。
                if str(row.opinion_sha256 or "") == opinion_fingerprint(
                        op, opinion_evidence_version(str(unit.get("review_json") or ""))):
                    op.decision = row
            decision_map = {op.id: op.decision.action
                            for op in block.opinions if op.decision is not None}
            conf = conf_by_block.get(block.id)
            draft = drafts.get(block.id)
            effective_text = draft["text"] if draft else block.en
            valid_conf = bool(conf and conf.get("fingerprint") == sha256_text(effective_text))
            block.confirmed = valid_conf
            block.parked = block.id in parks
            block.has_draft = draft is not None
            block.draft_rev = int(draft["rev"]) if draft else 0
            draft_sentences: list[str] | None = None
            if draft and block.kind == "body":
                try:
                    draft_sentences = self._split_en(draft["text"])
                except Exception:  # noqa: BLE001
                    draft_sentences = None
            # 生效句列：有草稿按草稿切句，否则按磁盘 Step4。句组覆盖、句组确认与
            # 对齐编辑器都只认这一列，三处口径一致。
            en_now = draft_sentences if draft_sentences is not None else list(block.en_sentences)
            block.effective_en_sentences = list(en_now)
            override_applied = False
            override = overrides.get(block.id)
            if override:
                # 即使正文不变，上游句组证据刷新后也不能自动沿用旧覆盖；即使句数不变，
                # 英文句列变了（对调、改句界）也不能沿用——旧句组会按旧 E 号配错英文句。
                if (override["baseline_evidence"] == block._alignment_evidence
                        and len(en_now) == int(override["en_count"])
                        and override["en_sha256"] == sha256_sentences(en_now)):
                    cn_sents = list(block.cn_sentences)
                    block.groups = [SentenceGroup(
                        cn_ids=list(g["cn_ids"]), en_ids=list(g["en_ids"]),
                        cn_text="".join(cn_sents[i - 1] for i in g["cn_ids"] if 0 < i <= len(cn_sents)),
                        en_text=" ".join(en_now[i - 1] for i in g["en_ids"] if 0 < i <= len(en_now)),
                        status="grouped" if len(g["cn_ids"]) > 1 and len(g["en_ids"]) > 1 else "exact",
                        ratio=f"{len(g['cn_ids'])}:{len(g['en_ids'])}",
                    ) for g in override["groups"]]
                    block.align_status = "ok"
                    block.align_reason = None
                    override_applied = True
                else:
                    block.align_status = "pending"
                    block.align_reason = ("英文句列已变化，句级对齐待核验"
                                          if override["baseline_evidence"] == block._alignment_evidence
                                          else "句组证据已变化，句级对齐待核验")
            state, reasons = block_state(
                block, confirmed=valid_conf, parked=block.parked,
                decisions=decision_map, has_draft=block.has_draft,
            )
            if conf and not valid_conf:
                reasons.append("原确认因正文改动已失效，需要重新确认")
            elif not conf and block.id in invalidated:
                reason = invalidated[block.id].get("invalid_reason") or "draft_changed"
                label = {"draft_changed": "因草稿修改导致原确认失效",
                         "superseded": "原确认已被新确认取代"}.get(reason, f"原确认失效（{reason}）")
                reasons.append(label + "，需要重新确认")
            if override and not override_applied and block.align_reason:
                reasons.append(block.align_reason)
            # 有覆盖但没套上时，上面已经给出了确切原因（证据或英文句列变了）；
            # 不再用「整段编辑句数变化」覆盖它，那句话在这种情况下并不属实。
            if draft and block.kind == "body" and not override_applied and not override:
                if (draft_sentences is not None
                        and len(draft_sentences) != len(block.en_sentences)):
                    block.align_status = "pending"
                    block.align_reason = "整段编辑导致句数变化，句级对齐待核验"
                    reasons.append("句级对齐待核验：整段编辑后句数变化，需重切句")
            block.state = state
            block.stale_reasons = reasons

        stats = project_stats(blocks, drafts=len(drafts))
        contract = [ContractCheck(**c) for c in data.get("contract") or []]
        warnings = list(data.get("warnings") or [])
        readonly = ref.readonly or self.gateway.doctor().readonly
        return UnitWorkspace(
            workspace_id=ref.batch_id,
            book_slug=(data.get("book") or {}).get("slug") or ref.book_slug,
            book_name=(data.get("book") or {}).get("name") or ref.book_name,
            batch_root=str(ref.batch_path),
            batch_kind=ref.batch_kind,  # type: ignore[arg-type]
            track=data.get("track") or "legacy",  # type: ignore[arg-type]
            readonly=readonly,
            unit_id=ref.unit_id,
            volume=ref.volume,
            name=ref.unit,
            label=unit.get("label") or ref.unit,
            candidate=unit.get("candidate") or ref.candidate,
            structure_revision=int(unit.get("structure_revision") or 0),
            pipeline_version=self.gateway.doctor().version,
            step4_path=str(unit.get("step4_path") or ref.step4_path),
            step3_path=str(unit.get("step3_path") or ""),
            review_json=str(unit.get("review_json") or ""),
            cert_sha256=str(unit.get("cert_sha256") or ""),
            step4_sha256=str(unit.get("step4_sha256") or ""),
            ledger_events_sha256=str(unit.get("ledger_events_sha256") or ""),
            human_review=bool(unit.get("human_review")),
            output_version=str(unit.get("output_version") or ""),
            blocks=blocks,
            opinions=[op for b in blocks for op in b.opinions],
            stats=stats,
            glossary=[GlossaryHit(**g) for g in data.get("glossary") or []],
            contract=contract,
            warnings=warnings,
            generated_at=now_iso(),
            available_steps=list(unit.get("available_steps") or []),
            step_notes=dict(unit.get("step_notes") or {}),
            step_sources=dict(unit.get("step_sources") or {}),
        )

    # ---------------- 检索 ----------------
    def search(self, wid: str, query: str, *, limit: int = 80) -> SearchResponse:
        batch = self.scanner.find(wid)
        if not batch:
            raise NotFound(f"批次不存在：{wid}", code="WORKSPACE_NOT_FOUND")
        q = (query or "").strip()
        if not q:
            return SearchResponse(query=q)
        lowered = q.lower()
        hits: list[SearchHit] = []
        for ref in batch.units:
            try:
                workspace = self.unit(wid, ref.unit_id)
            except Exception:  # noqa: BLE001
                continue
            for block in workspace.blocks:
                for field, text in (("cn", block.cn), ("en", block.en), ("id", block.id)):
                    idx = (text or "").lower().find(lowered)
                    if idx < 0:
                        continue
                    start = max(0, idx - 40)
                    snippet = text[start: idx + len(q) + 60]
                    hits.append(SearchHit(block_id=block.id, unit_id=ref.unit_id,
                                          unit_name=ref.unit, field=field,  # type: ignore[arg-type]
                                          snippet=snippet, offset=idx))
                    break
                if len(hits) >= limit:
                    return SearchResponse(query=q, total=len(hits), hits=hits, truncated=True)
        return SearchResponse(query=q, total=len(hits), hits=hits, truncated=False)

    def glossary(self, wid: str) -> list[GlossaryHit]:
        batch = self.scanner.find(wid)
        if not batch:
            raise NotFound(f"批次不存在：{wid}", code="WORKSPACE_NOT_FOUND")
        seen: dict[str, GlossaryHit] = {}
        for ref in batch.units[:12]:
            try:
                ws = self.unit(wid, ref.unit_id)
            except Exception:  # noqa: BLE001
                continue
            for hit in ws.glossary:
                seen.setdefault(hit.term, hit)
        return sorted(seen.values(), key=lambda h: h.term)

    def clear_cache(self) -> int:
        self.gateway.close_workers()
        return self.cache.clear()


_service: WorkspaceService | None = None


def get_workspace_service() -> WorkspaceService:
    global _service
    if _service is None:
        _service = WorkspaceService()
    return _service


def reset_workspace_service() -> None:
    global _service
    _service = None
