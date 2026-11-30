"""落稿作业链：七步状态机、SSE 进度流、失败回滚与重试刷新。"""
from __future__ import annotations

import json
import queue
import threading
import time
from pathlib import Path

from ..config import Settings, get_settings
from ..db import Repository, get_database
from ..domain.errors import (
    Conflict, DiskArtifactConflict, NotFound, Unprocessable, WorkbenchError,
)
from ..domain.models import CommitRequest, Job, JobStep
from ..gateway.runner import EngineGateway, get_gateway
from ..util import atomic_write_text, now, now_iso, sha256_file, sha256_text
from .preflight import PreflightService, get_preflight_service
from .production_gate import get_production_gate
from .step4_writer import Step4Plan, Step4Writer
from .workspaces import WorkspaceService, get_workspace_service

COMMIT_STEPS = [
    ("preflight", "写前七项预检"),
    ("lock", "获取单元互斥锁"),
    ("plan", "计算最小改动与备份计划"),
    ("backup", "备份 Step4 与证书"),
    ("write", "写入 Step4 正文"),
    ("prepare", "生成核定清单"),
    ("manifest", "回填真人确认"),
    ("apply", "应用逐段核定证据"),
    ("refresh", "离线刷新合订件"),
    ("verify", "复核证书与出品格式"),
    ("finalize", "归档草稿并审计"),
]

REFRESH_STEPS = [
    ("refresh", "重试离线刷新"),
    ("verify", "复核证书与出品格式"),
]


class JobService:
    def __init__(self, *, repo: Repository | None = None, gateway: EngineGateway | None = None,
                 workspaces: WorkspaceService | None = None,
                 preflight: PreflightService | None = None,
                 settings: Settings | None = None):
        self.repo = repo or Repository(get_database())
        self.gateway = gateway or get_gateway()
        self.workspaces = workspaces or get_workspace_service()
        self.preflight = preflight or get_preflight_service()
        self.settings = settings or get_settings()
        self.writer = Step4Writer(self.gateway)
        self._queue: queue.Queue[str] = queue.Queue()
        self._worker: threading.Thread | None = None
        self._lock = threading.Lock()

    # ---------------- 提交 ----------------
    def _ensure_worker(self) -> None:
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._loop, name="commit-worker", daemon=True)
                self._worker.start()

    def recover_on_startup(self) -> int:
        return self.repo.mark_interrupted_jobs()

    def enqueue(self, job_id: str) -> None:
        """把已在 jobs 表登记的作业交给工作线程（供 AI 提案等其它服务复用同一条队列与 SSE）。"""
        self._queue.put(job_id)
        self._ensure_worker()

    def submit_commit(self, wid: str, req: CommitRequest, actor: str) -> Job:
        # 提交前先抓「编辑期间外部 CLI 改了同一章」的 409，避免把冲突当成普通预检失败
        current = self.workspaces.unit(wid, req.unit_id)
        # WBS 3.8：生产批次落稿先过闸门；预检/草稿快照等读操作不受影响。
        get_production_gate().ensure_allowed(current.batch_root, actor)
        drafts = self.repo.list_drafts(wid, req.unit_id, status="active")
        # 先固定提交快照，再跑预检；预检期间任何草稿变化都会让持锁复核失败。
        texts = self.preflight.effective_texts(current)
        stale = next((row for row in drafts
                      if row.get("base_output_version")
                      and (current.block(row["block_id"]) or current.blocks[0]).output_version
                      != row["base_output_version"]), None)
        actual = sha256_file(current.step4_path) if Path(current.step4_path).exists() else ""
        if stale or (current.step4_sha256 and actual != current.step4_sha256):
            block = current.block(stale["block_id"]) if stale else current.blocks[0]
            draft_text = stale["text"] if stale else block.en
            raise DiskArtifactConflict(
                "磁盘 Step4 或证书在草稿基线之后变化，必须显式合并后再落稿",
                details={
                    "code": "DISK_ARTIFACT_CONFLICT",
                    "message": "磁盘 Step4 已变化，工作台拒绝覆盖",
                    "base": {"rev": int(stale["rev"]) if stale else 0,
                             "text": draft_text, "sha256": sha256_text(draft_text),
                             "updated_at": stale.get("updated_at", "") if stale else ""},
                    "disk": {"rev": 0, "text": block.en, "sha256": actual,
                             "updated_at": ""},
                    "draft": {"rev": int(stale["rev"]) if stale else 0, "text": draft_text,
                              "sha256": sha256_text(draft_text), "updated_at": ""},
                    "block_id": block.id, "unit_id": req.unit_id,
                },
            )
        report = self.preflight.run(wid, req)
        if not report.ok:
            raise Unprocessable("写前预检未通过，拒绝写盘", code="PREFLIGHT_FAILED",
                                details={"checks": [c.model_dump() for c in report.checks],
                                         "gaps": report.gaps})
        ref = self.workspaces.find_unit(wid, req.unit_id)
        cert_path = Path(str(current.step4_path) + ".alignment.json")
        params = {
            "unit_id": req.unit_id, "volume": ref.volume, "unit": ref.unit,
            # 平铺书目的章节同样位于 OUTPUT_ROOT/<卷>/<章> 下：只要解析出卷名，
            # manual_revision 就必须收 --volume/--chapter，不能再按 book.mode 降级。
            "candidate": ref.candidate, "volume_mode": bool(ref.volume),
            "book_slug": ref.book_slug, "batch_root": str(ref.batch_path),
            "mode": ref.batch_kind, "batch_date": ref.date,
            "reviewer": req.reviewer, "basis": req.basis,
            "acknowledged_warnings": req.acknowledged_warnings,
            "force_refresh": req.force_refresh,
            "draft_revisions": {row["block_id"]: int(row["rev"]) for row in drafts},
            "texts_sha256": {block_id: sha256_text(text)
                             for block_id, text in texts.items()},
            "step4_sha256": actual,
            "cert_sha256": (sha256_file(cert_path) if cert_path.exists() else ""),
            "ledger_events_sha256": current.ledger_events_sha256,
            "preflight": report.model_dump(),
        }
        steps = [{"key": key, "label": label, "status":
                  ("ok" if key == "preflight" else "pending")}
                 for key, label in COMMIT_STEPS]
        job = self.repo.create_job(wid=wid, unit_id=req.unit_id, kind="commit",
                                   params=params, steps=steps, actor=actor)
        # 快照正文放作业目录：既保证写盘内容与提交预检一致，又避免 SSE/作业列表
        # 每次状态变化都重复传输整章文本。
        snapshot_path = self.settings.runtime_dir / "jobs" / job["id"] / "texts.json"
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            atomic_write_text(snapshot_path, json.dumps(texts, ensure_ascii=False) + "\n")
        except Exception as exc:  # noqa: BLE001
            self.repo.update_job(job["id"], status="failed",
                                 error=f"落稿快照写入失败：{exc}",
                                 finished_at=now_iso())
            raise
        params["texts_path"] = str(snapshot_path)
        self.repo.update_job(job["id"], params=params)
        self.repo.append_audit(action="commit.submit", actor=actor, wid=wid,
                               unit_id=req.unit_id, detail={"job": job["id"]})
        self._queue.put(job["id"])
        self._ensure_worker()
        return Job(**job)

    def rollback(self, job_id: str, actor: str) -> Job:
        """把「已写入、尚未 apply」的 Step4 与证书回滚到落稿前。

        只有当磁盘仍是本作业写入的那一版、且 apply 尚未开始时才允许：
        一旦人工核定证据已写入证书（apply 开始/完成），或文件被人工/外部改过，
        回滚会擦掉已批准的稿子，必须拒绝。
        """
        import shutil

        job = self.repo.get_job(job_id)
        if not job:
            raise NotFound(f"作业不存在：{job_id}", code="JOB_NOT_FOUND")
        if job["kind"] != "commit" or job["status"] not in {"failed", "interrupted"}:
            raise Unprocessable("只有失败/中断的落稿作业才能回滚", code="JOB_NOT_ROLLBACKABLE")
        result = dict(job.get("result") or {})
        if result.get("rolled_back"):
            return Job(**job)
        if result.get("apply_started") or result.get("apply_done"):
            raise Unprocessable(
                "apply 已开始：人工核定证据已写入证书，不能再用备份覆盖",
                code="ROLLBACK_AFTER_APPLY")
        backup = str(result.get("backup") or "")
        step4 = Path(str(result.get("step4") or ""))
        written = str(result.get("written_sha256") or "")
        if not backup or not Path(backup).exists() or not step4:
            raise Unprocessable("该作业没有可用的 Step4 备份，无法自动回滚",
                                code="BACKUP_MISSING")
        if not written:
            raise Unprocessable("该作业没有记录写入指纹，无法确认当前文件是否仍属于它",
                                code="ROLLBACK_FINGERPRINT_MISSING")
        params = dict(job.get("params") or {})
        # WBS 3.8：回滚同样会写生产 Step4/证书，必须与落稿使用同一把闸门。
        get_production_gate().ensure_allowed(params.get("batch_root"), actor)
        lock_key = ((params.get("volume") or params.get("unit") or job["unit_id"])
                    if params.get("volume_mode", True) else
                    (params.get("unit") or job["unit_id"]))
        lock = None
        if params.get("batch_root"):
            lock = self.gateway.lock_for(params.get("book_slug", ""),
                                         str(params["batch_root"]), str(lock_key))
            if not lock.acquire(blocking=False):
                raise Conflict("同一单元正在落稿/刷新，不能回滚",
                               code="ROLLBACK_LOCKED")
        try:
            if not step4.exists() or sha256_file(step4) != written:
                raise Conflict(
                    "Step4 已被人工或外部改动，不再属于该作业，拒绝覆盖",
                    code="ROLLBACK_DISK_CHANGED",
                    details={"step4": str(step4), "expected": written,
                             "actual": sha256_file(step4) if step4.exists() else ""})
            written_cert = str(result.get("written_cert_sha256") or "")
            cert = Path(str(result.get("cert") or (str(step4) + ".alignment.json")))
            if written_cert and cert.exists() and sha256_file(cert) != written_cert:
                raise Conflict(
                    "证书已被人工或外部改动，不再属于该作业，拒绝覆盖",
                    code="ROLLBACK_DISK_CHANGED",
                    details={"cert": str(cert), "expected": written_cert,
                             "actual": sha256_file(cert)})
            shutil.copy2(backup, step4)
            cert_backup = str(result.get("cert_backup") or "")
            if cert_backup and Path(cert_backup).exists():
                shutil.copy2(cert_backup, cert)
            result["rolled_back"] = True
            self.repo.update_job(job_id, result=result,
                                 error=(job.get("error") or "") + "；已回滚到落稿前")
            self.repo.append_audit(action="commit.rollback", actor=actor,
                                   wid=job["workspace_id"], unit_id=job["unit_id"],
                                   detail={"job": job_id, "backup": backup,
                                           "written_sha256": written})
        finally:
            if lock is not None:
                lock.release()
        return self.get(job_id)

    def retry_refresh(self, job_id: str, actor: str) -> Job:
        previous = self.repo.get_job(job_id)
        if not previous:
            raise NotFound(f"作业不存在：{job_id}", code="JOB_NOT_FOUND")
        if previous["status"] not in {"failed", "interrupted"}:
            raise Unprocessable("只有失败/中断的作业才能重试刷新", code="JOB_NOT_RETRYABLE")
        if not previous["result"].get("needs_refresh"):
            raise Unprocessable("该作业未进入可安全重试刷新状态，须先核查失败原因",
                                code="REFRESH_NOT_SAFE")
        params = dict(previous["params"])
        # WBS 3.8：重试刷新会重写合订件，生产批次必须重新过闸。
        get_production_gate().ensure_allowed(params.get("batch_root"), actor)
        steps = [{"key": key, "label": label, "status": "pending"} for key, label in REFRESH_STEPS]
        job = self.repo.create_job(wid=previous["workspace_id"],
                                   unit_id=previous["unit_id"], kind="refresh",
                                   params={**params, "parent_job": job_id, "force_refresh": True,
                                           "step4": str(previous["result"].get("step4") or "")},
                                   steps=steps, actor=actor)
        self.repo.append_audit(action="commit.retry_refresh", actor=actor,
                               wid=previous["workspace_id"], unit_id=previous["unit_id"],
                               detail={"job": job["id"], "parent": job_id})
        self._queue.put(job["id"])
        self._ensure_worker()
        return Job(**job)

    # ---------------- 执行 ----------------
    def _loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                job = self.repo.get_job(job_id)
                if job and job["status"] == "queued":
                    if job["kind"] == "refresh":
                        self._run_refresh(job)
                    elif job["kind"] == "ai_proposal":
                        # AI 提案与落稿共用一条串行队列：同一时刻不会既有模型作业又有写盘作业。
                        from .ai import get_ai_service

                        get_ai_service().run_job(job)
                    else:
                        self._run_commit(job)
            except Exception as exc:  # noqa: BLE001
                self.repo.update_job(job_id, status="failed", error=f"作业线程异常：{exc}",
                                     finished_at=now_iso())
                # AI 提案与作业同生同灭：线程异常退出时，提案不能继续挂着占用这一段。
                if job and job.get("kind") == "ai_proposal":
                    from .ai import ORPHAN_PROPOSAL_ERROR

                    self.repo.fail_proposal_for_job(job_id, ORPHAN_PROPOSAL_ERROR)
            finally:
                self._queue.task_done()

    def _gate_open(self, job: dict, steps: list[dict]) -> bool:
        """WBS 3.8 生产写入闸门；关闭时把作业标为失败并返回 False（此时尚未改动任何生产数据）。"""
        try:
            get_production_gate().ensure_allowed((job.get("params") or {}).get("batch_root"),
                                                 job.get("actor", ""))
            return True
        except WorkbenchError as exc:
            self._fail(job["id"], steps, "preflight", f"生产写入闸门拒绝执行：{exc.message}",
                       result={"rolled_back": False, "needs_recheck": True})
            return False

    def _set_step(self, job_id: str, steps: list[dict], key: str, status: str,
                  detail: str = "", log: str = "") -> list[dict]:
        for step in steps:
            if step["key"] == key:
                step["status"] = status
                step["detail"] = detail or step.get("detail", "")
                if log:
                    step["log_tail"] = (step.get("log_tail", "") + "\n" + log)[-4000:]
                if status == "running":
                    step["started_at"] = now_iso()
                elif status in {"ok", "failed", "skipped", "interrupted"}:
                    step["finished_at"] = now_iso()
        self.repo.update_job(job_id, steps=steps)
        return steps

    def _fail(self, job_id: str, steps: list[dict], key: str, message: str,
              *, result: dict | None = None) -> None:
        self._set_step(job_id, steps, key, "failed", detail=message)
        # 保留此前已落进 result 的备份/写入指纹，否则回滚入口会丢失证据。
        previous = (self.repo.get_job(job_id) or {}).get("result") or {}
        merged = {**previous, **(result or {})}
        self.repo.update_job(job_id, status="failed", error=message, steps=steps,
                             result=merged, finished_at=now_iso())

    @staticmethod
    def _short_arg(value) -> str:
        """审计里的参数摘要：绝对路径只保留末两级，便于阅读又能定位文件。"""
        text = str(value)
        if text.startswith("/") and len(text) > 48:
            parts = Path(text).parts
            return "…/" + "/".join(parts[-2:]) if len(parts) > 2 else text
        return text

    def _audited_manual(self, job: dict, step: str, action: str, *, step4, cert, **kwargs):
        """执行白名单流水线命令并留审计：脚本、参数摘要、退出码与前后文件指纹。

        命令行里只有白名单脚本与路径，不含任何环境变量取值；细节再经 append_audit 脱敏。
        """
        def fingerprints() -> dict:
            out = {}
            for label, path in (("step4", step4), ("cert", cert)):
                if path and Path(path).is_file():
                    out[label] = sha256_file(path)
            return out

        before = fingerprints()
        try:
            result = self.gateway.run_manual(action, **kwargs)
        except Exception as exc:  # noqa: BLE001
            self.repo.append_audit(
                action="job.command", actor=job["actor"], wid=job["workspace_id"],
                unit_id=job["unit_id"], result="failed",
                detail={"job": job["id"], "step": step, "script": action,
                        "error": f"{type(exc).__name__}〔{getattr(exc, 'code', '')}〕: {exc}"})
            raise
        after = fingerprints()
        argv = list(getattr(result, "argv", []) or [])
        self.repo.append_audit(
            action="job.command", actor=job["actor"], wid=job["workspace_id"],
            unit_id=job["unit_id"], result="ok" if result.ok else "failed",
            detail={
                "job": job["id"], "step": step,
                "script": Path(argv[1]).name if len(argv) > 1 else action,
                "args": [self._short_arg(a) for a in argv[2:]],
                "returncode": result.returncode, "ok": result.ok,
                "duration_ms": round(float(result.duration_ms or 0), 1),
                "sha256_before": before, "sha256_after": after,
                "changed": sorted(k for k in after if after.get(k) != before.get(k)),
            })
        return result

    def _run_commit(self, job: dict) -> None:
        job_id = job["id"]
        params = job["params"]
        steps = list(job["steps"])
        wid, unit_id = job["workspace_id"], job["unit_id"]
        self.repo.update_job(job_id, status="running", started_at=now_iso())
        workspace = None
        texts: dict[str, str] = {}
        plan: Step4Plan | None = None
        lock_key = (params.get("volume") or params["unit"]) if params.get("volume_mode", True) else params["unit"]
        lock = self.gateway.lock_for(params.get("book_slug", ""), params["batch_root"],
                                     lock_key)
        got_lock = False
        apply_started = False

        # lock
        self._set_step(job_id, steps, "lock", "running")
        if not lock.acquire(blocking=False):
            self._fail(job_id, steps, "lock", "同一单元已有落稿作业在执行")
            return
        got_lock = True
        self._set_step(job_id, steps, "lock", "ok", detail="互斥锁已获取")
        try:
            workspace = self.workspaces.unit(wid, unit_id, use_cache=False)
            expected_ledger = str(params.get("ledger_events_sha256") or "")
            if expected_ledger and workspace.ledger_events_sha256 != expected_ledger:
                raise Conflict("提交后台账事件流已变化，作业拒绝使用旧基底",
                               code="COMMIT_SNAPSHOT_CHANGED")
            actual = sha256_file(workspace.step4_path)
            if not workspace.step4_sha256 or actual != workspace.step4_sha256:
                raise DiskArtifactConflict("持锁后复核发现 Step4 与证书指纹不一致")
            expected_step4 = str(params.get("step4_sha256") or "")
            if expected_step4 and actual != expected_step4:
                raise DiskArtifactConflict(
                    "提交后 Step4 已被外部改动，作业拒绝写入提交前的草稿",
                    code="COMMIT_SNAPSHOT_CHANGED",
                    details={"block_id": workspace.blocks[0].id if workspace.blocks else "",
                             "unit_id": unit_id})
            expected_candidate = str(params.get("candidate") or "")
            if expected_candidate != (workspace.candidate or ""):
                raise Conflict("提交后候选已变化，作业拒绝写入旧候选的草稿",
                               code="COMMIT_SNAPSHOT_CHANGED")
            for row in self.repo.list_drafts(wid, unit_id, status="active"):
                block = workspace.block(row["block_id"])
                if block and row.get("base_output_version") and row["base_output_version"] != block.output_version:
                    raise DiskArtifactConflict("持锁后复核发现草稿基线已过期",
                                               details={"block_id": block.id})
            current_texts = self.preflight.effective_texts(workspace)
            expected_texts = dict(params.get("texts_sha256") or {})
            changed = sorted(block_id for block_id, digest in expected_texts.items()
                             if sha256_text(current_texts.get(block_id, "")) != digest)
            if changed:
                raise Conflict(
                    "提交后草稿或确认依据已变化，作业拒绝写入未经预检的文本；请重新预检",
                    code="COMMIT_SNAPSHOT_CHANGED",
                    details={"block_ids": changed[:50]})
            # 写盘一律使用提交时的快照正文；即使预检后草稿又被改动，
            # 也不会把未预检的新文本写进批次。
            snapshot_path = str(params.get("texts_path") or "")
            snapshot_texts: dict[str, str] = {}
            if snapshot_path:
                path = Path(snapshot_path)
                if not path.is_file():
                    raise Unprocessable("落稿快照正文已丢失，拒绝写入",
                                        code="COMMIT_SNAPSHOT_MISSING")
                snapshot_texts = {str(key): str(value) for key, value in
                                  json.loads(path.read_text(encoding="utf-8")).items()}
            texts = snapshot_texts or current_texts
            # 持锁复核完整预检：租约、红线、确认覆盖率、基底指纹都以执行为准。
            from ..domain.models import CommitRequest as _CommitRequest

            recheck = self.preflight.run(wid, _CommitRequest(
                unit_id=unit_id, basis=params.get("basis", ""),
                reviewer=params.get("reviewer", ""),
                acknowledged_warnings=list(params.get("acknowledged_warnings") or []),
                force_refresh=bool(params.get("force_refresh")),
            ), exclude_job_id=job_id, workspace=workspace)
            if not recheck.ok:
                failed = [c for c in recheck.checks if c.blocking and not c.ok]
                self._fail(
                    job_id, steps, "preflight",
                    "持锁复核预检未通过：" + "；".join(f"{c.label}：{c.message}" for c in failed),
                    result={"rolled_back": False, "needs_recheck": True,
                            "preflight": recheck.model_dump()})
                return
            # WBS 3.8：持锁后、任何写盘前先验一次闸门；已锁定时不必再白跑最长 300 秒的整卷校验。
            if not self._gate_open(job, steps):
                return
            # plan
            self._set_step(job_id, steps, "plan", "running")
            try:
                plan = self.writer.plan(workspace, texts)
            except Exception as exc:  # noqa: BLE001
                self._fail(job_id, steps, "plan", f"改动计划失败：{exc}")
                return
            self._set_step(job_id, steps, "plan", "ok",
                           detail=f"改动 {len(plan.changed)} 段，未改 {plan.unchanged} 段")

            # 整卷刷新会校验同卷其它章节。apply 之后再发现别章无效会留下
            # 「已写正文、刷新失败」的半成品；因此在任何写盘前先做只读预校验。
            need_refresh = bool(plan.changed) or bool(params.get("force_refresh"))
            if need_refresh:
                validation = self.gateway.bridge("validate_refresh", {
                    "book": params.get("book_slug", ""),
                    "output_root": params["batch_root"],
                    "volume": params.get("volume", ""),
                    "unit": params.get("unit", unit_id),
                    "candidate": params.get("candidate", ""),
                    "mode": params.get("mode", ""),
                    "batch_date": params.get("batch_date", ""),
                }, timeout=300)
                problems = list(validation.get("problems") or [])
                if problems:
                    self._fail(
                        job_id, steps, "preflight",
                        "整卷刷新前校验失败（未写盘）：" + "；".join(problems[:5]),
                        result={"rolled_back": False, "needs_recheck": True,
                                "refresh_problems": problems[:50]})
                    return

            # WBS 3.8：上面的只读校验最长可达 300 秒，其间解锁可能到期或被操作人重新上锁。
            # 下一步创建生产备份是本作业第一处改动生产数据的动作，必须在它之前再验一次闸门。
            if not self._gate_open(job, steps):
                return

            # backup
            self._set_step(job_id, steps, "backup", "running")
            plan = self.writer.backup(plan, Path(params["batch_root"]))
            self.repo.update_job(job_id, result={
                "backup": str(plan.backup_file) if plan.backup_file else "",
                "cert_backup": str(plan.backup_cert) if plan.backup_cert else "",
                "step4": str(plan.step4_path),
                "cert": str(plan.step4_path) + ".alignment.json",
                "apply_started": False,
                "apply_done": False,
            })
            self._set_step(job_id, steps, "backup", "ok", detail=str(plan.backup_file))

            # write
            self._set_step(job_id, steps, "write", "running")
            self.writer.write(plan)
            cert_after_write = Path(str(plan.step4_path) + ".alignment.json")
            written_result = dict(self.repo.get_job(job_id).get("result") or {})
            written_result.update({
                "written_sha256": sha256_file(plan.step4_path),
                "written_cert_sha256": (sha256_file(cert_after_write)
                                        if cert_after_write.exists() else ""),
            })
            self.repo.update_job(job_id, result=written_result)
            self._set_step(job_id, steps, "write", "ok", detail=f"已原子写入 {plan.step4_path}")

            job_dir = self.settings.runtime_dir / "jobs" / job_id
            job_dir.mkdir(parents=True, exist_ok=True)
            manifest_path = job_dir / "manifest.json"

            # prepare
            self._set_step(job_id, steps, "prepare", "running")
            prep = self._audited_manual(
                job, "prepare", "prepare", step4=plan.step4_path,
                cert=Path(str(plan.step4_path) + ".alignment.json"),
                book_slug=params["book_slug"], volume=params["volume"],
                unit=params["unit"], candidate=params.get("candidate", ""),
                output_root=Path(params["batch_root"]),
                mode=self.gateway.validate_output_root(params["batch_root"])[1],
                manifest=manifest_path, volume_mode=bool(params.get("volume_mode", True)),
            )
            if not prep.ok or not manifest_path.exists():
                self.writer.restore(plan)
                self._fail(job_id, steps, "prepare",
                           f"prepare 失败（exit={prep.returncode}）：{(prep.stderr or prep.stdout)[-600:]}",
                           result={"rolled_back": True})
                return
            self._set_step(job_id, steps, "prepare", "ok", log=prep.stdout[-1000:])

            # manifest
            self._set_step(job_id, steps, "manifest", "running")
            filled, gaps = self._fill_manifest(wid, unit_id, workspace, texts, manifest_path,
                                               params.get("reviewer") or job["actor"],
                                               params.get("basis", ""))
            if gaps:
                self.writer.restore(plan)
                self._fail(job_id, steps, "manifest",
                           f"确认覆盖率不足：{len(gaps)} 段未确认或指纹不匹配",
                           result={"gaps": gaps, "rolled_back": True})
                return
            self._set_step(job_id, steps, "manifest", "ok",
                           detail=f"已回填 {filled} 段真实确认")

            # apply
            self._set_step(job_id, steps, "apply", "running")
            apply_started = True
            apply_result = dict(self.repo.get_job(job_id).get("result") or {})
            apply_result["apply_started"] = True
            self.repo.update_job(job_id, result=apply_result)
            applied = self._audited_manual(
                job, "apply", "apply", step4=plan.step4_path,
                cert=Path(str(plan.step4_path) + ".alignment.json"),
                book_slug=params["book_slug"], volume=params["volume"],
                unit=params["unit"], candidate=params.get("candidate", ""),
                output_root=Path(params["batch_root"]),
                mode=self.gateway.validate_output_root(params["batch_root"])[1],
                manifest=manifest_path, volume_mode=bool(params.get("volume_mode", True)),
            )
            if not applied.ok:
                self.writer.restore(plan)
                self._fail(job_id, steps, "apply",
                           f"apply 失败（exit={applied.returncode}）：{(applied.stderr or applied.stdout)[-600:]}",
                           result={"rolled_back": True, "apply_started": False,
                                   "apply_done": False, "written_sha256": ""})
                return
            self._set_step(job_id, steps, "apply", "ok", log=applied.stdout[-1000:])
            applied_result = dict(self.repo.get_job(job_id).get("result") or {})
            applied_result["apply_done"] = True
            self.repo.update_job(job_id, result=applied_result)

            # refresh（无正文改动且未强制时跳过整卷重刷）
            if not need_refresh:
                self._set_step(job_id, steps, "refresh", "skipped",
                               detail="无正文改动，跳过整卷刷新")
                refreshed = None
            else:
                self._set_step(job_id, steps, "refresh", "running")
                refreshed = self._audited_manual(
                    job, "refresh", "refresh", step4=plan.step4_path, cert=None,
                    book_slug=params["book_slug"], volume=params["volume"],
                    unit=params["unit"], candidate=params.get("candidate", ""),
                    output_root=Path(params["batch_root"]),
                    mode=self.gateway.validate_output_root(params["batch_root"])[1],
                    volume_mode=bool(params.get("volume_mode", True)),
                )
            if refreshed is not None and not refreshed.ok:
                self._set_step(job_id, steps, "refresh", "failed",
                               detail="refresh 非事务：人工裁决稿已保存，可单独重试刷新",
                               log=(refreshed.stderr or refreshed.stdout)[-1500:])
                self.repo.update_job(
                    job_id, status="failed", steps=steps, finished_at=now_iso(),
                    error="离线刷新失败：人工裁决证据已保存，请重试刷新",
                    result={"needs_refresh": True, "rolled_back": False,
                            "step4": str(plan.step4_path)},
                )
                self.repo.append_audit(action="commit.refresh_failed", actor=job["actor"],
                                       wid=wid, unit_id=unit_id, detail={"job": job_id})
                return
            if refreshed is not None:
                self._set_step(job_id, steps, "refresh", "ok", log=refreshed.stdout[-1000:])

            # verify
            self._set_step(job_id, steps, "verify", "running")
            verify = self._verify(workspace)
            if not verify["ok"]:
                self._fail(job_id, steps, "verify", verify["message"],
                           result={"needs_refresh": True, "step4": str(plan.step4_path)})
                return
            self._set_step(job_id, steps, "verify", "ok", detail=verify["message"])

            # finalize
            self._set_step(job_id, steps, "finalize", "running")
            archived = self.repo.mark_unit_committed(
                wid, unit_id,
                expected_revisions={key: int(value) for key, value in
                                    (params.get("draft_revisions") or {}).items()},
            )
            self.repo.append_audit(action="commit.done", actor=job["actor"], wid=wid,
                                   unit_id=unit_id,
                                   detail={"job": job_id, "changed": plan.changed,
                                           "archived_drafts": archived,
                                           "cert": verify.get("cert_sha256", "")})
            self._set_step(job_id, steps, "finalize", "ok",
                           detail=f"归档 {archived} 份草稿")
            self.repo.update_job(
                job_id, status="succeeded", steps=steps, finished_at=now_iso(),
                result={"changed_blocks": plan.changed, "unchanged": plan.unchanged,
                        "backup": str(plan.backup_file), "refreshed": refreshed is not None,
                        "cert_sha256": verify.get("cert_sha256", ""),
                        "needs_refresh": False},
            )
        except Exception as exc:  # noqa: BLE001
            rolled_back = False
            if not apply_started and plan is not None and plan.backup_file:
                try:
                    self.writer.restore(plan)
                    rolled_back = True
                except Exception:  # noqa: BLE001
                    pass
            current_step = next((step["key"] for step in steps if step["status"] == "running"), "")
            needs_refresh = apply_started and current_step in {"refresh", "verify", "finalize"}
            failed_result = {"rolled_back": rolled_back,
                             "needs_refresh": needs_refresh,
                             "needs_review": apply_started and not needs_refresh,
                             "apply_started": apply_started,
                             "step4": str(plan.step4_path) if plan else ""}
            if rolled_back:
                failed_result.update({"apply_started": False, "written_sha256": ""})
            self.repo.update_job(job_id, status="failed", steps=steps,
                                 error=f"未预期失败：{exc}", finished_at=now_iso(),
                                 result=failed_result)
        finally:
            if got_lock:
                lock.release()

    def _fill_manifest(self, wid: str, unit_id: str, workspace, texts: dict[str, str],
                       path: Path, reviewer: str, basis: str) -> tuple[int, list[str]]:
        data = json.loads(path.read_text(encoding="utf-8"))
        confirmations = {row["block_id"]: row for row in
                         self.repo.active_confirmations(wid, unit_id)}
        body_blocks = [b for b in workspace.blocks if b.kind != "title"]
        paragraphs = data.get("paragraphs") or []
        if len(paragraphs) != len(body_blocks):
            raise Unprocessable("核定清单段数与工作区不一致，拒绝截断式回填",
                                code="MANIFEST_COUNT_MISMATCH")
        gaps: list[str] = []
        filled = 0
        for block, paragraph in zip(body_blocks, paragraphs):
            conf = confirmations.get(block.id)
            objections = [c for c in self.repo.list_comments(wid, unit_id, block.id)
                          if c["kind"] == "objection" and c["status"] == "open"]
            if block.parked or objections:
                gaps.append(block.id)
                paragraph["confirmed"] = False
                continue
            if not conf or conf.get("fingerprint") != sha256_text(texts[block.id]):
                gaps.append(block.id)
                paragraph["confirmed"] = False
                continue
            paragraph["confirmed"] = True
            # 必须与写入器落盘的规范化文本一致（去 u 标签 + strip），
            # 否则 manual_revision apply 会用文件正文重建清单并逐字段比对失败。
            from .step4_writer import strip_u

            paragraph["en"] = strip_u(texts[block.id])[0].strip()
            filled += 1
        title_block = next((b for b in workspace.blocks if b.kind == "title"), None)
        title_conf = confirmations.get(title_block.id) if title_block else None
        data["title_confirmed"] = bool(
            title_conf and title_conf.get("fingerprint") == sha256_text(texts[title_block.id])
        )
        if not data["title_confirmed"] and title_block:
            gaps.append(title_block.id)
        data["reviewer"] = reviewer or "local-reviewer"
        auto = (f"网页工作台核定：{filled}/{len(body_blocks)} 段由人显式确认，"
                f"正文指纹逐段匹配。")
        data["basis"] = (basis.strip() + "；" + auto) if basis.strip() else auto
        atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        return filled, gaps

    def _verify(self, workspace) -> dict:
        step4 = Path(workspace.step4_path)
        cert_path = Path(str(step4) + ".alignment.json")
        if not cert_path.exists():
            return {"ok": False, "message": "apply 后未找到证书"}
        try:
            cert = json.loads(cert_path.read_text(encoding="utf-8"))
        except ValueError:
            return {"ok": False, "message": "证书不是合法 JSON"}
        file_sha = sha256_file(step4)
        if cert.get("file_sha256") != file_sha:
            return {"ok": False, "message": "证书 file_sha256 与 Step4 不一致"}
        if not cert.get("human_review") and not cert.get("basis"):
            return {"ok": False, "message": "证书未记录人工核定证据"}
        return {"ok": True, "message": f"证书复核通过（{file_sha[:12]}）",
                "cert_sha256": sha256_file(cert_path)}

    def _run_refresh(self, job: dict) -> None:
        job_id, params = job["id"], job["params"]
        steps = list(job["steps"])
        self.repo.update_job(job_id, status="running", started_at=now_iso())
        lock_key = (params.get("volume") or params["unit"]) if params.get("volume_mode", True) else params["unit"]
        lock = self.gateway.lock_for(params.get("book_slug", ""), params["batch_root"], lock_key)
        got_lock = lock.acquire(blocking=False)
        if not got_lock:
            self._fail(job_id, steps, "refresh", "同一卷已有落稿或刷新作业在执行",
                       result={"needs_refresh": True, "rolled_back": False,
                               "step4": str(params.get("step4") or "")})
            return
        try:
            try:
                get_production_gate().ensure_allowed(params.get("batch_root"), job["actor"])
            except WorkbenchError as exc:
                self._fail(job_id, steps, "refresh",
                           f"生产写入闸门拒绝刷新：{exc.message}",
                           result={"needs_refresh": True, "rolled_back": False,
                                   "step4": str(params.get("step4") or "")})
                return
            self._set_step(job_id, steps, "refresh", "running")
            result = self._audited_manual(
                job, "refresh", "refresh", step4=params.get("step4") or None, cert=None,
                book_slug=params["book_slug"], volume=params["volume"],
                unit=params["unit"], candidate=params.get("candidate", ""),
                output_root=Path(params["batch_root"]),
                mode=self.gateway.validate_output_root(params["batch_root"])[1],
                volume_mode=bool(params.get("volume_mode", True)),
            )
            if not result.ok:
                self._fail(job_id, steps, "refresh",
                           f"刷新失败（exit={result.returncode}）：{(result.stderr or result.stdout)[-600:]}",
                           result={"needs_refresh": True, "rolled_back": False,
                                   "step4": str(params.get("step4") or "")})
                return
            self._set_step(job_id, steps, "refresh", "ok", log=result.stdout[-1000:])
            self._set_step(job_id, steps, "verify", "running")
            workspace = self.workspaces.unit(job["workspace_id"], job["unit_id"], use_cache=False)
            verify = self._verify(workspace)
            if not verify["ok"]:
                self._fail(job_id, steps, "verify", verify["message"],
                           result={"needs_refresh": True, "rolled_back": False,
                                   "step4": str(params.get("step4") or "")})
                return
            self._set_step(job_id, steps, "verify", "ok", detail=verify["message"])
            archived = self.repo.mark_unit_committed(
                job["workspace_id"], job["unit_id"],
                expected_revisions={key: int(value) for key, value in
                                    (params.get("draft_revisions") or {}).items()},
            )
            self.repo.update_job(job_id, status="succeeded", steps=steps,
                                 finished_at=now_iso(),
                                 result={"refreshed": True, "archived_drafts": archived})
        except Exception as exc:  # noqa: BLE001
            self.repo.update_job(job_id, status="failed", steps=steps,
                                 error=str(exc), finished_at=now_iso(),
                                 result={"needs_refresh": True, "rolled_back": False,
                                         "step4": str(params.get("step4") or "")})
        finally:
            lock.release()

    # ---------------- 查询与 SSE ----------------
    def get(self, job_id: str) -> Job:
        job = self.repo.get_job(job_id)
        if not job:
            raise NotFound(f"作业不存在：{job_id}", code="JOB_NOT_FOUND")
        return Job(**job)

    def list(self, wid: str | None = None, limit: int = 50) -> list[Job]:
        return [Job(**row) for row in self.repo.list_jobs(wid, limit)]

    def snapshot(self, job_id: str) -> dict:
        return self.get(job_id).model_dump()

    def stream(self, job_id: str, *, last_event: int = 0, timeout: float = 600):
        """SSE：始终发送完整快照，客户端按 Last-Event-ID 断线续传。"""
        started = time.time()
        emitted = max(0, int(last_event))
        last_payload = None
        while True:
            job = self.repo.get_job(job_id)
            if not job:
                yield "event: job_error\ndata: {\"code\":\"JOB_NOT_FOUND\"}\n\n"
                return
            payload = json.dumps({"job": job}, ensure_ascii=False)
            if payload != last_payload:
                emitted += 1
                last_payload = payload
                yield f"id: {emitted}\nevent: job\ndata: {payload}\n\n"
            if job["status"] in {"succeeded", "failed", "interrupted"}:
                yield f"id: {emitted}\nevent: done\ndata: {payload}\n\n"
                return
            if time.time() - started > timeout:
                yield "event: timeout\ndata: {}\n\n"
                return
            time.sleep(0.4)

    async def stream_async(self, job_id: str, *, last_event: int = 0, timeout: float = 600):
        import asyncio

        started = time.monotonic()
        emitted = max(0, int(last_event))
        last_payload = None
        while True:
            job = self.repo.get_job(job_id)
            if not job:
                yield "event: job_error\ndata: {\"code\":\"JOB_NOT_FOUND\"}\n\n"
                return
            payload = json.dumps({"job": job}, ensure_ascii=False)
            if payload != last_payload:
                emitted += 1
                last_payload = payload
                yield f"id: {emitted}\nevent: job\ndata: {payload}\n\n"
            if job["status"] in {"succeeded", "failed", "interrupted"}:
                yield f"id: {emitted}\nevent: done\ndata: {payload}\n\n"
                return
            if time.monotonic() - started > timeout:
                yield "event: timeout\ndata: {}\n\n"
                return
            await asyncio.sleep(0.4)


_service: JobService | None = None


def get_job_service() -> JobService:
    global _service
    if _service is None:
        _service = JobService()
        _service.recover_on_startup()
    return _service
