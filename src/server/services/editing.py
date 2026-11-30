"""编辑闭环：草稿、裁决、批注、停放、确认、候选与借用。"""
from __future__ import annotations

from dataclasses import replace

from ..db import Repository, get_database
from ..domain.errors import (
    Conflict, EngineReadOnly, NotFound, PreconditionFailed, Unprocessable,
)
from ..domain.models import (
    BorrowRequest, CandidateBlock, CandidateCard, CandidateReport, Comment,
    CommentCreate, CommentPatch, ConfirmRequest, ConfirmResponse, Confirmation,
    Decision, DecisionRequest, Draft, DraftPutRequest, DraftResolveRequest, DraftResponse,
    ParkRequest, UnitStats,
)
from ..domain.state import RESOLVED_ACTIONS
from ..domain.opinions import opinion_evidence_version, opinion_fingerprint
from ..util import now_iso, sha256_text, short_id, today
from .qc import QCService, get_qc_service
from .step4_writer import strip_u
from .workspaces import WorkspaceService, get_workspace_service


class EditingService:
    def __init__(self, workspaces: WorkspaceService | None = None,
                 repo: Repository | None = None, qc: QCService | None = None):
        self.workspaces = workspaces or get_workspace_service()
        self.repo = repo or Repository(get_database())
        self.qc = qc or get_qc_service()
        self._draft_audit_at: dict[tuple[str, str, str], float] = {}

    # ---------------- 草稿 ----------------
    def get_draft(self, wid: str, unit_id: str, block_id: str) -> Draft | None:
        row = self.repo.get_draft(wid, unit_id, block_id)
        return Draft(**row) if row else None

    def list_drafts(self, wid: str, unit_id: str) -> list[Draft]:
        return [Draft(**row) for row in self.repo.list_drafts(wid, unit_id)]

    def _unit_for_write(self, wid: str, unit_id: str):
        ws = self.workspaces.unit(wid, unit_id)
        if ws.readonly:
            raise EngineReadOnly("当前批次或引擎为只读，禁止编辑写入", code="BATCH_READONLY")
        return ws

    def put_draft(self, wid: str, unit_id: str, block_id: str,
                  req: DraftPutRequest, actor: str) -> DraftResponse:
        ws = self._unit_for_write(wid, unit_id)
        block = ws.block(block_id)
        if not block:
            raise NotFound(f"块不存在：{block_id}", code="BLOCK_NOT_FOUND")
        mutation_key = (f"draft-mutation:{wid}:{unit_id}:{block_id}:{req.client_draft_id}"
                        if req.client_draft_id else "")
        if mutation_key:
            replay = self.repo.cache_get(mutation_key)
            if replay:
                return DraftResponse(**replay["response"])
        existing = self.repo.get_draft(wid, unit_id, block_id)
        current_rev = int(existing["rev"]) if existing else 0
        if req.base_rev != current_rev:
            raise Conflict(
                "草稿已被其他标签页或进程更新" + ("（base_rev 过期）" if existing else "（草稿已不存在）"),
                code="DRAFT_REV_CONFLICT",
                details=self._conflict_payload(block, req.text, existing, "DRAFT_REV_CONFLICT").model_dump(),
            )
        if req.base_output_version and req.base_output_version != block.output_version:
            raise Conflict(
                "上游 Step4/证书版本已变化，需先合并再保存",
                code="DISK_ARTIFACT_CONFLICT",
                details=self._conflict_payload(block, req.text, existing,
                                               "DISK_ARTIFACT_CONFLICT").model_dump(),
            )
        row, reason = self.repo.put_draft(
            wid=wid, unit_id=unit_id, block_id=block_id, text=req.text,
            base_rev=req.base_rev, base_output_version=req.base_output_version,
            actor=actor,
        )
        if reason:
            raise Conflict("草稿写入冲突：" + reason,
                           details=self._conflict_payload(block, req.text, row, "DRAFT_REV_CONFLICT").model_dump())
        self._invalidate_if_changed(wid, unit_id, block_id, req.text)
        import time

        key = (wid, unit_id, block_id)
        last = self._draft_audit_at.get(key, 0.0)
        if time.monotonic() - last > 300:
            self._draft_audit_at[key] = time.monotonic()
            self.repo.append_audit(action="draft.put", actor=actor, wid=wid,
                                   unit_id=unit_id, block_id=block_id,
                                   detail={"rev": row.get("rev"), "chars": len(req.text)})
        response = DraftResponse(draft=Draft(**row))
        if mutation_key:
            self.repo.cache_put(mutation_key, "draft_mutation",
                                {"response": response.model_dump()})
        return response

    def _conflict_payload(self, block, incoming_text: str, existing: dict | None, code: str):
        from ..domain.models import ConflictPayload, ConflictSide

        draft_row = existing or {}
        return ConflictPayload(
            code=code,
            message="磁盘/上游版本与本地草稿不一致，必须显式合并，禁止静默覆盖",
            base=ConflictSide(rev=int(draft_row.get("rev") or 0),
                              text=draft_row.get("text") or block.en,
                              sha256=sha256_text(draft_row.get("text") or block.en),
                              updated_at=draft_row.get("updated_at") or ""),
            disk=ConflictSide(rev=0, text=block.en, sha256=sha256_text(block.en),
                              updated_at=""),
            draft=ConflictSide(rev=int(draft_row.get("rev") or 0) + 1, text=incoming_text,
                               sha256=sha256_text(incoming_text), updated_at=now_iso()),
            block_id=block.id, unit_id="",
        )

    def resolve_conflict(self, wid: str, unit_id: str, block_id: str,
                         req: DraftResolveRequest, actor: str) -> DraftResponse:
        ws = self._unit_for_write(wid, unit_id)
        block = ws.block(block_id)
        if not block:
            raise NotFound(f"块不存在：{block_id}", code="BLOCK_NOT_FOUND")
        existing = self.repo.get_draft(wid, unit_id, block_id)
        current_rev = int(existing["rev"]) if existing else 0
        if req.base_rev != current_rev:
            raise Conflict(
                "冲突解决所依据的草稿版本已过期，请重新核对",
                code="DRAFT_REV_CONFLICT",
                details=self._conflict_payload(
                    block, req.merged_text or (existing["text"] if existing else block.en),
                    existing, "DRAFT_REV_CONFLICT",
                ).model_dump(),
            )
        if req.strategy == "keep_disk":
            self._invalidate_if_changed(wid, unit_id, block_id, block.en)
            if existing:
                self.repo.archive_draft(wid=wid, unit_id=unit_id, block_id=block_id,
                                        reason="keep_disk")
            self.repo.append_audit(action="draft.resolve", actor=actor, wid=wid,
                                   unit_id=unit_id, block_id=block_id,
                                   detail={"strategy": "keep_disk"})
            return DraftResponse(draft=Draft(
                workspace_id=wid, unit_id=unit_id, block_id=block_id, text=block.en,
                rev=0, base_rev=0, base_output_version=block.output_version,
                status="active", actor=actor, updated_at=now_iso(),
            ))
        text = req.merged_text if req.merged_text is not None else (
            existing["text"] if existing else block.en
        )
        if req.strategy == "merged" and req.merged_text is None:
            raise Unprocessable("merged 策略必须提供 merged_text")
        row, reason = self.repo.put_draft(
            wid=wid, unit_id=unit_id, block_id=block_id, text=text or "",
            base_rev=int(existing["rev"]) if existing else 0,
            base_output_version=block.output_version, actor=actor,
            allow_output_rebase=True,
        )
        if reason:
            raise Conflict("冲突合并写入失败：" + reason)
        self._invalidate_if_changed(wid, unit_id, block_id, text or "")
        self.repo.append_audit(action="draft.resolve", actor=actor, wid=wid,
                               unit_id=unit_id, block_id=block_id,
                               detail={"strategy": req.strategy, "rev": row.get("rev")})
        return DraftResponse(draft=Draft(**row))

    def _invalidate_if_changed(self, wid: str, unit_id: str, block_id: str, text: str) -> None:
        conf = self.repo.get_confirmation(wid, unit_id, block_id)
        if conf and conf.get("fingerprint") != sha256_text(text):
            self.repo.invalidate_confirmation(wid, unit_id, block_id, "draft_changed")

    # ---------------- 裁决 ----------------
    def put_decision(self, wid: str, unit_id: str, req: DecisionRequest, actor: str) -> Decision:
        ws = self._unit_for_write(wid, unit_id)
        block = ws.block(req.block_id)
        if not block:
            raise NotFound(f"块不存在：{req.block_id}", code="BLOCK_NOT_FOUND")
        opinion = next((op for op in block.opinions if op.id == req.opinion_id), None)
        if not opinion:
            raise NotFound(f"意见不存在：{req.opinion_id}", code="OPINION_NOT_FOUND")
        if opinion.severity == "redline" and req.action not in {"accept", "reject"}:
            raise Unprocessable("红线意见只能「同意」或「不同意」，存疑/部分采纳请用一般批注记录",
                                code="REDLINE_ACTION_INVALID")
        if (opinion.apply_result == "guard_rejected" and req.action == "accept"
                and not self._guard_patch_handled(wid, unit_id, block, opinion.id)):
            # 被拦补丁不能绕过救援流程直接结案：必须先落入草稿、手工改写，
            # 或填写依据驳回。
            raise Unprocessable(
                "被拦补丁必须先「落入草稿」或手工改写，或填写依据后驳回，不能直接同意",
                code="GUARD_NOT_APPLIED",
            )
        if req.action in {"reject", "query"} and not req.note.strip():
            raise Unprocessable("不同意或存疑必须填写理由/疑问", code="NOTE_REQUIRED")
        if req.action == "partial" and not (req.replacement or "").strip():
            raise Unprocessable("部分采纳必须提供改写文本", code="REPLACEMENT_REQUIRED")
        row = self.repo.upsert_decision(
            wid=wid, unit_id=unit_id, block_id=req.block_id,
            opinion_id=req.opinion_id, action=req.action, note=req.note,
            replacement=req.replacement, actor=actor,
            opinion_sha256=opinion_fingerprint(
                opinion, opinion_evidence_version(ws.review_json)),
        )
        self.repo.append_audit(action="opinion.decide", actor=actor, wid=wid,
                               unit_id=unit_id, block_id=req.block_id,
                               detail={"opinion": req.opinion_id, "action": req.action,
                                       "code": opinion.code})
        return Decision(**row)

    def list_decisions(self, wid: str, unit_id: str) -> list[Decision]:
        return [Decision(**row) for row in self.repo.list_decisions(wid, unit_id)]

    def _guard_patch_handled(self, wid: str, unit_id: str, block,
                             opinion_id: str) -> bool:
        rows = self.repo.query_audit(action="guard.apply_to_draft", wid=wid,
                                     unit_id=unit_id, block_id=block.id, limit=100)
        if any(str((row.get("detail") or {}).get("opinion") or "") == opinion_id
               for row in rows):
            return True
        # 也允许「人工在编辑器里改过这一段」后同意结案，避免只能违心驳回。
        draft = self.repo.get_draft(wid, unit_id, block.id)
        return bool(draft and draft.get("text") != block.en)

    def _sentences(self, text: str) -> list[str]:
        try:
            data = self.workspaces.gateway.bridge(
                "text", {"action": "split_en", "text": text}, timeout=30)
            return list(data.get("sentences") or [])
        except Exception:  # noqa: BLE001
            return []

    def _replace_guard_sentence(self, text: str, block, opinion) -> tuple[str, str]:
        """按句号位置替换补丁对应句；定位不唯一就拒绝，绝不整段覆盖。"""
        candidates: list[str] = []
        if opinion.before:
            candidates.append(strip_u(opinion.before)[0].strip())
        if opinion.sent_no and 0 < opinion.sent_no <= len(block.en_sentences):
            candidates.append(block.en_sentences[opinion.sent_no - 1].strip())
        candidates = list(dict.fromkeys(old for old in candidates if old))
        sentences = self._sentences(text)
        if opinion.sent_no and 0 < opinion.sent_no <= len(sentences):
            current = sentences[opinion.sent_no - 1]
            hits = [old for old in candidates if old in current]
            if len(hits) == 1 and current.count(hits[0]) == 1:
                positions: list[int] = []
                start = 0
                while (index := text.find(current, start)) >= 0:
                    positions.append(index)
                    start = index + len(current)
                occurrence = min(opinion.sent_no - 1, len(positions) - 1)
                if occurrence >= 0:
                    new_sentence = current.replace(
                        hits[0], strip_u(opinion.after)[0].strip(), 1)
                    offset = positions[occurrence]
                    return text[:offset] + new_sentence + text[offset + len(current):], hits[0]
        unique = [old for old in candidates if text.count(old) == 1]
        if len(unique) == 1:
            old = unique[0]
            return text.replace(old, strip_u(opinion.after)[0].strip(), 1), old
        if any(text.count(old) > 1 for old in candidates):
            raise Unprocessable(
                "被拦补丁原句在草稿中出现多次，无法确定替换位置，请手动定位后修改",
                code="GUARD_SENTENCE_AMBIGUOUS",
            )
        raise Unprocessable(
            "当前草稿中找不到被拦补丁对应的原句，请手动定位后修改",
            code="GUARD_SENTENCE_NOT_FOUND",
        )

    def guard_rescue(self, wid: str, unit_id: str, block_id: str, *, action: str,
                     note: str, actor: str, opinion_id: str = "",
                     overwrite: bool = False) -> dict:
        """被拦补丁的两条离线结案路径：落入草稿 / 填依据驳回。"""
        ws = self._unit_for_write(wid, unit_id)
        block = ws.block(block_id)
        if not block:
            raise NotFound(f"块不存在：{block_id}", code="BLOCK_NOT_FOUND")
        guards = [op for op in block.opinions if op.apply_result == "guard_rejected"]
        if not guards:
            raise Unprocessable("该段没有被拦补丁", code="NO_GUARD_PATCH")
        opinion = next((op for op in guards if not opinion_id or op.id == opinion_id), None)
        if opinion is None:
            raise NotFound(f"被拦补丁不存在：{opinion_id}", code="GUARD_PATCH_NOT_FOUND")
        if action == "apply":
            if not note.strip():
                raise Unprocessable("落入草稿必须填写修整说明", code="NOTE_REQUIRED")
            existing = self.repo.get_draft(wid, unit_id, block_id)
            if existing and not overwrite:
                raise Conflict(
                    "该段已有未落稿草稿，落入补丁会覆盖现有草稿；请确认后重试",
                    code="DRAFT_EXISTS",
                    details={"block_id": block_id, "draft_rev": existing["rev"],
                             "draft_text": existing["text"]},
                )
            base_text = existing["text"] if existing else block.en
            new_text, old_sentence = self._replace_guard_sentence(base_text, block, opinion)
            req = DraftPutRequest(
                text=new_text,
                base_rev=int(existing["rev"]) if existing else 0,
                base_output_version=block.output_version,
            )
            row = self.put_draft(wid, unit_id, block_id, req, actor)
            self.repo.append_audit(action="guard.apply_to_draft", actor=actor, wid=wid,
                                   unit_id=unit_id, block_id=block_id,
                                   detail={"opinion": opinion.id, "replaced": old_sentence,
                                           "note": note})
            return {"action": "apply", "decision": None,
                    "draft_text": row.draft.text, "draft_rev": row.draft.rev,
                    "opinion_id": opinion.id, "requires_decision": True}
        if action == "decline":
            if not note.strip():
                raise Unprocessable("驳回被拦补丁必须填写依据", code="NOTE_REQUIRED")
            decision = self.put_decision(wid, unit_id, DecisionRequest(
                block_id=block_id, opinion_id=opinion.id, action="reject",
                note=note, replacement=None,
            ), actor)
            self.repo.append_audit(action="guard.decline", actor=actor, wid=wid,
                                   unit_id=unit_id, block_id=block_id,
                                   detail={"opinion": opinion.id, "basis": note})
            return {"action": "decline", "decision": decision.model_dump()}
        raise Unprocessable(f"未知救援动作：{action}")

    # ---------------- 批注与停放 ----------------
    def add_comment(self, wid: str, unit_id: str, req: CommentCreate, actor: str) -> Comment:
        ws = self._unit_for_write(wid, unit_id)
        if not ws.block(req.block_id):
            raise NotFound(f"块不存在：{req.block_id}", code="BLOCK_NOT_FOUND")
        row = self.repo.create_comment(
            wid=wid, unit_id=unit_id, block_id=req.block_id, kind=req.kind,
            body=req.body, anchor_text=req.anchor_text, sentence_no=req.sentence_no,
            parent_id=req.parent_id, actor=actor,
        )
        if req.kind == "query_source" or req.kind == "query_term":
            self.repo.set_park(wid=wid, unit_id=unit_id, block_id=req.block_id,
                               parked=True, reason=req.body[:200], actor=actor,
                               source="query")
        self.repo.append_audit(action="comment.create", actor=actor, wid=wid,
                               unit_id=unit_id, block_id=req.block_id,
                               detail={"kind": req.kind, "comment": row["id"]})
        return Comment(**row)

    def list_comments(self, wid: str, unit_id: str, block_id: str | None = None) -> list[Comment]:
        rows = self.repo.list_comments(wid, unit_id, block_id)
        if rows:
            try:
                workspace = self.workspaces.unit(wid, unit_id)
                blocks = {block.id: block for block in workspace.blocks}
                drafts = {row["block_id"]: row["text"]
                          for row in self.repo.list_drafts(wid, unit_id, status="active")}
                for row in rows:
                    anchor = row.get("anchor_text") or ""
                    block = blocks.get(row.get("block_id"))
                    current_text = drafts.get(row.get("block_id"), block.en if block else "")
                    if (row.get("status") == "open" and anchor and block
                            and anchor not in current_text):
                        row["status"] = "needs_reattach"
            except Exception:  # noqa: BLE001
                pass
        return [Comment(**row) for row in rows]

    def patch_comment(self, wid: str, unit_id: str, cid: str, req: CommentPatch,
                      actor: str) -> Comment:
        self._unit_for_write(wid, unit_id)
        current = self.repo.get_comment(cid)
        if (not current or current["workspace_id"] != wid
                or current["unit_id"] != unit_id):
            raise NotFound(f"批注不存在：{cid}", code="COMMENT_NOT_FOUND")
        row = self.repo.update_comment(cid, body=req.body, status=req.status, actor=actor)
        if not row:
            raise NotFound(f"批注不存在：{cid}", code="COMMENT_NOT_FOUND")
        if req.status == "resolved":
            block_id = row["block_id"]
            park = self.repo.get_park(wid, unit_id, block_id)
            still_open = [c for c in self.repo.list_comments(wid, unit_id, block_id)
                          if c["kind"] in {"query_source", "query_term"} and c["status"] == "open"]
            # 只解除由疑问批注自动触发的停放；人工停放必须由人显式取消
            if not still_open and park and park.get("source") == "query":
                self.repo.set_park(wid=wid, unit_id=unit_id, block_id=block_id,
                                   parked=False, reason="疑问已答复", actor=actor,
                                   source="query")
        self.repo.append_audit(action="comment.patch", actor=actor, wid=wid,
                               unit_id=unit_id, block_id=row["block_id"],
                               detail={"comment": cid, "status": req.status})
        return Comment(**row)

    def set_park(self, wid: str, unit_id: str, req: ParkRequest, actor: str) -> dict:
        ws = self._unit_for_write(wid, unit_id)
        if not ws.block(req.block_id):
            raise NotFound(f"块不存在：{req.block_id}", code="BLOCK_NOT_FOUND")
        row = self.repo.set_park(wid=wid, unit_id=unit_id, block_id=req.block_id,
                                 parked=req.parked, reason=req.reason, actor=actor,
                                 source="manual")
        self.repo.append_audit(action="block.park" if req.parked else "block.unpark",
                               actor=actor, wid=wid, unit_id=unit_id,
                               block_id=req.block_id, detail={"reason": req.reason})
        return {"block_id": req.block_id, "parked": bool(row["parked"]), "reason": row["reason"]}

    # ---------------- 确认 ----------------
    def confirm(self, wid: str, unit_id: str, req: ConfirmRequest, actor: str) -> ConfirmResponse:
        ws = self._unit_for_write(wid, unit_id)
        if not req.block_ids:
            raise Unprocessable("必须显式给出要确认的块 ID", code="BLOCK_IDS_REQUIRED")
        drafts = {row["block_id"]: row for row in self.repo.list_drafts(wid, unit_id)}
        decision_rows = {(row["block_id"], row["opinion_id"]): row
                         for row in self.repo.list_decisions(wid, unit_id)}
        decisions = {
            op.id: row["action"]
            for block in ws.blocks for op in block.opinions
            for row in [decision_rows.get((block.id, op.id))]
            if row and str(row.get("opinion_sha256") or "") == opinion_fingerprint(
                op, opinion_evidence_version(ws.review_json))
        }
        confirmations: list[Confirmation] = []
        blocked: list[dict[str, str]] = []
        group_id = short_id("grp_") if req.mode == "range" else None
        for block_id in req.block_ids:
            block = ws.block(block_id)
            if not block:
                raise NotFound(f"块不存在：{block_id}", code="BLOCK_NOT_FOUND")
            draft = drafts.get(block_id)
            text = draft["text"] if draft else block.en
            seen = req.seen_texts.get(block_id)
            if seen is None:
                raise Unprocessable(
                    "确认必须携带评审者实际看到的正文；请刷新工作区后重试",
                    code="CONFIRM_TEXT_REQUIRED",
                    details={"block_id": block_id})
            if sha256_text(seen) != sha256_text(text):
                raise Conflict(
                    "评审者看到的是旧正文，服务端已更新；请刷新后重新确认",
                    code="CONFIRM_TEXT_MISMATCH",
                    details={"block_id": block_id,
                             "seen_sha256": sha256_text(seen),
                             "current_sha256": sha256_text(text)})
            reasons = self._blockers(block, decisions, text)
            objections = [c for c in self.repo.list_comments(wid, unit_id, block_id)
                          if c["kind"] == "objection" and c["status"] == "open"]
            if objections:
                reasons.append(f"锁住：{len(objections)} 条未决异议")
            if block.parked:
                reasons.append("等待答复（parked）")
            if reasons:
                blocked.append({"block_id": block_id, "reason": "；".join(reasons)})
                if req.mode == "single":
                    raise Unprocessable("；".join(reasons), code="CONFIRM_BLOCKED",
                                        details={"block_id": block_id})
                continue
            general = [op for op in block.opinions
                       if op.severity != "redline" and op.id not in decisions
                       and op.apply_result != "guard_rejected"]
            if general:
                self.repo.append_audit(
                    action="opinion.reviewed_with_segment_confirm", actor=actor,
                    wid=wid, unit_id=unit_id, block_id=block_id,
                    detail={"opinions": [op.id for op in general],
                            "codes": sorted({op.code for op in general}),
                            "mode": req.mode},
                )
            row = self.repo.add_confirmation(
                wid=wid, unit_id=unit_id, block_id=block_id, kind=req.mode,
                fingerprint=sha256_text(text), actor=actor, group_id=group_id,
            )
            confirmations.append(Confirmation(**row))
            self.repo.bump_progress(wid, today(), 1)
            self.repo.append_audit(action="block.confirm", actor=actor, wid=wid,
                                   unit_id=unit_id, block_id=block_id,
                                   detail={"mode": req.mode, "note": req.note,
                                           "fingerprint": row["fingerprint"]})
        refreshed = self.workspaces.unit(wid, unit_id, use_cache=True)
        return ConfirmResponse(confirmed=confirmations, blocked=blocked,
                               stats=refreshed.stats)

    def _blockers(self, block, decisions: dict, text: str) -> list[str]:
        reasons: list[str] = []
        red = [op for op in block.opinions if op.severity == "redline"
               and decisions.get(op.id) not in RESOLVED_ACTIONS]
        if red:
            reasons.append(f"锁住：{len(red)} 条红线意见未决定")
        guards = [op for op in block.opinions if op.apply_result == "guard_rejected"
                  and decisions.get(op.id) not in RESOLVED_ACTIONS]
        if guards:
            reasons.append(f"锁住：{len(guards)} 条被拦补丁待救援")
        qc = self.qc.check(text, cn=block.cn, block_id=block.id)
        if qc.error_count:
            codes = "、".join(sorted({f.code for f in qc.findings if f.level == "error"}))
            reasons.append(f"锁住：{qc.error_count} 个错误级质检问题（{codes}）")
        return reasons

    def invalidate(self, wid: str, unit_id: str, block_id: str, reason: str) -> None:
        self.repo.invalidate_confirmation(wid, unit_id, block_id, reason)

    # ---------------- 候选 ----------------
    def _candidate_files(self, wid: str, unit_id: str) -> list[dict]:
        ref = self.workspaces.find_unit(wid, unit_id)
        chap_dir = ref.step4_path.parent
        import re

        pattern = re.compile(
            rf"^{re.escape(ref.unit)}-第4步-AI初审-(?:([A-Z])-)?(\d{{8}})\.md$"
        )
        out = []
        for path in chap_dir.glob(f"{ref.unit}-第4步-AI初审-*.md"):
            match = pattern.match(path.name)
            if match:
                out.append({"candidate": match.group(1) or "", "date": match.group(2),
                            "path": path})
        out.sort(key=lambda item: (item["date"], item["candidate"]))
        return out

    def candidates(self, wid: str, unit_id: str, *, include_blocks: bool = True) -> CandidateReport:
        ref = self.workspaces.find_unit(wid, unit_id)
        files = self._candidate_files(wid, unit_id)
        cards: list[CandidateCard] = []
        blocks_by_candidate: dict[str, dict[str, str]] = {}
        sentences_by_candidate: dict[str, dict[str, list[str]]] = {}
        cn_by_id: dict[str, str] = {}
        if files:
            for entry in files:
                label = entry["candidate"] or "单稿"
                payload = {
                    "book": ref.book_slug or ref.book_name,
                    "output_root": str(ref.batch_path), "volume": ref.volume,
                    "unit": ref.unit, "candidate": entry["candidate"],
                    "mode": ref.batch_kind, "batch_date": ref.date,
                }
                try:
                    data = self.workspaces.gateway.bridge("assemble", payload, timeout=300)
                except Exception as exc:  # noqa: BLE001
                    cards.append(CandidateCard(candidate=label, label=label,
                                               reason=f"装配失败：{exc}", selectable=False))
                    continue
                ops = [op for block in (data.get("blocks") or [])
                       for op in (block.get("opinions") or [])]
                red = sum(1 for op in ops if op.get("severity") == "redline")
                layer2 = sum(1 for op in ops if int(op.get("layer") or 4) == 2)
                score = max(0.0, 100 - 4 * red - 1.0 * (len(ops) - red) - 2 * layer2)
                selected = entry["candidate"] == ref.candidate
                cards.append(CandidateCard(
                    candidate=label, label=f"候选 {label}" if label != "单稿" else "单稿",
                    score=round(score, 1), redline_hits=red, step2_fixes=layer2,
                    selected=selected, selectable=red == 0,
                    reason="红线未清零，不可选为最佳" if red else "红线已清零",
                    step4_path=str(entry["path"]),
                ))
                texts = {b["id"]: b.get("en") or "" for b in data.get("blocks") or []}
                blocks_by_candidate[label] = texts
                sentences_by_candidate[label] = {
                    b["id"]: list(b.get("en_sentences") or [])
                    for b in data.get("blocks") or []
                }
                if not cn_by_id:
                    cn_by_id = {b["id"]: b.get("cn") or "" for b in data.get("blocks") or []}
        candidate_blocks: list[CandidateBlock] = []
        if include_blocks and blocks_by_candidate:
            for block_id, cn in cn_by_id.items():
                candidate_blocks.append(CandidateBlock(
                    block_id=block_id, cn=cn,
                    texts={label: texts.get(block_id, "")
                           for label, texts in blocks_by_candidate.items()},
                    sentences={label: (sentences.get(block_id) or [])
                               for label, sentences in sentences_by_candidate.items()},
                ))
        return CandidateReport(unit_id=unit_id, unit_name=ref.unit, cards=cards,
                               blocks=candidate_blocks)

    def select_candidate(self, wid: str, unit_id: str, candidate: str, actor: str,
                         *, basis: str = "") -> dict:
        self._unit_for_write(wid, unit_id)
        report = self.candidates(wid, unit_id, include_blocks=False)
        card = next((c for c in report.cards if c.candidate == candidate), None)
        if not card:
            raise NotFound(f"候选不存在：{candidate}", code="CANDIDATE_NOT_FOUND")
        if not card.selectable:
            raise Unprocessable("红线未清零的候选不可选为最佳", code="CANDIDATE_BLOCKED",
                                details={"candidate": candidate, "redlines": card.redline_hits})
        self.repo.cache_put(f"candidate:{wid}:{unit_id}", "candidate_selection",
                            {"candidate": candidate, "basis": basis, "actor": actor,
                             "at": now_iso()})
        self.repo.append_audit(action="candidate.select", actor=actor, wid=wid,
                               unit_id=unit_id, detail={"candidate": candidate, "basis": basis})
        return {"candidate": candidate, "basis": basis}

    def selected_candidate(self, wid: str, unit_id: str) -> str:
        data = self.repo.cache_get(f"candidate:{wid}:{unit_id}") or {}
        return str(data.get("candidate") or "")

    def borrow(self, wid: str, unit_id: str, req: BorrowRequest, actor: str) -> dict:
        ref = self.workspaces.find_unit(wid, unit_id)
        payload = {
            "book": ref.book_slug or ref.book_name, "output_root": str(ref.batch_path),
            "volume": ref.volume, "unit": ref.unit, "candidate": req.from_candidate,
            "mode": ref.batch_kind, "batch_date": ref.date,
        }
        data = self.workspaces.gateway.bridge("assemble", payload, timeout=300)
        source = next((b for b in data.get("blocks") or [] if b.get("id") == req.block_id), None)
        if not source:
            raise NotFound(f"候选 {req.from_candidate} 中不存在块 {req.block_id}",
                           code="BORROW_BLOCK_NOT_FOUND")
        ws = self._unit_for_write(wid, unit_id)
        block = ws.block(req.block_id)
        if not block:
            raise NotFound(f"块不存在：{req.block_id}", code="BLOCK_NOT_FOUND")
        source_text = source.get("en") or ""
        source_sentences = list(source.get("en_sentences") or []) or self._sentences(source_text)
        borrowed = source_text
        if req.source_sentence_no is not None:
            if not (0 < req.source_sentence_no <= len(source_sentences)):
                raise Unprocessable("源候选句号超出范围", code="BORROW_SENTENCE_NOT_FOUND")
            borrowed = source_sentences[req.source_sentence_no - 1].strip()
            if not borrowed:
                raise Unprocessable("源候选该句为空", code="BORROW_SENTENCE_NOT_FOUND")
        existing = self.repo.get_draft(wid, unit_id, req.block_id)
        base_text = existing["text"] if existing else block.en
        text = borrowed
        if req.target_sentence_no is not None:
            target_sentences = self._sentences(base_text) or list(block.en_sentences)
            if not (0 < req.target_sentence_no <= len(target_sentences)):
                raise Unprocessable("目标草稿句号超出范围", code="BORROW_SENTENCE_NOT_FOUND")
            target_sentence = target_sentences[req.target_sentence_no - 1].strip()
            if not target_sentence:
                raise Unprocessable("目标草稿该句为空", code="BORROW_SENTENCE_NOT_FOUND")
            if base_text.count(target_sentence) != 1:
                raise Unprocessable(
                    "目标句在草稿中出现多次，无法确定替换位置；请手工修改",
                    code="BORROW_SENTENCE_AMBIGUOUS")
            text = base_text.replace(target_sentence, borrowed, 1)
        elif existing and not req.overwrite:
            raise Conflict(
                "该段已有未落稿草稿；整段借句会覆盖现有草稿，请选择句级借句或确认覆盖",
                code="DRAFT_EXISTS",
                details={"block_id": req.block_id, "draft_rev": existing["rev"],
                         "draft_text": existing["text"]},
            )
        if not req.apply_to_draft:
            return {"block_id": req.block_id, "from": req.from_candidate,
                    "preview_text": text, "draft": None}
        if existing:
            if req.expected_rev is None:
                raise Conflict("借句写入前必须携带草稿版本 expected_rev",
                               code="DRAFT_REV_REQUIRED",
                               details={"block_id": req.block_id,
                                        "draft_rev": existing["rev"]})
            if int(req.expected_rev) != int(existing["rev"]):
                raise Conflict("草稿已被其他标签页更新，借句未写入",
                               code="DRAFT_REV_CONFLICT",
                               details={"block_id": req.block_id,
                                        "expected_rev": req.expected_rev,
                                        "draft_rev": existing["rev"]})
        row, reason = self.repo.put_draft(
            wid=wid, unit_id=unit_id, block_id=req.block_id, text=text,
            base_rev=int(existing["rev"]) if existing else 0,
            base_output_version=block.output_version, actor=actor,
        )
        if reason:
            raise Conflict("借句写入草稿失败：" + reason)
        self._invalidate_if_changed(wid, unit_id, req.block_id, text)
        self.repo.append_audit(action="candidate.borrow", actor=actor, wid=wid,
                               unit_id=unit_id, block_id=req.block_id,
                               detail={"from": req.from_candidate, "chars": len(text),
                                       "source_sentence_no": req.source_sentence_no,
                                       "target_sentence_no": req.target_sentence_no})
        return {"block_id": req.block_id, "from": req.from_candidate,
                "preview_text": text, "draft": Draft(**row).model_dump()}


_service: EditingService | None = None


def get_editing_service() -> EditingService:
    global _service
    if _service is None:
        _service = EditingService()
    return _service
