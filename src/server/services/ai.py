"""AI 定点补译提案、端点防呆与句组重对齐（WBS 4.1 / 4.2 / 4.3）。

纪律：
  * 人先标问题，AI 才给提案：没有人工标记（或被拦补丁 / 对齐待核验）的段落拿不到入口；
  * 默认锁死测试端点与隔离台账；切正式端点要管理员开关 + 手输确认短语 + 理由，全程审计；
  * AI 结果只进提案表，永不直写草稿；采纳时走 put_draft 的乐观锁；
  * 作业绑定发起时的 (lease_generation, base_output_version, draft_rev)；运行期间人工改过字，
    迟到结果转入「待处理结果区」，不覆盖当前稿（不变量 I-08）。
"""
from __future__ import annotations

import shutil
import time
from datetime import datetime
from pathlib import Path

from ..config import Settings, TEST_CONTAINER, get_settings
from ..db import Repository, get_database
from ..domain.errors import EngineReadOnly, Forbidden, NotFound, Unprocessable, WorkbenchError
from ..domain.models import (
    AdoptProposalRequest, AiProposal, AlignmentConfirmRequest, AlignmentOverride,
    BlockMark, BlockMarkRequest, EndpointStatus, EndpointUnlockRequest, ProposalRequest,
)
from ..gateway.runner import EngineGateway, get_gateway
from ..util import TZ, now, now_iso, sha256_sentences, sha256_text, short_id
from .editing import EditingService, get_editing_service
from .workspaces import WorkspaceService, get_workspace_service

PROPOSAL_STEPS = [
    ("queue", "排队"),
    ("model", "调用端点"),
    ("validate", "校验结果并比对基线"),
    ("done", "待人工处置"),
]
CONFIRM_PHRASE = "解锁正式端点"
MAX_UNLOCK_MINUTES = 240
RERUN_TIMEOUT = 1800
# 作业没能返回结果（服务重启、工作线程异常退出）时写给关联提案的说明。
ORPHAN_PROPOSAL_ERROR = "关联作业已结束且未返回结果，请重新发起"


def validate_groups(groups: list[dict], cn_count: int, en_count: int) -> list[dict]:
    """句组必须是两侧句子的完整划分：每个句子恰好属于一组，组内编号升序。"""
    seen_cn: list[int] = []
    seen_en: list[int] = []
    clean: list[dict] = []
    for group in groups:
        cn_ids = sorted({int(i) for i in group.get("cn_ids") or []})
        en_ids = sorted({int(i) for i in group.get("en_ids") or []})
        if not cn_ids or not en_ids:
            raise Unprocessable("每个句组至少要有一个中文句和一个英文句", code="GROUP_EMPTY")
        for value in cn_ids:
            if not 1 <= value <= cn_count:
                raise Unprocessable(f"中文句编号越界：S{value:02d}", code="GROUP_OUT_OF_RANGE")
        for value in en_ids:
            if not 1 <= value <= en_count:
                raise Unprocessable(f"英文句编号越界：E{value}", code="GROUP_OUT_OF_RANGE")
        seen_cn.extend(cn_ids)
        seen_en.extend(en_ids)
        clean.append({"cn_ids": cn_ids, "en_ids": en_ids})
    if sorted(seen_cn) != list(range(1, cn_count + 1)) or len(seen_cn) != cn_count:
        raise Unprocessable("中文句没有被完整且不重复地分组", code="GROUP_COVERAGE")
    if sorted(seen_en) != list(range(1, en_count + 1)) or len(seen_en) != en_count:
        raise Unprocessable("英文句没有被完整且不重复地分组", code="GROUP_COVERAGE")
    return clean


class AiService:
    def __init__(self, workspaces: WorkspaceService | None = None, editing: EditingService | None = None,
                 repo: Repository | None = None, gateway: EngineGateway | None = None,
                 settings: Settings | None = None):
        self.workspaces = workspaces or get_workspace_service()
        self.editing = editing or get_editing_service()
        self.repo = repo or Repository(get_database())
        self.gateway = gateway or get_gateway()
        self.settings = settings or get_settings()
        self._unlock: dict | None = None

    @property
    def suggest_cache_dir(self) -> Path:
        return self.settings.runtime_dir / "ai" / "alignment-cache"

    def _jobs(self):
        from .jobs import get_job_service

        return get_job_service()

    @staticmethod
    def _require_writable(ws) -> None:
        if ws.readonly:
            raise EngineReadOnly("当前批次或引擎为只读，禁止触发 AI 作业", code="BATCH_READONLY")

    # ---------------- 4.1 人工标记 ----------------
    def list_marks(self, wid: str, unit_id: str) -> list[BlockMark]:
        return [BlockMark(**row) for row in self.repo.list_block_marks(wid, unit_id)]

    def set_mark(self, wid: str, unit_id: str, req: BlockMarkRequest, actor: str) -> BlockMark:
        ws = self.workspaces.unit(wid, unit_id)
        self._require_writable(ws)
        if not ws.block(req.block_id):
            raise NotFound(f"块不存在：{req.block_id}", code="BLOCK_NOT_FOUND")
        row = self.repo.set_block_mark(wid=wid, unit_id=unit_id, block_id=req.block_id,
                                      kind=req.kind, note=req.note, actor=actor)
        self.repo.append_audit(action="mark.set", actor=actor, wid=wid, unit_id=unit_id,
                               block_id=req.block_id, detail={"kind": req.kind, "note": req.note[:200]})
        return BlockMark(**row)

    def clear_mark(self, wid: str, unit_id: str, block_id: str, actor: str) -> dict:
        ws = self.workspaces.unit(wid, unit_id)
        self._require_writable(ws)
        before = self.repo.list_block_marks(wid, unit_id)
        self.repo.clear_block_mark(wid, unit_id, block_id)
        removed = any(row["block_id"] == block_id for row in before)
        if removed:
            self.repo.append_audit(action="mark.clear", actor=actor, wid=wid, unit_id=unit_id,
                                   block_id=block_id)
        return {"block_id": block_id, "removed": removed}

    # ---------------- 4.2 端点硬防呆 ----------------
    def endpoint_status(self) -> EndpointStatus:
        unlock = self._unlock
        active = bool(unlock and unlock["until"] > time.time())
        return EndpointStatus(
            production_unlocked=active,
            unlocked_by=str(unlock["by"]) if active else "",
            unlocked_reason=str(unlock["reason"]) if active else "",
            unlocked_until=(datetime.fromtimestamp(unlock["until"], TZ).isoformat() if active else ""),
            confirm_phrase=CONFIRM_PHRASE,
        )

    def unlock(self, req: EndpointUnlockRequest, actor: str) -> EndpointStatus:
        if not self.settings.ai_production_endpoint:
            raise Forbidden("管理员未开启正式端点开关（ai_production_endpoint=false），不能解锁",
                            code="ENDPOINT_ADMIN_LOCKED")
        if req.confirm_phrase.strip() != CONFIRM_PHRASE:
            raise Unprocessable("确认短语不正确，正式端点保持锁定", code="PHRASE_MISMATCH")
        if not req.reason.strip():
            raise Unprocessable("解锁正式端点必须填写理由", code="REASON_REQUIRED")
        minutes = max(1, min(int(req.unlock_minutes or 30), MAX_UNLOCK_MINUTES))
        self._unlock = {"by": actor, "reason": req.reason.strip(),
                        "until": time.time() + minutes * 60}
        status = self.endpoint_status()
        self.repo.append_audit(action="endpoint.unlock", actor=actor,
                               detail={"until": status.unlocked_until, "minutes": minutes,
                                       "reason": req.reason.strip()})
        return status

    def lock(self, actor: str) -> EndpointStatus:
        was_unlocked = bool(self._unlock)
        self._unlock = None
        if was_unlocked:
            self.repo.append_audit(action="endpoint.lock", actor=actor)
        return self.endpoint_status()

    def _profile_for(self, endpoint: str) -> str:
        """端点名 → 流水线 profile。每次调用都重新读解锁有效期与管理员开关，不缓存结论。"""
        if endpoint == "production":
            if not self.endpoint_status().production_unlocked:
                raise Forbidden("正式端点默认锁定：需管理员开关、手输确认短语并填写理由后才能使用",
                                code="ENDPOINT_LOCKED")
            if not self.settings.ai_production_endpoint:
                raise Forbidden("管理员已关闭正式端点开关（ai_production_endpoint=false）",
                                code="ENDPOINT_ADMIN_LOCKED")
            return "translation"
        if endpoint != "test":
            raise Unprocessable(f"未知端点：{endpoint}", code="ENDPOINT_UNKNOWN")
        return "test"

    # ---------------- 基线绑定 ----------------
    def _lease_payload(self, ws) -> dict:
        return {"book": ws.book_slug, "output_root": ws.batch_root, "volume": ws.volume,
                "unit": ws.name, "candidate": ws.candidate,
                "mode": ws.batch_kind if ws.batch_kind in {"test", "production"} else "production",
                "batch_date": ""}

    def _baseline(self, ws, block) -> tuple[int, str, int, str]:
        """返回 (草稿 rev, 生效文本指纹, 台账租约代次, 生效文本)。"""
        draft = self.repo.get_draft(ws.workspace_id, ws.unit_id, block.id)
        text = str(draft["text"]) if draft else block.en
        generation = 0
        try:
            lease = self.gateway.bridge("lease", self._lease_payload(ws), timeout=30) or {}
            generation = int(((lease.get("lease") or {}).get("gen")) or 0)
        except WorkbenchError:
            generation = 0  # 读不到台账（旧轨无台账）时按 0 处理
        return (int(draft["rev"]) if draft else 0), sha256_text(text), generation, text

    def _still_current(self, proposal: dict, block) -> bool:
        """当前生效稿是否仍是提案发起时绑定的那一版。

        三个条件必须同时成立：草稿 rev、块的基底版本、生效正文指纹。只看 rev 会漏掉
        「草稿归档后 rev 归零」与「磁盘正文变了而版本号没变」两种情况。
        """
        draft = self.repo.get_draft(proposal["workspace_id"], proposal["unit_id"], block.id)
        return self._bound_to(proposal, block, draft)

    @staticmethod
    def _bound_to(proposal: dict, block, draft: dict | None) -> bool:
        text = str(draft["text"]) if draft else block.en
        rev = int(draft["rev"]) if draft else 0
        return (rev == int(proposal["base_rev"])
                and block.output_version == proposal["base_output_version"]
                and sha256_text(text) == proposal["base_draft_sha256"])

    def _project(self, proposal: dict, ws=None) -> AiProposal:
        current = True
        if ws is not None:
            block = ws.block(proposal["block_id"])
            current = bool(block) and self._still_current(proposal, block)
        return AiProposal(**{**proposal, "still_current": current})

    def _job_active(self, proposal: dict) -> bool:
        """提案关联的作业是否仍在排队或执行。

        还没登记 job_id 的提案处在入队途中，按在跑处理；作业记录不存在或已结束才算结束。
        """
        if not proposal.get("job_id"):
            return True
        job = self.repo.get_job(str(proposal["job_id"]))
        return bool(job) and job["status"] in {"queued", "running"}

    def _settle_orphans(self, wid: str, unit_id: str, block_id: str) -> None:
        """结束「作业已终止、提案仍挂着」的孤儿提案，避免同一段永远 PROPOSAL_BUSY。"""
        for row in self.repo.list_proposals(wid, unit_id, block_id=block_id):
            if row["status"] in {"queued", "running"} and not self._job_active(row):
                self.repo.update_proposal(row["id"], status="failed", error=ORPHAN_PROPOSAL_ERROR)

    # ---------------- 4.1 提案作业 ----------------
    def list_proposals(self, wid: str, unit_id: str, block_id: str | None = None) -> list[AiProposal]:
        # 先查库再决定是否装配整章：绝大多数章节没有待处置提案，避免前端打开/轮询白跑一次全章装配。
        self.workspaces.find_unit(wid, unit_id)
        rows = self.repo.list_proposals(wid, unit_id, block_id=block_id)
        if not rows:
            return []
        ws = self.workspaces.unit(wid, unit_id)
        return [self._project(row, ws) for row in rows]

    def request(self, wid: str, unit_id: str, req: ProposalRequest, actor: str) -> AiProposal:
        ws = self.workspaces.unit(wid, unit_id)
        self._require_writable(ws)
        block = ws.block(req.block_id)
        if not block:
            raise NotFound(f"块不存在：{req.block_id}", code="BLOCK_NOT_FOUND")
        if req.kind == "block_rerun" and req.endpoint == "production":
            raise Unprocessable("单块重跑只在独立测试输出根执行，必须使用测试端点",
                                code="RERUN_TEST_ONLY")
        profile = self._profile_for(req.endpoint)
        mark = next((row for row in self.repo.list_block_marks(wid, unit_id)
                     if row["block_id"] == block.id), None)
        guards = [op for op in block.opinions if op.apply_result == "guard_rejected"]
        if req.kind in {"gap_fill", "block_rerun"} and not mark:
            raise Unprocessable("请先人工标记这段的问题（漏译 / 错译 / 术语未落实），才会出现 AI 补译入口",
                                code="BLOCK_NOT_MARKED")
        if req.kind == "patch_retry" and not guards:
            raise Unprocessable("该段没有被拦补丁，不能做局部重试", code="NO_GUARD_PATCH")
        if req.kind == "align_suggest" and block.align_status != "pending":
            raise Unprocessable("该段句级对齐有效，无需重对齐", code="ALIGNMENT_NOT_PENDING")
        if req.kind == "gap_fill" and not (req.instruction.strip() or req.old_text.strip()):
            raise Unprocessable("请填写补译要求或需替换的原片段", code="INSTRUCTION_REQUIRED")
        if req.kind == "block_rerun" and ws.track != "ledger":
            raise Unprocessable("单块重跑依赖台账块 ID（--select ids=），只支持台账轨批次",
                                code="RERUN_NEEDS_LEDGER")
        if req.kind not in {"gap_fill", "block_rerun", "patch_retry", "align_suggest"}:
            raise Unprocessable(f"未知提案类型：{req.kind}", code="PROPOSAL_KIND_UNKNOWN")
        self._settle_orphans(wid, unit_id, block.id)
        pending = [row for row in self.repo.list_proposals(wid, unit_id, block_id=block.id)
                   if row["status"] in {"queued", "running"}]
        if pending:
            raise Unprocessable("该段已有一个 AI 作业在运行，请等待其返回", code="PROPOSAL_BUSY")

        rev, draft_sha, generation, _text = self._baseline(ws, block)
        pid = short_id("pr_")
        self.repo.create_proposal(
            pid=pid, wid=wid, unit_id=unit_id, block_id=block.id, kind=req.kind,
            endpoint="production" if profile == "translation" else "test",
            instruction=req.instruction, base_rev=rev, base_output_version=block.output_version,
            base_draft_sha256=draft_sha, lease_generation=generation, actor=actor)
        steps = [{"key": key, "label": label, "status": "pending"} for key, label in PROPOSAL_STEPS]
        job = self.repo.create_job(
            wid=wid, unit_id=unit_id, kind="ai_proposal",
            params={"proposal_id": pid, "block_id": block.id, "kind": req.kind,
                    "profile": profile, "instruction": req.instruction,
                    "old_text": req.old_text, "opinion_id": req.opinion_id},
            steps=steps, actor=actor)
        self.repo.update_proposal(pid, status="queued", job_id=job["id"])
        self.repo.append_audit(action="ai.proposal.request", actor=actor, wid=wid, unit_id=unit_id,
                               block_id=block.id,
                               detail={"proposal": pid, "job": job["id"], "kind": req.kind,
                                       "endpoint": "production" if profile == "translation" else "test",
                                       "base_rev": rev, "lease_generation": generation,
                                       "instruction": req.instruction[:300]})
        queued = self._project(self.repo.get_proposal(pid), ws)
        self._jobs().enqueue(job["id"])
        return queued

    def suggest_alignment(self, wid: str, unit_id: str, block_id: str, endpoint: str,
                          actor: str) -> AiProposal:
        return self.request(wid, unit_id, ProposalRequest(
            block_id=block_id, kind="align_suggest", endpoint=endpoint), actor)

    # ---- 作业执行（由 JobService 的工作线程调用，状态经 /jobs/{id}/stream 推送） ----
    def _step(self, job_id: str, steps: list[dict], key: str, status: str, detail: str = "") -> None:
        for step in steps:
            if step["key"] == key:
                step["status"] = status
                step["detail"] = detail or step.get("detail", "")
                if status == "running":
                    step["started_at"] = now_iso()
                elif status in {"ok", "failed", "skipped"}:
                    step["finished_at"] = now_iso()
        self.repo.update_job(job_id, steps=steps)

    def _fail(self, job_id: str, steps: list[dict], pid: str, key: str, message: str,
              code: str = "") -> None:
        self._step(job_id, steps, key, "failed", detail=message)
        self.repo.update_proposal(pid, status="failed", error=message)
        self.repo.update_job(job_id, status="failed", steps=steps, error=message,
                             finished_at=now_iso(), result={"proposal_id": pid, "code": code})

    def run_job(self, job: dict) -> None:
        job_id, params = job["id"], job["params"]
        steps = list(job["steps"])
        wid, unit_id, block_id = job["workspace_id"], job["unit_id"], params["block_id"]
        pid = str(params["proposal_id"])
        kind = str(params.get("kind") or "gap_fill")
        profile = str(params.get("profile") or "test")
        self.repo.update_job(job_id, status="running", started_at=now_iso())
        proposal = self.repo.get_proposal(pid)
        if not proposal or proposal["status"] not in {"queued", "running"}:
            self.repo.update_job(job_id, status="failed", steps=steps,
                                 error="提案不存在或已被处置", finished_at=now_iso())
            return
        self._step(job_id, steps, "queue", "ok")
        self._step(job_id, steps, "model", "running")
        self.repo.update_proposal(pid, status="running", job_id=job_id)
        try:
            ws = self.workspaces.unit(wid, unit_id)
            block = ws.block(block_id)
            if not block:
                raise WorkbenchError("块不存在", code="BLOCK_NOT_FOUND")
            draft = self.repo.get_draft(wid, unit_id, block_id)
            en = str(draft["text"]) if draft else block.en
            if profile == "translation":
                # WBS 4.2：入队时鉴权过的解锁可能已到期或被重新锁定。稿件真正发出前再验一次，
                # 锁定之后绝不把当前中英文送往正式端点。
                self._profile_for("production")
            if kind == "gap_fill":
                data = self.gateway.bridge("gap_fill", {
                    "profile": profile, "cn": block.cn, "en": en,
                    "instruction": str(params.get("instruction") or ""),
                    "old_text": str(params.get("old_text") or ""),
                }, timeout=600)
            elif kind == "patch_retry":
                guards = [op for op in block.opinions if op.apply_result == "guard_rejected"]
                opinion = next((op for op in guards if op.id == params.get("opinion_id")), guards[0])
                data = self.gateway.bridge("gap_fill", {
                    "profile": profile, "cn": block.cn, "en": en,
                    "instruction": str(params.get("instruction") or ""),
                    "old_text": str(params.get("old_text") or "") or opinion.problem_span,
                    "guard": {"before": opinion.before, "after": opinion.after,
                              "span": opinion.problem_span, "reason": opinion.note},
                }, timeout=600)
            elif kind == "align_suggest":
                # 建议必须针对「当前生效文本」：有草稿时按草稿切句，否则确认环节按草稿句数校验，
                # 建议的分组必然对不上（GROUP_COVERAGE）。无草稿时才退回磁盘 Step4 句列。
                en_sentences = self.workspaces._split_en(en) if draft else block.en_sentences
                data = self.gateway.bridge("align_suggest", {
                    "cn_sentences": block.cn_sentences, "en_sentences": en_sentences,
                    "cache_dir": str(self.suggest_cache_dir), "profile": profile,
                }, timeout=900)
            else:
                data = self._block_rerun(ws, block, pid, params, job_id)
        except WorkbenchError as exc:
            code = str(exc.code or "")
            message = exc.message
            if code in {"OLD_NOT_UNIQUE", "OLD_NOT_FOUND"}:
                message = f"已拒收：{message}"
            self._fail(job_id, steps, pid, "model", message, code)
            self.repo.append_audit(action="ai.proposal.result", actor=job["actor"], wid=wid,
                                   unit_id=unit_id, block_id=block_id,
                                   detail={"proposal": pid, "job": job_id, "ok": False, "code": code},
                                   result="rejected")
            return
        self._step(job_id, steps, "model", "ok",
                   detail=f"{data.get('model') or '规则'} · {data.get('source') or data.get('endpoint_name') or ''}")
        self._step(job_id, steps, "validate", "running")
        fresh = self.workspaces.unit(wid, unit_id, use_cache=False)
        fresh_block = fresh.block(block_id)
        rev_now, sha_now, generation_now, _ = self._baseline(fresh, fresh_block)
        stale = (rev_now != int(proposal["base_rev"])
                 or sha_now != proposal["base_draft_sha256"]
                 or fresh_block.output_version != proposal["base_output_version"]
                 or generation_now != int(proposal["lease_generation"]))
        status = "stale" if stale else "pending_review"
        result_text = str(data.get("preview") or data.get("text") or "")
        self.repo.update_proposal(pid, status=status, result_text=result_text, result_json=data)
        self.repo.append_audit(action="ai.proposal.result", actor=job["actor"], wid=wid,
                               unit_id=unit_id, block_id=block_id,
                               detail={"proposal": pid, "job": job_id, "ok": True, "stale": stale,
                                       "kind": kind, "endpoint": proposal["endpoint"],
                                       "model": data.get("model")},
                               result="stale" if stale else "pending_review")
        self._step(job_id, steps, "validate", "ok",
                   detail="基线已变，转入待处理结果区" if stale else "与发起时的基线一致")
        self._step(job_id, steps, "done", "ok")
        self.repo.update_job(job_id, status="succeeded", steps=steps, finished_at=now_iso(),
                             result={"proposal_id": pid, "stale": stale, "proposal_status": status})

    def _block_rerun(self, ws, block, pid: str, params: dict, job_id: str = "") -> dict:
        """台账轨单块重跑：把该章既有产物复制进独立测试输出根，再以 --test 重跑单块。

        run.py 在全新输出根上会在第 2 步因缺上游旁车失败，所以必须先暂存既有产物；
        产物只落在 6-测试和对比/ 下的临时目录，原批次零改动。
        """
        ref = self.workspaces.find_unit(ws.workspace_id, ws.unit_id)
        test_root = next((root for root in self.settings.output_roots if root.name == TEST_CONTAINER), None)
        if test_root is None:
            raise Unprocessable("未配置测试输出容器（6-测试和对比），不能做单块重跑", code="RERUN_NO_TEST_ROOT")
        date = ref.date or now().strftime("%Y%m%d")
        scratch = test_root / f"{date}-{ref.book_slug}-workbench-rerun-{pid[-8:]}"
        if scratch.exists():
            shutil.rmtree(scratch)
        unit_dst = (scratch / ref.volume / ref.unit) if ref.volume else (scratch / ref.unit)
        shutil.copytree(ref.step4_path.parent, unit_dst)
        json_src = Path(ws.batch_root) / "json"
        if json_src.is_dir():
            (scratch / "json").mkdir(parents=True, exist_ok=True)
            tags = [f"step4-review-{ref.volume}__{ref.unit}", f"step4-review-{ref.unit}"]
            for path in json_src.glob("step4-review-*.json"):
                if any(path.name.startswith(tag) for tag in tags if tag):
                    shutil.copy2(path, scratch / "json" / path.name)
        args = [f"--book={ref.book_slug}", ref.volume or ref.unit,
                f"--select=ids={block.id}", "--test", f"--output-root={scratch}", "--candidates=1"]
        started = time.time()
        result = self.gateway.run_tool("run", args, book_slug=ref.book_slug, output_root=scratch,
                                       mode="test", timeout=RERUN_TIMEOUT, writable=True)
        self.repo.append_audit(
            action="job.command", actor="workbench", wid=ws.workspace_id, unit_id=ws.unit_id,
            block_id=block.id, result="ok" if result.ok else "failed",
            detail={"job": job_id, "step": "block_rerun", "script": "run.py",
                    "args": [str(a) for a in args[1:]], "returncode": result.returncode,
                    "duration_ms": round(result.duration_ms, 1)})
        if not result.ok:
            raise WorkbenchError(
                f"单块重跑失败（exit={result.returncode}）：{(result.stderr or result.stdout)[-500:].strip()}",
                code="BLOCK_RERUN_FAILED", status_code=502)
        data = self.gateway.bridge("assemble", {
            "book": ref.book_slug, "output_root": str(scratch), "volume": ref.volume,
            "unit": ref.unit, "candidate": "", "mode": "test", "batch_date": date,
        }, timeout=300)
        new_block = next((b for b in data.get("blocks") or [] if b.get("id") == block.id), None)
        if not new_block:
            raise WorkbenchError("重跑结果里找不到该块", code="BLOCK_RERUN_FAILED", status_code=502)
        return {"text": str(new_block.get("en") or ""), "scratch_root": str(scratch),
                "opinions": len(new_block.get("opinions") or []),
                "elapsed_s": round(time.time() - started, 1)}

    # ---------------- 采纳 / 放弃 ----------------
    def adopt(self, wid: str, unit_id: str, pid: str, req: AdoptProposalRequest, actor: str) -> dict:
        from ..domain.models import DraftPutRequest

        ws = self.workspaces.unit(wid, unit_id)
        self._require_writable(ws)
        proposal = self.repo.get_proposal(pid)
        if not proposal or proposal["workspace_id"] != wid or proposal["unit_id"] != unit_id:
            raise NotFound(f"提案不存在：{pid}", code="PROPOSAL_NOT_FOUND")
        if proposal["status"] not in {"pending_review", "stale"}:
            raise Unprocessable("只有待处置的提案才能采纳", code="PROPOSAL_NOT_ADOPTABLE")
        block = ws.block(proposal["block_id"])
        if not block:
            raise NotFound(f"块不存在：{proposal['block_id']}", code="BLOCK_NOT_FOUND")
        draft = self.repo.get_draft(wid, unit_id, block.id)
        base_text = str(draft["text"]) if draft else block.en
        data = proposal.get("result_json") or {}
        if req.edited_text is not None:
            new_text = req.edited_text
        else:
            # 不带人工合并文本的采纳，只对「仍绑定在发起时基线上的提案」开放。存储的 stale
            # 只是作业返回那一刻的判断：AI 先完成、人工随后改了同一段，状态不会自己变，
            # 而前端提交的是当前草稿版本，乐观锁会放行旧结果。所以这里必须按提案绑定的
            # 基线（rev、基底版本、正文指纹）重新校验，不能只信存储的状态（I-08）。
            was_stale = proposal["status"] == "stale" or not self._bound_to(proposal, block, draft)
            if was_stale:
                if proposal["status"] != "stale":
                    self.repo.update_proposal(pid, status="stale")
                raise Unprocessable("基线已变化：请在比对后改写文本再采纳，不能直接覆盖当前草稿",
                                    code="PROPOSAL_STALE_EDIT_REQUIRED")
            if "old" in data and "new" in data:
                if base_text.count(str(data["old"])) != 1:
                    raise Unprocessable("提案的原片段在当前草稿中不再唯一，请改写后采纳",
                                        code="PROPOSAL_OLD_NOT_UNIQUE")
                new_text = base_text.replace(str(data["old"]), str(data["new"]), 1)
            else:
                new_text = str(data.get("text") or proposal.get("result_text") or "")
        if not new_text.strip():
            raise Unprocessable("采纳的文本为空", code="EMPTY_BLOCK")
        # 走草稿的乐观锁：base_rev 过期会 409，绝不静默覆盖。
        response = self.editing.put_draft(
            wid, unit_id, block.id,
            DraftPutRequest(text=new_text, base_rev=req.base_rev,
                            base_output_version=req.base_output_version), actor)
        self.repo.update_proposal(pid, status="adopted")
        self.repo.append_audit(action="ai.proposal.adopt", actor=actor, wid=wid, unit_id=unit_id,
                               block_id=block.id,
                               detail={"proposal": pid, "kind": proposal["kind"],
                                       "edited": req.edited_text is not None,
                                       "was_stale": proposal["status"] == "stale",
                                       "chars": len(new_text)})
        return {"draft": response.draft, "proposal": self._project(self.repo.get_proposal(pid), ws)}

    def discard(self, wid: str, unit_id: str, pid: str, actor: str) -> AiProposal:
        ws = self.workspaces.unit(wid, unit_id)
        proposal = self.repo.get_proposal(pid)
        if not proposal or proposal["workspace_id"] != wid or proposal["unit_id"] != unit_id:
            raise NotFound(f"提案不存在：{pid}", code="PROPOSAL_NOT_FOUND")
        if proposal["status"] in {"queued", "running"}:
            if self._job_active(proposal):
                raise Unprocessable("该提案的作业仍在运行，请等待其返回后再处置",
                                    code="PROPOSAL_BUSY")
            # 作业已经终止而提案还挂着：允许人工清理，不让它一直占着这一段。
        elif proposal["status"] not in {"pending_review", "stale"}:
            raise Unprocessable("只有待处置的提案才能放弃", code="PROPOSAL_NOT_DISCARDABLE")
        self.repo.update_proposal(pid, status="discarded")
        self.repo.append_audit(action="ai.proposal.discard", actor=actor, wid=wid, unit_id=unit_id,
                               block_id=proposal["block_id"], detail={"proposal": pid})
        return self._project(self.repo.get_proposal(pid), ws)

    # ---------------- 4.3 句组重对齐 ----------------
    def list_alignment_overrides(self, wid: str, unit_id: str) -> list[AlignmentOverride]:
        return [AlignmentOverride(**row) for row in self.repo.list_alignment_overrides(wid, unit_id)]

    def confirm_alignment(self, wid: str, unit_id: str, req: AlignmentConfirmRequest,
                          actor: str) -> dict:
        ws = self.workspaces.unit(wid, unit_id)
        self._require_writable(ws)
        block = ws.block(req.block_id)
        if not block:
            raise NotFound(f"块不存在：{req.block_id}", code="BLOCK_NOT_FOUND")
        groups = [group.model_dump() for group in req.groups]
        if req.source_proposal_id:
            proposal = self.repo.get_proposal(req.source_proposal_id)
            if (not proposal or proposal["workspace_id"] != wid or proposal["unit_id"] != unit_id
                    or proposal["block_id"] != block.id or proposal["kind"] != "align_suggest"
                    or proposal["status"] not in {"pending_review", "stale"}):
                raise Unprocessable("对齐建议不存在或已处置", code="PROPOSAL_NOT_USABLE")
            if not groups:
                groups = list((proposal.get("result_json") or {}).get("groups") or [])
        cn_count = len(block.cn_sentences)
        # 校验口径 = 工作区下发的生效句列（有草稿按草稿切句），与对齐编辑器看到的完全一致。
        en_now = list(block.effective_en_sentences)
        clean = validate_groups(groups, cn_count, len(en_now))
        cn_sha = sha256_text("".join(block.cn_sentences))
        row = self.repo.set_alignment_override(
            wid=wid, unit_id=unit_id, block_id=block.id, cn_sha256=cn_sha, en_count=len(en_now),
            groups=clean, method=req.method, baseline_evidence=block._alignment_evidence,
            source_proposal_id=req.source_proposal_id, actor=actor,
            en_sha256=sha256_sentences(en_now))
        if req.source_proposal_id:
            self.repo.update_proposal(req.source_proposal_id, status="adopted")
        self.repo.append_audit(action="align.confirm", actor=actor, wid=wid, unit_id=unit_id,
                               block_id=block.id,
                               detail={"method": req.method, "groups": len(clean),
                                       "proposal": req.source_proposal_id})
        return {"block_id": block.id, "groups": clean, "method": req.method,
                "en_count": len(en_now), "cn_sha256": cn_sha,
                "align_status": "ok", "updated_at": row["updated_at"]}

    def clear_alignment(self, wid: str, unit_id: str, block_id: str, actor: str) -> dict:
        ws = self.workspaces.unit(wid, unit_id)
        self._require_writable(ws)
        removed = self.repo.clear_alignment_override(wid, unit_id, block_id)
        if removed:
            self.repo.append_audit(action="align.clear", actor=actor, wid=wid, unit_id=unit_id,
                                   block_id=block_id)
        return {"block_id": block_id, "removed": bool(removed)}


_service: AiService | None = None


def get_ai_service() -> AiService:
    global _service
    if _service is None:
        _service = AiService()
    return _service
