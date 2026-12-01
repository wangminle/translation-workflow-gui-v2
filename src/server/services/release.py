"""发布门禁控制台、真人签收批准与正式 Word 交付（WBS 4.4 / 4.5）。

原则：
  * 三个门禁工具（release_gate / delivery_format_check / md_structure_check）一律经
    Engine Gateway 白名单子进程调用，面板展示的每一条都来自工具的原始输出行；
  * 批准状态不存布尔值，每次由「批准记录登记的指纹 ↔ 当前磁盘指纹」实时投影；
  * 内容检查 FAIL 或 WARN 未逐条接受时拒绝批准；正式导出必须有有效批准。
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Iterable

from ..config import Settings, get_settings
from ..db import Repository, get_database
from ..domain.errors import Conflict, Forbidden, NotFound, Unprocessable, WorkbenchError
from ..domain.models import (
    ApproveRequest, ApproveResult, ApprovalFile, ApprovalStatus, GateGroup, GateItem,
    GateReport, ReleaseExportRequest, ReleaseExportResult, ReleaseStatus, ReleaseTarget,
    ReleaseTargets,
)
from ..gateway.adapters import BatchRef, UnitRef
from ..gateway.runner import CommandResult, EngineGateway, get_gateway
from ..util import now, now_iso, sha256_file, sha256_text
from .production_gate import get_production_gate
from .workspaces import WorkspaceService, get_workspace_service

STEP4_NAME_RE = re.compile(r"^(?P<unit>.+)-第4步-AI初审-(?:(?P<cand>[A-Z])-)?(?P<date>\d{8})\.md$")
BLOCK_ID_RE = re.compile(r"\b(?:U\d+-)?P\d{4}(?:\.\d+)*\b")
DELIVERY_NOT_COMMITTED = {
    "尚无已提交交付批次",
    "台账模式无已提交交付批次文件，无法绑定批准指纹",
}
# 生成新交付批次即可让门禁通过的台账状态。blocked（还有重建解决不了的原因）与 corrupt
# （批次受损）都不在此列：前者先把内容问题处理掉，后者必须人工排查。
DELIVERY_REGENERABLE = {"none", "stale"}
# 正式交付件的目录名后缀与交付清单的 schema（见 export()）。
FORMAL_DIR_SUFFIX = "-正式交付"
FORMAL_SCHEMA = "workbench-formal-delivery/1"
TOOL_LABELS = {
    "release_gate": "发布门禁（run.py --release-check 同源）",
    "delivery_format_check": "交付前形式检查",
    "md_structure_check": "Step4 结构自检",
    "approval": "人工批准记录",
}


# ---------------- 输出解析（纯函数，便于单测） ----------------


def parse_release_gate(stdout: str, returncode: int, stderr: str = "", *,
                       ledger_track: bool = False, deferrable: Iterable[str] = ()) -> list[GateItem]:
    """release_gate.py：`⚠ …` 为警告、`✗ …` 为阻断，末行是汇总。

    deferrable 是桥接分类出的「生成新交付批次即可解决」的交付闸门原因（逐字匹配）；
    这些 FAIL 不拦批准，由 approve() 先重建批次再重新过闸。
    """
    deferred = set(deferrable)
    items: list[GateItem] = []
    summary = ""
    for raw in (stdout or "").splitlines():
        line = raw.strip()
        if line.startswith("✗ "):
            message = line[2:].strip()
            items.append(GateItem(id=f"rg-{len(items) + 1}", tool="release_gate", level="fail",
                                  message=message, blocks_approval=not (
                                      message in deferred
                                      or (ledger_track and message in DELIVERY_NOT_COMMITTED)
                                      or message.startswith((
                                          "无人工批准记录", "批准记录损坏", "批准记录缺 approver/basis",
                                          "批准记录与当前产物不一致",
                                      )))))
        elif line.startswith("⚠ "):
            items.append(GateItem(id=f"rg-{len(items) + 1}", tool="release_gate", level="warn",
                                  message=line[2:].strip()))
        elif line.startswith("==="):
            summary = line.strip("= ").strip()
    if returncode == 0 and summary:
        items.append(GateItem(id=f"rg-{len(items) + 1}", tool="release_gate", level="pass",
                              message=summary))
    if returncode not in (0, 1) or (not items and not summary):
        tail = (stderr or stdout or "").strip()[-400:]
        items.append(GateItem(id=f"rg-{len(items) + 1}", tool="release_gate", level="fail",
                              message=f"门禁命令异常退出（exit={returncode}）：{tail}"))
    return items


def parse_format_check(stdout: str, returncode: int, stderr: str = "") -> list[GateItem]:
    """delivery_format_check.py：`  ✓ 名称[ — 详情]` / `  ✗ 名称 — 详情` / `结论：a/b 通过`。"""
    items: list[GateItem] = []
    conclusion = ""
    for raw in (stdout or "").splitlines():
        line = raw.strip()
        if line.startswith("✓ "):
            name, _, detail = line[2:].partition(" — ")
            items.append(GateItem(id=f"dfc-{len(items) + 1}", tool="delivery_format_check",
                                  level="pass", message=name.strip() + (f"：{detail.strip()}" if detail else "")))
        elif line.startswith("✗ "):
            name, _, detail = line[2:].partition(" — ")
            items.append(GateItem(id=f"dfc-{len(items) + 1}", tool="delivery_format_check",
                                  level="fail", message=name.strip() + (f"：{detail.strip()}" if detail else "")))
        elif line.startswith("结论："):
            conclusion = line
    if conclusion:
        items.append(GateItem(id=f"dfc-{len(items) + 1}", tool="delivery_format_check",
                              level="pass" if returncode == 0 else "fail", message=conclusion))
    if returncode not in (0, 1) or not items:
        tail = (stderr or stdout or "").strip()[-400:]
        items.append(GateItem(id=f"dfc-{len(items) + 1}", tool="delivery_format_check", level="fail",
                              message=f"形式检查异常退出（exit={returncode}）：{tail}"))
    return items


def _is_blocking_structure_item(text: str) -> bool:
    return ("空 `<u>" in text) or ("`<u>` 不成对" in text)


def parse_structure_check(stdout: str, returncode: int, stderr: str = "") -> list[GateItem]:
    """md_structure_check.py 目录模式：文件行后跟 `   - 条目`，末行 `合计 N 份文件 / M 项（阻断 K）`。"""
    items: list[GateItem] = []
    current = ""
    count = 0
    total_line = ""
    for raw in (stdout or "").splitlines():
        stripped = raw.strip()
        if stripped.startswith("- "):
            count += 1
            text = stripped[2:].strip()
            items.append(GateItem(id=f"msc-{count}", tool="md_structure_check",
                                  level="fail" if _is_blocking_structure_item(text) else "warn",
                                  message=text, file=current))
            continue
        if stripped.startswith("合计 "):
            total_line = stripped
            continue
        if stripped.endswith(".md") and ("/" in stripped or "\\" in stripped):
            current = stripped
        elif "未发现结构问题" in stripped or "未发现问题" in stripped:
            items.append(GateItem(id=f"msc-{count + 1}", tool="md_structure_check", level="pass",
                                  message=stripped))
    if total_line:
        items.append(GateItem(id=f"msc-{count + 1}", tool="md_structure_check", level="pass",
                              message=total_line))
    if returncode not in (0, 1) or not items:
        tail = (stderr or stdout or "").strip()[-400:]
        items.append(GateItem(id=f"msc-{count + 1}", tool="md_structure_check", level="fail",
                              message=f"结构自检异常退出（exit={returncode}）：{tail}"))
    return items


def locate_message(message: str, file: str = "") -> tuple[str, str]:
    """从工具输出里猜出章节与块：块 ID 直接取；章节名取 Step4 文件名或消息里出现的目录名。"""
    block = BLOCK_ID_RE.search(message or "")
    unit = ""
    name = Path(file).name if file else ""
    match = STEP4_NAME_RE.match(name)
    if match:
        unit = match.group("unit")
    else:
        head = re.search(r"([^\s/\\：:，,]+)-第4步-AI初审", message or "")
        if head:
            unit = head.group(1)
    return unit, block.group(0) if block else ""


def gate_warns(report: GateReport | None) -> list[GateItem]:
    """需要逐条书面签收的 WARN：不含「人工批准记录」组。"""
    if report is None:
        return []
    return [i for g in report.groups if g.tool != "approval" for i in g.items if i.level == "warn"]


def warn_fingerprint(items: Iterable[GateItem]) -> str:
    """WARN 清单的内容指纹：工具、正文、文件与定位逐条计入，顺序敏感。

    条目 ID（rg-1 等）只由输出位置决定：报告展示后第一条 WARN 换成另一条，ID 不变。
    签收理由必须绑定到审批人实际看到的内容上，所以比对内容指纹而不是 ID。
    """
    return sha256_text(json.dumps([
        [item.tool, item.message, item.file, item.unit_id or "", item.block_id or ""]
        for item in items
    ], ensure_ascii=False))


# ---------------- 服务 ----------------


class ReleaseService:
    STATUS_TTL = 5.0

    def __init__(self, workspaces: WorkspaceService | None = None, repo: Repository | None = None,
                 gateway: EngineGateway | None = None, settings: Settings | None = None):
        self.workspaces = workspaces or get_workspace_service()
        self.repo = repo or Repository(get_database())
        self.gateway = gateway or get_gateway()
        self.settings = settings or get_settings()
        self._status_cache: dict[tuple[str, str, str], tuple[float, ApprovalStatus, tuple]] = {}

    # ---- 目标与公共 ----
    def _batch(self, wid: str) -> BatchRef:
        batch = self.workspaces.scanner.find(wid)
        if not batch:
            raise NotFound(f"批次不存在：{wid}", code="WORKSPACE_NOT_FOUND")
        return batch

    def _target(self, wid: str, key: str, kind: str) -> tuple[BatchRef, list[UnitRef]]:
        batch = self._batch(wid)
        units = [u for u in batch.units if (u.volume == key if kind == "volume" else not u.volume and u.unit == key)]
        if not units:
            raise NotFound(f"发布目标不存在：{key}", code="RELEASE_TARGET_NOT_FOUND")
        return batch, units

    @staticmethod
    def _target_list(batch: BatchRef) -> list[ReleaseTarget]:
        volumes = list(dict.fromkeys(u.volume for u in batch.units if u.volume))
        out = [ReleaseTarget(key=v, label=v, kind="volume",
                             unit_count=sum(1 for u in batch.units if u.volume == v)) for v in volumes]
        out += [ReleaseTarget(key=u.unit, label=u.unit, kind="unit", unit_count=1)
                for u in batch.units if not u.volume]
        return out

    def target_kind(self, wid: str, key: str) -> str:
        batch = self._batch(wid)
        for item in self._target_list(batch):
            if item.key == key:
                return item.kind
        raise NotFound(f"发布目标不存在：{key}", code="RELEASE_TARGET_NOT_FOUND")

    def targets(self, wid: str) -> ReleaseTargets:
        batch = self._batch(wid)
        out = self._target_list(batch)
        track = "legacy"
        if batch.units:
            try:
                track = self.workspaces.unit(wid, batch.units[0].unit_id).track
            except Exception:  # noqa: BLE001
                track = "legacy"
        return ReleaseTargets(workspace_id=wid, book_slug=batch.book_slug, book_name=batch.book_name,
                              track=track, readonly=batch.readonly,
                              batch_kind=batch.batch_kind, targets=out)

    def _payload(self, batch: BatchRef, key: str, kind: str) -> dict:
        return {
            "key": key, "kind": kind,
            "book": batch.book_slug or batch.book_name,
            "output_root": str(batch.path),
            "mode": batch.batch_kind if batch.batch_kind in {"test", "production"} else "production",
            "batch_date": batch.date,
            "volume": key if kind == "volume" else "",
            "unit": key if kind == "unit" else "",
        }

    def _tool(self, tool: str, args: list[str], batch: BatchRef, *, writable: bool = False,
              timeout: float = 600) -> CommandResult:
        return self.gateway.run_tool(
            tool, args, book_slug=batch.book_slug or batch.book_name,
            output_root=batch.path, mode=batch.batch_kind, timeout=timeout, writable=writable)

    def _require_writable(self, batch: BatchRef) -> None:
        if batch.readonly:
            raise Forbidden("归档批次只读：不能批准或导出正式交付件", code="ARCHIVE_READONLY")

    # ---- 批准状态投影 ----
    @staticmethod
    def _watched_paths(units: list[UnitRef]) -> list[str]:
        """发布范围内各章的 Step4 与证书：重新落稿改的是它们，批准文件本身一字不动。"""
        return [str(path) for ref in units for path in (ref.step4_path, Path(str(ref.step4_path) + ".alignment.json"))]

    @staticmethod
    def _fingerprint(status: ApprovalStatus, watched: Iterable[str] = ()) -> tuple:
        """批准状态所依赖的全部路径的 (mtime, size)；任何一个字节变化都会让缓存失效。

        除批准文件与绑定产物外，还计入桥接上报的台账证据（事件流、活动结构、交付批次）
        与发布范围内各章的 Step4/证书。这些路径的父目录也计入，新出现的批次目录或
        结构版本文件同样会让缓存失效。
        """
        paths: list[Path] = []
        for raw in [status.approval_path, *(f.path for f in status.finals),
                    *status.evidence, *watched]:
            path = Path(raw)
            if raw and path not in paths:
                paths.append(path)
        directories = sorted({path.parent for path in paths}, key=str)
        marks = []
        for path in paths + directories:
            try:
                stat = path.stat()
                marks.append((str(path), stat.st_mtime_ns, stat.st_size))
            except OSError:
                marks.append((str(path), None, None))
        return tuple(marks)

    def approval(self, wid: str, key: str, kind: str, *, fresh: bool = False) -> ApprovalStatus:
        """按磁盘指纹实时投影。缓存只在批准文件、产物文件与台账证据的 mtime/size 都没变时复用，
        所以「批准后改一个字节」或「重新落稿只改了台账和章节文件」在下一次查询都会显示为失效。"""
        batch, units = self._target(wid, key, kind)
        cache_key = (wid, key, kind)
        hit = self._status_cache.get(cache_key)
        watched = self._watched_paths(units)
        if hit and not fresh and self._fingerprint(hit[1], watched) == hit[2]:
            return hit[1]
        data = self.gateway.bridge("approval_status", self._payload(batch, key, kind), timeout=120)
        status = ApprovalStatus(
            key=key, approval_path=str(data.get("approval_path") or ""),
            exists=bool(data.get("exists")), valid=bool(data.get("valid")),
            approver=str(data.get("approver") or ""), basis=str(data.get("basis") or ""),
            date=str(data.get("date") or ""), approval_sha256=str(data.get("approval_sha256") or ""),
            warnings_at_approval=[str(w) for w in data.get("warnings_at_approval") or []],
            files=[ApprovalFile(**f) for f in data.get("files") or []],
            finals=[ApprovalFile(**f) for f in data.get("finals") or []],
            problems=[str(p) for p in data.get("problems") or []],
            ledger_track=bool(data.get("ledger_track")),
            ledger_state=str(data.get("ledger_state") or "unclassified"),
            ledger_reasons=[str(r) for r in data.get("ledger_reasons") or []],
            ledger_regenerable=[str(r) for r in data.get("ledger_regenerable") or []],
            evidence=[str(p) for p in data.get("evidence") or []],
        )
        self._status_cache[cache_key] = (time.monotonic(), status, self._fingerprint(status, watched))
        return status

    # ---- 门禁检查 ----
    def run_gate(self, wid: str, key: str, kind: str, *, actor: str = "",
                 use_cache: bool = True) -> GateReport:
        batch, units = self._target(wid, key, kind)
        cache_key = f"gate-report:{wid}:{kind}:{key}"
        if use_cache:
            cached = self.repo.cache_get(cache_key)
            if cached and cached.get("report"):
                return GateReport(**cached["report"])
        errors: list[str] = []
        groups: list[GateGroup] = []
        scope_arg = scope_arg_of(kind, key)
        approval = self.approval(wid, key, kind, fresh=True)
        # 交付闸门原因里只说明「清单落后于台账」的那部分（桥接逐条分类）可以由生成新交付批次
        # 解决，不拦批准：approve() 会先重建批次再重新过闸。批次受损（corrupt）一律按阻断处理。
        deferrable = (approval.ledger_regenerable
                      if approval.ledger_state in {"none", "stale", "blocked"} else [])

        def run(tool: str, args: list[str]) -> CommandResult:
            return self._tool(tool, args, batch)

        # 1) 发布门禁（只读校验，含台账闸门与批准记录比对）
        try:
            res = run("release_gate", [f"--book={batch.book_slug or batch.book_name}", scope_arg, "check"])
            groups.append(GateGroup(tool="release_gate", label=TOOL_LABELS["release_gate"],
                                    ok=res.returncode == 0, exit_code=res.returncode,
                                    duration_ms=round(res.duration_ms, 1),
                                    summary=_last_line(res.stdout, "==="),
                                    items=parse_release_gate(res.stdout, res.returncode, res.stderr,
                                                             ledger_track=approval.ledger_track,
                                                             deferrable=deferrable)))
        except WorkbenchError as exc:
            errors.append(f"release_gate：{exc.message}")

        # 2) 交付前形式检查
        try:
            res = run("delivery_format_check", [
                f"--root={batch.path}", f"--book={batch.book_slug or batch.book_name}",
                *delivery_scope_args(kind, key, units)])
            groups.append(GateGroup(tool="delivery_format_check", label=TOOL_LABELS["delivery_format_check"],
                                    ok=res.returncode == 0, exit_code=res.returncode,
                                    duration_ms=round(res.duration_ms, 1),
                                    summary=_last_line(res.stdout, "结论："),
                                    items=parse_format_check(res.stdout, res.returncode, res.stderr)))
        except WorkbenchError as exc:
            errors.append(f"delivery_format_check：{exc.message}")

        # 3) Step4 结构自检只覆盖当前发布范围，不能把旁卷或 _work 回写备份算进来。
        try:
            items: list[GateItem] = []
            exit_code = 0
            duration_ms = 0.0
            for ref in units:
                res = run("md_structure_check", [f"--root={ref.step4_path}"])
                exit_code = max(exit_code, res.returncode)
                duration_ms += res.duration_ms
                for item in parse_structure_check(res.stdout, res.returncode, res.stderr):
                    item.id = f"msc-{len(items) + 1}"
                    items.append(item)
            groups.append(GateGroup(tool="md_structure_check", label=TOOL_LABELS["md_structure_check"],
                                    ok=all(i.level != "fail" for i in items), exit_code=exit_code,
                                    duration_ms=round(duration_ms, 1),
                                    summary=(f"发布范围 {len(units)} 章 / {len(items)} 项提示"
                                             if items else f"发布范围 {len(units)} 章：未发现结构问题"),
                                    items=items))
        except WorkbenchError as exc:
            errors.append(f"md_structure_check：{exc.message}")

        # 4) 人工批准记录（实时投影，不取工具缓存）
        groups.append(GateGroup(
            tool="approval", label=TOOL_LABELS["approval"], ok=approval.valid,
            items=[] if approval.valid else [
                GateItem(id="ap-1", tool="approval", level="fail", message=p)
                for p in (approval.problems or ["无人工批准记录：须人工复核后由批准人签收"])] +
            ([GateItem(id="ap-ok", tool="approval", level="pass",
                       message=f"批准有效：{approval.approver} 于 {approval.date} 签收，绑定 {len(approval.files)} 个文件指纹")]
             if approval.valid else [])))

        self._attach_locations(wid, key, kind, units, groups)
        for message in errors:
            groups.append(GateGroup(tool="error", label="工具调用失败", ok=False,
                                    items=[GateItem(id=f"err-{len(groups)}", tool="error", level="fail", message=message)]))
        report = GateReport(
            workspace_id=wid, target=key, kind=kind,
            track="ledger" if approval.ledger_track else "legacy",
            generated_at=now_iso(), errors=errors, groups=groups, approval=approval,
        )
        all_items = report.all_items()
        report.fail_count = sum(1 for i in all_items if i.level == "fail")
        report.warn_count = sum(1 for i in all_items if i.level == "warn")
        report.pass_count = sum(1 for i in all_items if i.level == "pass")
        report.ok = not report.fail_count
        report.warn_fingerprint = warn_fingerprint(gate_warns(report))
        self.repo.cache_put(cache_key, "gate_report", {"report": report.model_dump(), "actor": actor})
        self.repo.append_audit(action="release.gate", actor=actor, wid=wid,
                               unit_id=key, detail={"kind": kind, "ok": report.ok,
                                                    "fail": report.fail_count, "warn": report.warn_count})
        return report

    def cached_report(self, wid: str, key: str, kind: str) -> GateReport | None:
        cached = self.repo.cache_get(f"gate-report:{wid}:{kind}:{key}")
        return GateReport(**cached["report"]) if cached and cached.get("report") else None

    def _attach_locations(self, wid: str, key: str, kind: str, units: list[UnitRef],
                          groups: list[GateGroup]) -> None:
        """给 FAIL/WARN 条目补上章节与块，供一键回跳；结构自检再精确定位到段。"""
        unit_names = {u.unit: u for u in units}
        block_lookup: dict[str, tuple[str, str]] = {}
        for group in groups:
            for item in group.items:
                if item.level == "pass":
                    continue
                unit_name, block_id = locate_message(item.message, item.file)
                ref = unit_names.get(unit_name)
                if ref is None and unit_name:
                    ref = next((u for u in units if unit_name in u.unit), None)
                if ref is None:
                    # 消息里没有文件名时，找名字出现在消息里的章节（最长优先）。
                    candidates = sorted((u for u in units if u.unit and u.unit in item.message),
                                        key=lambda u: -len(u.unit))
                    ref = candidates[0] if candidates else None
                if ref is not None:
                    item.unit_id = ref.unit_id
                if block_id:
                    if block_id not in block_lookup:
                        block_lookup[block_id] = self._block_location(wid, units, block_id)
                    found_unit, _ = block_lookup[block_id]
                    if found_unit:
                        item.unit_id, item.block_id = found_unit, block_id

        # 结构自检：按单元把问题落到具体段（块 ID）。
        structure = next((g for g in groups if g.tool == "md_structure_check"), None)
        if structure is None:
            return
        by_path: dict[str, list[GateItem]] = {}
        for item in structure.items:
            if item.level != "pass" and item.file:
                by_path.setdefault(item.file, []).append(item)
        for ref in units:
            targets = [item for path, items in by_path.items()
                       if Path(path).resolve() == Path(ref.step4_path).resolve() for item in items]
            if not targets:
                continue
            try:
                data = self.gateway.bridge("locate_issues", {"step4_path": str(ref.step4_path)}, timeout=120)
            except WorkbenchError:
                continue
            located = data.get("issues") or []
            by_text: dict[str, list[int]] = {}
            for issue in located:
                by_text.setdefault(str(issue.get("item") or ""), []).append(int(issue.get("paragraph") or 0))
            block_ids = self._unit_block_ids(wid, ref)
            for item in targets:
                paragraphs = by_text.get(item.message) or []
                if len(paragraphs) == 1:
                    idx = paragraphs[0]
                    if 0 <= idx < len(block_ids):
                        item.unit_id, item.block_id = ref.unit_id, block_ids[idx]
                elif len(paragraphs) > 1:
                    item.unit_id = ref.unit_id
                    item.message = f"{item.message}（共 {len(paragraphs)} 段）"

    def _unit_block_ids(self, wid: str, ref: UnitRef) -> list[str]:
        try:
            ws = self.workspaces.unit(wid, ref.unit_id)
            return [b.id for b in ws.blocks]
        except Exception:  # noqa: BLE001
            return []

    def _block_location(self, wid: str, units: list[UnitRef], block_id: str) -> tuple[str, str]:
        for ref in units:
            if block_id in self._unit_block_ids(wid, ref):
                return ref.unit_id, block_id
        return "", ""

    @staticmethod
    def _has_approval_file(batch: BatchRef, target_key: str) -> bool:
        return (batch.path / target_key / "发布批准.json").is_file() or (batch.path / "发布批准.json").is_file()

    def status(self, wid: str, key: str | None = None, kind: str = "volume") -> ReleaseStatus:
        """门禁页与顶栏用：批准是否存在且仍有效；只做投影，不缓存成布尔值。"""
        batch = self._batch(wid)
        all_targets = [(t.key, t.kind) for t in self._target_list(batch)]
        wanted = [(key, kind)] if key else all_targets
        summary: list[dict] = []
        approval: ApprovalStatus | None = None
        stale = False
        for target_key, target_kind in wanted:
            # 顶栏全量轮询只关心「已有批准是否失效」：磁盘上根本没有 发布批准.json 且缓存里也没有
            # 记录时，直接判定未批准，避免每次冷轮询为整书 5 个卷串行启动桥接子进程。
            if not key and not self._has_approval_file(batch, target_key):
                hit = self._status_cache.get((wid, target_key, target_kind))
                if not hit or not hit[1].exists:
                    summary.append({"key": target_key, "kind": target_kind, "exists": False,
                                    "valid": False, "stale": False})
                    continue
            try:
                current = self.approval(wid, target_key, target_kind)
            except (NotFound, WorkbenchError):
                continue
            exists = current.exists
            summary.append({"key": target_key, "kind": target_kind, "exists": exists,
                            "valid": current.valid, "stale": exists and not current.valid})
            if key:
                approval = current
                stale = exists and not current.valid
        cached = self.cached_report(wid, key, kind) if key else None
        return ReleaseStatus(target=key or None, approval=approval, stale=stale,
                             gate_ok=cached.ok if cached else None, targets=summary)

    # ---- 批准签收 ----
    @staticmethod
    def _blocking(report: GateReport, *, after_delivery: bool = False) -> list[GateItem]:
        """此刻真正拦住批准或交付的 FAIL：不含「人工批准记录」组。

        after_delivery=True 表示交付批次已经重建过，仍残留的交付闸门原因不再可推迟。
        """
        deferred = (set(report.approval.ledger_regenerable)
                    if after_delivery and report.approval else set())
        return [i for g in report.groups if g.tool != "approval" for i in g.items
                if i.level == "fail" and (i.blocks_approval or (
                    after_delivery and (i.message in DELIVERY_NOT_COMMITTED or i.message in deferred)))]

    @staticmethod
    def _needs_delivery_batch(report: GateReport) -> bool:
        """台账轨需要先生成交付批次：尚无批次，或旧批次只是快照过期。"""
        state = report.approval.ledger_state if report.approval else ""
        return state in DELIVERY_REGENERABLE or any(
            i.tool == "release_gate" and i.level == "fail" and i.message in DELIVERY_NOT_COMMITTED
            for i in report.all_items())

    def approve(self, wid: str, key: str, kind: str, req: ApproveRequest, actor: str) -> ApproveResult:
        batch, units = self._target(wid, key, kind)
        self._require_writable(batch)
        # WBS 3.8：批准会写生产批次里的 发布批准.json（台账轨还会生成交付批次）。
        get_production_gate().ensure_allowed(batch.path, actor)
        if not req.approver.strip() or not req.basis.strip():
            raise Unprocessable("批准人与批准依据不能为空", code="APPROVER_REQUIRED")
        self.gateway.ensure_write()
        self.gateway.validate_output_root(batch.path, mode=batch.batch_kind)
        self._require_no_drafts(wid, units)
        report = self.run_gate(wid, key, kind, actor=actor, use_cache=False)
        # 签收理由必须对应审批人实际看到的那份告警。条目 ID（rg-1 等）只由输出位置决定：
        # 报告展示后第一条 WARN 换成另一条，ID 不变而内容已不同。内容指纹对不上就要求
        # 重新检查、重新逐条确认（WBS 4.5），绝不把旧理由写成对新告警的签收。
        if not req.warn_fingerprint or req.warn_fingerprint != report.warn_fingerprint:
            raise Unprocessable("门禁告警与您签收时不一致（尚未检查或已发生变化），请重新检查并逐条确认",
                                code="WARN_CHANGED", details={"report": report.model_dump()})
        blocking = self._blocking(report)
        if blocking:
            raise Unprocessable("门禁存在 FAIL，不能批准签收", code="RELEASE_GATE_FAILED",
                                details={"report": report.model_dump(), "count": len(blocking)})
        warns = gate_warns(report)
        reasons = {a.id: a.reason.strip() for a in req.acknowledgements}
        missing = [w.id for w in warns if not reasons.get(w.id)]
        if missing:
            raise Unprocessable("每条 WARN 都必须填写书面接受理由后才能批准", code="WARN_UNACKNOWLEDGED",
                                details={"missing": missing, "report": report.model_dump()})
        delivery: dict = {}
        if report.track == "ledger" and self._needs_delivery_batch(report):
            # 旧交付批次的清单快照与当前台账不符，是正常落稿后的常态：生成新批次后重新过闸。
            # 批次受损（corrupt）或还有重建解决不了的原因（blocked）都不走这条路：前者必须
            # 人工排查，后者的内容问题已经在上面作为 FAIL 拦下了。
            # WBS 3.8：门禁检查耗时不短，写生产台账之前再验一次闸门。
            get_production_gate().ensure_allowed(batch.path, actor)
            try:
                delivery = self.gateway.bridge("delivery_commit", {
                    **self._payload(batch, key, kind),
                    "batch_id": f"B{now().strftime('%Y%m%d-%H%M%S-%f')}",
                }, timeout=900)
            except WorkbenchError as exc:
                raise Unprocessable(f"台账交付批次未生成：{exc.message}",
                                    code="DELIVERY_NOT_READY") from exc
            checked = self.run_gate(wid, key, kind, actor=actor, use_cache=False)
            remaining = self._blocking(checked, after_delivery=True)
            if remaining:
                raise Unprocessable("生成交付批次后门禁仍有 FAIL，不能批准签收", code="RELEASE_GATE_FAILED",
                                    details={"report": checked.model_dump(), "count": len(remaining)})
            if checked.warn_fingerprint != req.warn_fingerprint:
                raise Unprocessable("生成交付批次后告警已变化，请重新检查并逐条确认", code="WARN_CHANGED",
                                    details={"report": checked.model_dump()})
        composed = req.basis.strip()
        if warns:
            composed += "\n\n【WARN 逐条接受】\n" + "\n".join(
                f"{n}. {w.message} —— 理由：{reasons[w.id]}" for n, w in enumerate(warns, start=1))
        # WBS 3.8：上面（最多）两次门禁检查都可能耗时，写批准记录之前最后再验一次闸门。
        get_production_gate().ensure_allowed(batch.path, actor)
        res = self._tool("release_gate", [
            f"--book={batch.book_slug or batch.book_name}", scope_arg_of(kind, key), "approve",
            f"--approver={req.approver.strip()}", f"--basis={composed}",
        ], batch, writable=True, timeout=900)
        if not res.ok:
            raise Unprocessable(
                f"批准写入失败（exit={res.returncode}）：{(res.stderr or res.stdout)[-500:].strip()}",
                code="APPROVE_FAILED")
        approval = self.approval(wid, key, kind, fresh=True)
        if not approval.valid:
            raise Unprocessable("批准已写入但复核未通过，请重新检查门禁", code="APPROVAL_INVALID",
                                details={"problems": approval.problems})
        self.repo.append_audit(action="release.approve", actor=actor, wid=wid, unit_id=key,
                               detail={"kind": kind, "approver": approval.approver,
                                       "basis": approval.basis, "date": approval.date,
                                       "acknowledged": len(warns),
                                       "delivery_batch": delivery.get("batch_id", ""),
                                       "approval_sha256": approval.approval_sha256,
                                       "files": [f.model_dump() for f in approval.files]})
        report = self.run_gate(wid, key, kind, actor=actor, use_cache=False)
        return ApproveResult(ok=True, approval=approval, report=report)

    # ---- 正式 Word 导出 ----
    def export(self, wid: str, key: str, kind: str, req: ReleaseExportRequest,
               actor: str) -> ReleaseExportResult:
        batch, units = self._target(wid, key, kind)
        self._require_writable(batch)
        approval = self.approval(wid, key, kind, fresh=True)
        if not approval.exists:
            raise Unprocessable("尚无人工批准记录，不能导出正式交付件", code="APPROVAL_MISSING")
        if not approval.valid:
            raise Unprocessable("旧批准已失效，需重新批准后才能导出", code="APPROVAL_INVALID",
                                details={"problems": approval.problems})
        chosen = next((f for f in approval.files if f.ok and f.path == req.path), None)
        if chosen is None and not req.path:
            chosen = next((f for f in approval.files if f.ok and f.role == "md"), None)
        if chosen is None:
            raise Unprocessable("所选稿件不在批准记录内，或指纹与批准时不一致", code="APPROVAL_FILE_MISMATCH",
                                details={"path": req.path})
        self._require_no_drafts(wid, units)
        # 批准指纹有效只说明「批准时登记的文件没被动过」，不代表此刻门禁没有 FAIL：批准文件
        # 集合之外的检查项（交付前形式检查、Step4 结构自检）可以随后才失败。生成正式件前
        # 按当前磁盘重跑一遍门禁，任何阻断项都拒绝出件（WBS 4.4）。
        current = self.run_gate(wid, key, kind, actor=actor, use_cache=False)
        blocking = self._blocking(current)
        if blocking:
            raise Unprocessable("当前发布门禁存在 FAIL，不能生成正式交付件；请重新检查并处理阻断项",
                                code="RELEASE_GATE_FAILED",
                                details={"report": current.model_dump(), "count": len(blocking)})
        if (not current.approval or not current.approval.valid
                or current.approval.approval_sha256 != approval.approval_sha256):
            raise Unprocessable("批准已变化或失效，需重新批准后才能导出", code="APPROVAL_INVALID",
                                details={"problems": current.approval.problems if current.approval else []})
        # 目录名带「-正式交付」后缀即视为正式件：通用下载接口据此在每次下载时复核批准。
        out_dir = self.settings.exports_dir / _safe(Path(batch.path).name) / f"{now().strftime('%Y%m%d-%H%M%S-%f')}{FORMAL_DIR_SUFFIX}"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = re.sub(r"[^0-9]", "", approval.date[:10])
        docx = out_dir / f"{_safe(key)}-正式交付稿-{stamp}.docx"
        res = self._tool("md2docx", [chosen.path, str(docx)], batch, writable=True, timeout=300)
        if not res.ok or not docx.is_file():
            raise Unprocessable(f"正式 Word 转换失败（exit={res.returncode}）：{(res.stderr or res.stdout)[-400:].strip()}",
                                code="EXPORT_CONVERT_FAILED")
        try:
            verify = self.gateway.bridge("verify_docx", {"docx_path": str(docx), "md_path": chosen.path}, timeout=120)
        except WorkbenchError as exc:
            verify = {"ok": False, "problems": [exc.message]}
        if not verify.get("ok"):
            docx.unlink(missing_ok=True)
            raise Unprocessable("导出的 Word 与源稿正文核对不一致，已撤回该文件", code="EXPORT_VERIFY_FAILED",
                                details={"problems": verify.get("problems") or []})
        latest = self.approval(wid, key, kind, fresh=True)
        if not latest.valid or latest.approval_sha256 != approval.approval_sha256:
            docx.unlink(missing_ok=True)
            raise Unprocessable("转换期间批准记录或源稿已变化，已撤回该文件", code="APPROVAL_INVALID")
        digest = sha256_file(docx)
        manifest = {
            "schema": "workbench-formal-delivery/1",
            "generated_at": now_iso(),
            "generated_by": actor,
            "source": {"path": chosen.path, "sha256": chosen.sha256},
            "docx": {"name": docx.name, "sha256": digest, "bytes": docx.stat().st_size},
            "approval": {"path": approval.approval_path, "sha256": approval.approval_sha256,
                         "approver": approval.approver, "basis": approval.basis, "date": approval.date,
                         "files": [f.model_dump() for f in approval.files]},
            "format": {"latin": "Times New Roman", "cjk": "宋体", "size_pt": 12, "line_spacing": 1.5},
            "verification": {"ok": True, "paragraphs": verify.get("paragraphs"),
                             "expected": verify.get("expected")},
        }
        manifest_path = out_dir / (docx.name + ".manifest.json")
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        files = [
            {"kind": "formal_docx", "name": docx.name, "path": str(docx), "sha256": digest,
             "bytes": str(docx.stat().st_size)},
            {"kind": "delivery_manifest", "name": manifest_path.name, "path": str(manifest_path),
             "sha256": sha256_file(manifest_path), "bytes": str(manifest_path.stat().st_size)},
        ]
        self.repo.append_audit(action="release.export", actor=actor, wid=wid, unit_id=key,
                               detail={"kind": kind, "file": docx.name, "source": chosen.path,
                                       "approval_sha256": approval.approval_sha256,
                                       "docx_sha256": digest, "paragraphs": verify.get("paragraphs")})
        return ReleaseExportResult(files=files, approval_sha256=approval.approval_sha256,
                                   export_dir=str(out_dir), created_at=now_iso(),
                                   verification={"ok": True, "paragraphs": verify.get("paragraphs") or 0,
                                                 "expected": verify.get("expected") or 0,
                                                 "problems": []})

    def _require_no_drafts(self, wid: str, units: list[UnitRef]) -> None:
        pending = [row for unit in units for row in self.repo.list_drafts(wid, unit.unit_id, status="active")]
        if pending:
            raise Unprocessable("该范围存在未落稿的修改，请先核定落稿再批准或导出", code="UNCOMMITTED_DRAFTS",
                                details={"blocks": sorted({f"{r['unit_id']}:{r['block_id']}" for r in pending})[:50]})

    # ---- 正式件下载复核 ----
    def formal_delivery_record(self, path: Path) -> dict | None:
        """path 若是本服务生成的正式交付件，返回它所在目录的交付清单；不是则返回 None。

        正式交付件只出现在 export() 建的「<时间戳>-正式交付」目录里。目录名对得上却找不到
        可读的交付清单时抛错：宁可拒绝下载，也不把来历不明的文件当正式件放行。
        """
        if not path.parent.name.endswith(FORMAL_DIR_SUFFIX):
            return None
        if path.name.endswith(".manifest.json"):
            record = path
        else:
            records = sorted(path.parent.glob("*.manifest.json"))
            record = records[0] if len(records) == 1 else None
        try:
            data = json.loads(record.read_text(encoding="utf-8")) if record else None
        except (OSError, ValueError):
            data = None
        if not isinstance(data, dict) or data.get("schema") != FORMAL_SCHEMA:
            raise Unprocessable("正式交付件缺少可读的交付清单，无法核对批准，已拒绝下载",
                                code="DELIVERY_RECORD_MISSING", details={"path": str(path)})
        return data

    def ensure_formal_download(self, path: Path, record: dict) -> None:
        """下载正式件前复核（WBS 4.5「批准失效即阻断下载」）。

        生成时核对过批准不够：正式 Word 生成之后源稿仍可能被改动，旧链接不能继续交付
        旧 Word。所以每次下载都确认两件事——
          ① 文件仍是导出时的那一份（指纹与交付清单一致）；
          ② 它关联的批准记录此刻仍然有效，且就是导出时绑定的那一份。
        """
        docx = record.get("docx") or {}
        docx_path = path.parent / str(docx.get("name") or "")
        if not docx_path.is_file() or sha256_file(docx_path) != str(docx.get("sha256") or ""):
            raise Conflict("正式交付件在导出后被改动，已拒绝下载", code="DELIVERY_FILE_CHANGED",
                           details={"path": str(docx_path)})
        bound = record.get("approval") or {}
        approval_path = Path(str(bound.get("path") or ""))
        if not bound.get("path"):
            raise Conflict("正式交付件没有登记关联的批准，无法核对，已拒绝下载",
                           code="APPROVAL_INVALID", details={"path": str(docx_path)})
        # 发布批准.json 位于 <批次>/<发布目标>/ 下，据此找回批次与发布目标。
        batch = next((ref for ref in self.workspaces.scanner.scan()
                      if approval_path.parent.parent.resolve() == ref.path.resolve()), None)
        target = next((t for t in self.targets(batch.id).targets
                       if t.key == approval_path.parent.name), None) if batch else None
        if target is None:
            raise Conflict("找不到该正式件所属的批次或发布目标，无法核对批准，已拒绝下载",
                           code="APPROVAL_INVALID", details={"path": str(docx_path)})
        status = self.approval(batch.id, target.key, target.kind, fresh=True)
        if not status.valid or status.approval_sha256 != str(bound.get("sha256") or ""):
            raise Conflict("该正式件关联的批准已失效，不能下载；请重新检查门禁、批准并重新导出",
                           code="APPROVAL_INVALID", details={"problems": status.problems})


def scope_arg_of(kind: str, key: str) -> str:
    return f"--volume={key}" if kind == "volume" else f"--unit={key}"


def delivery_scope_args(kind: str, key: str, units: list[UnitRef]) -> list[str]:
    """delivery_format_check.py 必传 --volume，可选 --chapter，不接受 --unit。"""
    if kind == "volume":
        return [f"--volume={key}"]
    volume = next((u.volume for u in units if u.volume), "")
    if not volume:
        return [f"--volume={key}"]
    return [f"--volume={volume}", f"--chapter={key}"]


def _last_line(stdout: str, prefix: str = "") -> str:
    lines = [ln.strip() for ln in (stdout or "").splitlines() if ln.strip()]
    if prefix:
        lines = [ln for ln in lines if ln.startswith(prefix)]
    return lines[-1] if lines else ""


def _safe(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]+", "-", name).strip() or "unit"


_service: ReleaseService | None = None


def get_release_service() -> ReleaseService:
    global _service
    if _service is None:
        _service = ReleaseService()
    return _service
