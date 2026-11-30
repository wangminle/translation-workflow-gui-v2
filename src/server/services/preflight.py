"""落稿七项写前硬门禁（Preflight Gate）。任何一项不过即拒写盘。"""
from __future__ import annotations

from pathlib import Path

from ..db import Repository, get_database
from ..domain.errors import NotFound
from ..domain.models import (
    CommitRequest, PreflightCheck, PreflightReport, UnitWorkspace,
)
from ..domain.state import RESOLVED_ACTIONS
from ..gateway.runner import EngineGateway, get_gateway
from ..util import now_iso, sha256_file, sha256_text
from .qc import QCService, get_qc_service
from .workspaces import WorkspaceService, get_workspace_service

REDLINE_ACTIONS = RESOLVED_ACTIONS


class PreflightService:
    def __init__(self, workspaces: WorkspaceService | None = None,
                 repo: Repository | None = None, gateway: EngineGateway | None = None,
                 qc: QCService | None = None):
        self.workspaces = workspaces or get_workspace_service()
        self.repo = repo or Repository(get_database())
        self.gateway = gateway or get_gateway()
        self.qc = qc or get_qc_service()

    def effective_texts(self, ws: UnitWorkspace) -> dict[str, str]:
        drafts = {row["block_id"]: row["text"]
                  for row in self.repo.list_drafts(ws.workspace_id, ws.unit_id, status="active")}
        return {block.id: drafts.get(block.id, block.en) for block in ws.blocks}

    def _events_path(self, ref) -> Path | None:
        """台账事件流位置：测试端点用批次内 .ledger，生产用书目台账目录。"""
        slug = ref.book_slug or ""
        if not slug:
            return None
        isolated = Path(ref.batch_path) / ".ledger"
        if isolated.exists():
            return isolated / f"{slug}.events.jsonl"
        book = self.gateway.book(slug) or {}
        ledger_dir = str(book.get("ledger_dir") or "")
        if not ledger_dir:
            return None
        return Path(ledger_dir) / f"{slug}.events.jsonl"

    def run(self, wid: str, req: CommitRequest, *, exclude_job_id: str = "",
            workspace: UnitWorkspace | None = None) -> PreflightReport:
        ws = workspace or self.workspaces.unit(wid, req.unit_id)
        texts = self.effective_texts(ws)
        ref = self.workspaces.find_unit(wid, req.unit_id)
        checks: list[PreflightCheck] = []
        gaps: list[str] = []
        warnings: list[str] = []

        # 1. 环境与容器绑定
        detail: dict = {}
        try:
            root, mode = self.gateway.validate_output_root(ref.batch_path)
            ok = True
            message = f"输出根合法（{mode}）：{root}"
            if mode == "test":
                ledger_dir = Path(root) / ".ledger"
                detail["ledger_dir"] = str(ledger_dir)
                try:
                    ledger_dir.resolve().relative_to(root.resolve())
                    detail["ledger_isolated"] = True
                except ValueError:
                    detail["ledger_isolated"] = False
                if not detail["ledger_isolated"]:
                    ok, message = False, "测试批次必须绑定批次内隔离台账"
        except Exception as exc:  # noqa: BLE001
            ok, message = False, str(exc)
        checks.append(PreflightCheck(key="env_container", label="环境与容器绑定", ok=ok,
                                     message=message, details=detail))

        # 2. 只读归档保护
        archive = ref.readonly or self.gateway.is_archive(Path(ref.batch_path))
        checks.append(PreflightCheck(key="archive", label="只读归档保护", ok=not archive,
                                     message="归档批次只读" if archive else "批次可写"))

        # 3. 100% 确认覆盖率（标题块同样必须确认）
        confirmations = {row["block_id"]: row for row in
                         self.repo.active_confirmations(wid, req.unit_id)}
        parks = {row["block_id"] for row in self.repo.list_parks(wid, req.unit_id)}
        pending_alignment = sorted(block.id for block in ws.blocks if block.align_status == "pending")
        missing: list[str] = []
        for block in ws.blocks:
            conf = confirmations.get(block.id)
            if not conf or conf.get("fingerprint") != sha256_text(texts[block.id]):
                missing.append(block.id)
            elif block.parked or block.id in parks:
                missing.append(block.id)
            elif any(c["kind"] == "objection" and c["status"] == "open"
                     for c in self.repo.list_comments(wid, req.unit_id, block.id)):
                missing.append(block.id)
        redlines = [
            op for block in ws.blocks for op in block.opinions
            if op.severity == "redline" and (op.decision is None or op.decision.action not in REDLINE_ACTIONS)
        ]
        guards = [
            op for block in ws.blocks for op in block.opinions
            if op.apply_result == "guard_rejected"
            and (op.decision is None or op.decision.action not in REDLINE_ACTIONS)
        ]
        gaps = sorted(set(missing).union(pending_alignment))
        coverage_ok = not gaps and not redlines and not guards
        checks.append(PreflightCheck(
            key="coverage", label="100% 确认覆盖率", ok=coverage_ok,
            message=("全部 %d 块已人工确认" % len(ws.blocks)) if coverage_ok
            else f"缺口：{len(missing)} 块确认不满足，句级对齐待核验 {len(pending_alignment)} 块，"
                 f"红线未决 {len(redlines)}，被拦补丁未决 {len(guards)}",
            details={"gaps": gaps[:200], "pending_alignment": pending_alignment,
                     "redlines": len(redlines), "guards": len(guards)},
        ))

        # 4. 质检门禁：零错误级；警告须逐条知悉
        error_blocks: list[dict] = []
        warn_labels: set[str] = set()
        for block in ws.blocks:
            qc = self.qc.check(texts[block.id], cn=block.cn, block_id=block.id)
            if qc.error_count:
                error_blocks.append({"block_id": block.id,
                                     "codes": sorted({f.code for f in qc.findings
                                                      if f.level == "error"})})
            for finding in qc.findings:
                if finding.level == "warn":
                    warn_labels.add(f"{finding.code}:{block.id}")
        ack = set(req.acknowledged_warnings or [])
        unacked = sorted(label for label in warn_labels if label not in ack)
        qc_ok = not error_blocks and not unacked
        warnings = unacked
        checks.append(PreflightCheck(
            key="qc", label="质检门禁", ok=qc_ok,
            message=("零错误级告警，警告均已知悉" if qc_ok else
                     f"错误级问题 {len(error_blocks)} 块；未勾选知悉的警告 {len(unacked)} 条"),
            details={"error_blocks": error_blocks[:100], "unacknowledged": unacked[:200]},
        ))

        # 5. 基底指纹未变（Step4 文件、证书、上游 Step3、源漂移与台账尾部）
        file_sha = sha256_file(ws.step4_path) if Path(ws.step4_path).exists() else ""
        contract_map = {c.key: c.ok for c in ws.contract}
        required_contract = ("cert_source", "cert_file", "cert_ids",
                             "cert_upstream", "source_drift")
        contract_ok = (bool(ws.cert_sha256)
                       and contract_map.get("cert", True)
                       and all(contract_map.get(key, True) for key in required_contract))
        ledger_ok = True
        ledger_detail: dict = {"ledger_events_sha256": ws.ledger_events_sha256}
        if ws.ledger_events_sha256:
            events_path = self._events_path(ref)
            actual_events = (sha256_file(events_path)
                             if events_path and events_path.exists() else "")
            ledger_ok = bool(actual_events) and actual_events == ws.ledger_events_sha256
            ledger_detail.update({
                "events_path": str(events_path) if events_path else "",
                "events_sha256": actual_events,
            })
        unchanged = bool(ws.step4_sha256) and file_sha == ws.step4_sha256
        base_ok = contract_ok and unchanged and ledger_ok
        checks.append(PreflightCheck(
            key="base_fingerprint", label="基底指纹未变", ok=base_ok,
            message=("Step3/Step4/证书/台账尾部指纹一致" if base_ok else
                     ("Step4 在装配后被外部改动，须重新载入" if not unchanged else
                      ("台账在装配后变化，须重新载入" if not ledger_ok else
                       "证书、上游 Step3 或源漂移校验不通过"))),
            details={"step4_sha256": file_sha, "cert_step4_sha256": ws.step4_sha256,
                     "ledger": ledger_detail,
                     "contract": [c.model_dump() for c in ws.contract]},
        ))

        # 6. 流水线空闲与租约（工作台锁与 CLI 不共享，必须读流水线台账租约）
        running = [j for j in self.repo.list_jobs(wid, limit=50)
                   if j["unit_id"] == req.unit_id and j["status"] in {"queued", "running"}
                   and j["kind"] in {"commit", "refresh"} and j["id"] != exclude_job_id]
        upstream = Path(ws.step3_path) if ws.step3_path else None
        upstream_newer = bool(upstream and upstream.exists()
                              and Path(ws.step4_path).exists()
                              and upstream.stat().st_mtime > Path(ws.step4_path).stat().st_mtime)
        lease_error = ""
        lease: dict = {}
        try:
            lease = self.gateway.bridge("lease", {
                "book": ref.book_slug, "output_root": str(ref.batch_path),
                "volume": ref.volume, "unit": ref.unit, "candidate": ref.candidate,
                "mode": ref.batch_kind, "batch_date": ref.date,
            }, timeout=30)
        except Exception as exc:  # noqa: BLE001
            lease_error = f"无法读取流水线租约：{exc}"
        if lease.get("error"):
            lease_error = str(lease["error"])
        lease_active = bool(lease.get("active"))
        idle_ok = not running and not upstream_newer and not lease_active and not lease_error
        checks.append(PreflightCheck(
            key="pipeline_idle", label="流水线空闲与租约", ok=idle_ok,
            message=("无并发写进程" if idle_ok else
                     (lease_error or
                      ("外部流水线持有该单元租约" if lease_active else
                       ("存在进行中的落稿作业" if running else
                        "上游 Step3 晚于 Step4，流水线可能正在写入")))),
            details={"running_jobs": [j["id"] for j in running],
                     "upstream_newer": upstream_newer,
                     "lease": lease, "lease_error": lease_error},
        ))

        # 7. 无重复落稿作业
        duplicate = bool(running)
        checks.append(PreflightCheck(
            key="no_duplicate_job", label="无重复落稿作业", ok=not duplicate,
            message="无重复作业" if not duplicate else "同一单元已有落稿作业在队列/执行中",
            details={"jobs": [j["id"] for j in running]},
        ))

        return PreflightReport(
            workspace_id=wid, unit_id=req.unit_id,
            ok=all(c.ok for c in checks if c.blocking), checks=checks,
            confirmed=len(ws.blocks) - len(missing), total=len(ws.blocks),
            gaps=gaps, warnings=warnings, generated_at=now_iso(),
        )


_service: PreflightService | None = None


def get_preflight_service() -> PreflightService:
    global _service
    if _service is None:
        _service = PreflightService()
    return _service
