"""Repository 层：SQL 只在这里出现，业务层不写 SQL。

所有写表带 workspace_id；确认/决策/批注/草稿均按稳定块 ID 绑定，
不依赖展示序号，防止前部插入块后记录顺移错位（不变量 I-02）。
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from typing import Any, Iterable

from ..config import get_settings
from ..domain.audit import (
    actions_for_category, category_exclusions, category_prefixes, redact,
)
from ..util import now_iso, sha256_text, short_id
from .database import Database

logger = logging.getLogger("workbench.audit")

# 作业被中断后写给关联 AI 提案的说明；与作业上的 error 区分，便于在待处理区辨认。
INTERRUPTED_PROPOSAL_ERROR = "服务重启：关联作业被中断，未返回结果，请重新发起"
# 审计镜像与业务写入共用的进程内锁：append_audit 的「提交 SQLite + 追加 JSONL」是一个
# 不可分割的整体，完整性校验不能插在两步之间读，否则正常写入会被判成损坏。
AUDIT_MIRROR_LOCK = threading.RLock()
# 发现不一致后的复核次数与间隔：给别的进程留出「提交库 → 追加镜像」走完的时间。
MIRROR_RECHECK_ATTEMPTS = 3
MIRROR_RECHECK_DELAY = 0.05


def _row(row: sqlite3.Row | None) -> dict | None:
    return dict(row) if row else None


def _loads(value: str | None, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


class Repository:
    def __init__(self, db: Database):
        self.db = db

    @contextmanager
    def transaction(self):
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    # ---------------- workspaces ----------------
    def upsert_workspace(self, *, wid: str, path: str, book_slug: str, book_name: str,
                         track: str, batch_kind: str, readonly: bool, meta: dict) -> dict:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO workspaces (id, path, book_slug, book_name, track, batch_kind,
                                        readonly, meta_json, created_at, last_opened_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                ON CONFLICT(path) DO UPDATE SET
                    book_slug=excluded.book_slug, book_name=excluded.book_name,
                    track=excluded.track, batch_kind=excluded.batch_kind,
                    readonly=excluded.readonly, meta_json=excluded.meta_json
                """,
                (wid, path, book_slug, book_name, track, batch_kind, int(readonly),
                 json.dumps(meta, ensure_ascii=False), now_iso()),
            )
            row = conn.execute("SELECT * FROM workspaces WHERE path = ?", (path,)).fetchone()
        return self._workspace(row)

    @staticmethod
    def _workspace(row) -> dict:
        data = dict(row)
        data["readonly"] = bool(data["readonly"])
        data["meta"] = _loads(data.pop("meta_json"), {})
        return data

    def get_workspace(self, wid: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (wid,)).fetchone()
        return self._workspace(row) if row else None

    def get_workspace_by_path(self, path: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM workspaces WHERE path = ?", (path,)).fetchone()
        return self._workspace(row) if row else None

    def list_workspaces(self) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM workspaces ORDER BY COALESCE(last_opened_at, created_at) DESC"
            ).fetchall()
        return [self._workspace(r) for r in rows]

    def touch_workspace(self, wid: str) -> None:
        with self.db.connect() as conn:
            conn.execute("UPDATE workspaces SET last_opened_at = ? WHERE id = ?", (now_iso(), wid))

    def update_workspace_meta(self, wid: str, meta: dict) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE workspaces SET meta_json = ? WHERE id = ?",
                (json.dumps(meta, ensure_ascii=False), wid),
            )

    # ---------------- reading position ----------------
    def set_position(self, wid: str, unit_id: str, unit_name: str, block_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO positions (workspace_id, unit_id, unit_name, block_id, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(workspace_id) DO UPDATE SET
                    unit_id=excluded.unit_id, unit_name=excluded.unit_name,
                    block_id=excluded.block_id, updated_at=excluded.updated_at
                """,
                (wid, unit_id, unit_name, block_id, now_iso()),
            )

    def get_position(self, wid: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM positions WHERE workspace_id = ?", (wid,)).fetchone()
        return _row(row)

    # ---------------- drafts ----------------
    def get_draft(self, wid: str, unit_id: str, block_id: str, *,
                  status: str | None = "active") -> dict | None:
        sql = "SELECT * FROM drafts WHERE workspace_id=? AND unit_id=? AND block_id=?"
        args: list[Any] = [wid, unit_id, block_id]
        if status:
            sql += " AND status=?"
            args.append(status)
        with self.db.connect() as conn:
            row = conn.execute(sql, args).fetchone()
        return _row(row)

    def list_drafts(self, wid: str, unit_id: str | None = None,
                    status: str | None = "active") -> list[dict]:
        sql = "SELECT * FROM drafts WHERE workspace_id=?"
        args: list[Any] = [wid]
        if unit_id:
            sql += " AND unit_id=?"
            args.append(unit_id)
        if status:
            sql += " AND status=?"
            args.append(status)
        with self.db.connect() as conn:
            rows = conn.execute(sql + " ORDER BY updated_at DESC", args).fetchall()
        return [dict(r) for r in rows]

    def put_draft(self, *, wid: str, unit_id: str, block_id: str, text: str,
                  base_rev: int, base_output_version: str, actor: str,
                  allow_output_rebase: bool = False) -> tuple[dict, str | None]:
        """乐观锁写入。返回 (row, conflict_reason)；冲突时不改库。"""
        with self.transaction() as conn:
            current = conn.execute(
                "SELECT * FROM drafts WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            ).fetchone()
            conflict = None
            active = current if (current and current["status"] == "active") else None
            if active:
                if int(active["rev"]) != int(base_rev):
                    conflict = "base_rev_stale"
                elif (not allow_output_rebase
                        and base_output_version != (active["base_output_version"] or "")):
                    conflict = "output_version_changed"
            else:
                # 已归档/已落稿的行不参与乐观锁；同一块重新开草稿时复用行并重置 rev
                if int(base_rev) > 0:
                    conflict = "draft_missing"
            if not conflict:
                if current:
                    conn.execute(
                        """
                        UPDATE drafts SET text=?, rev=?, base_rev=?, base_output_version=?,
                                          actor=?, status='active', updated_at=?
                        WHERE id=?
                        """,
                        (text, (int(active["rev"]) + 1) if active else 1, base_rev,
                         base_output_version, actor, now_iso(), current["id"]),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO drafts (id, workspace_id, unit_id, block_id, text, rev,
                                            base_rev, base_output_version, status, actor,
                                            created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, 1, ?, ?, 'active', ?, ?, ?)
                        """,
                        (short_id("dr_"), wid, unit_id, block_id, text, base_rev,
                         base_output_version, actor, now_iso(), now_iso()),
                    )
            row = conn.execute(
                "SELECT * FROM drafts WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            ).fetchone()
        return dict(row) if row else {}, conflict

    def archive_draft(self, *, wid: str, unit_id: str, block_id: str,
                      reason: str = "") -> dict | None:
        with self.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM drafts WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            ).fetchone()
            if not row:
                return None
            if row["status"] != "active":
                # 已归档/已落稿的草稿不能被“保留磁盘版”再次改写状态，否则会破坏已落稿标记
                return dict(row)
            conn.execute(
                "INSERT INTO draft_history (workspace_id, unit_id, block_id, text, rev,"
                " base_output_version, archived_at, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (wid, unit_id, block_id, row["text"], row["rev"],
                 row["base_output_version"], now_iso(), reason),
            )
            conn.execute(
                "UPDATE drafts SET status='archived', updated_at=? WHERE id=?",
                (now_iso(), row["id"]),
            )
        return dict(row)

    def mark_unit_committed(self, wid: str, unit_id: str,
                            expected_revisions: dict[str, int] | None = None) -> int:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM drafts WHERE workspace_id=? AND unit_id=? AND status='active'",
                (wid, unit_id),
            ).fetchall()
            if expected_revisions is not None:
                rows = [row for row in rows
                        if expected_revisions.get(row["block_id"]) == int(row["rev"])]
            ids = [row["id"] for row in rows]
            for row in rows:
                conn.execute(
                    "INSERT INTO draft_history (workspace_id, unit_id, block_id, text, rev,"
                    " base_output_version, archived_at, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (wid, unit_id, row["block_id"], row["text"], row["rev"],
                     row["base_output_version"], now_iso(), "committed"),
                )
            for row in rows:
                conn.execute(
                    "UPDATE drafts SET status='committed', updated_at=? WHERE id=?"
                    " AND status='active'",
                    (now_iso(), row["id"]),
                )
        return len(ids)

    def draft_history(self, wid: str, unit_id: str, block_id: str) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM draft_history WHERE workspace_id=? AND unit_id=? AND block_id=?"
                " ORDER BY id DESC LIMIT 50",
                (wid, unit_id, block_id),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------------- decisions ----------------
    def list_decisions(self, wid: str, unit_id: str) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM decisions WHERE workspace_id=? AND unit_id=? ORDER BY created_at",
                (wid, unit_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_decision(self, *, wid: str, unit_id: str, block_id: str, opinion_id: str,
                        action: str, note: str, replacement: str | None, actor: str,
                        opinion_sha256: str = "") -> dict:
        with self.transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM decisions WHERE workspace_id=? AND unit_id=? AND block_id=?"
                " AND opinion_id=?",
                (wid, unit_id, block_id, opinion_id),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE decisions SET action=?, note=?, replacement=?, actor=?,"
                    " opinion_sha256=?, created_at=? WHERE id=?",
                    (action, note, replacement, actor, opinion_sha256, now_iso(),
                     existing["id"]),
                )
                did = existing["id"]
            else:
                did = short_id("dc_")
                conn.execute(
                    "INSERT INTO decisions (id, workspace_id, unit_id, block_id, opinion_id,"
                    " action, note, replacement, actor, opinion_sha256, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (did, wid, unit_id, block_id, opinion_id, action, note, replacement,
                     actor, opinion_sha256, now_iso()),
                )
            row = conn.execute("SELECT * FROM decisions WHERE id=?", (did,)).fetchone()
        return dict(row)

    def delete_decision(self, wid: str, unit_id: str, block_id: str, opinion_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM decisions WHERE workspace_id=? AND unit_id=? AND block_id=?"
                " AND opinion_id=?",
                (wid, unit_id, block_id, opinion_id),
            )

    # ---------------- comments ----------------
    def list_comments(self, wid: str, unit_id: str, block_id: str | None = None) -> list[dict]:
        sql = "SELECT * FROM comments WHERE workspace_id=? AND unit_id=?"
        args: list[Any] = [wid, unit_id]
        if block_id:
            sql += " AND block_id=?"
            args.append(block_id)
        with self.db.connect() as conn:
            rows = conn.execute(sql + " ORDER BY created_at", args).fetchall()
        return [dict(r) for r in rows]

    def create_comment(self, *, wid: str, unit_id: str, block_id: str, kind: str, body: str,
                       anchor_text: str, sentence_no: int | None, parent_id: str | None,
                       actor: str) -> dict:
        cid = short_id("cm_")
        with self.db.connect() as conn:
            conn.execute(
                "INSERT INTO comments (id, workspace_id, unit_id, block_id, kind, body,"
                " anchor_text, sentence_no, parent_id, status, actor, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)",
                (cid, wid, unit_id, block_id, kind, body, anchor_text, sentence_no,
                 parent_id, actor, now_iso()),
            )
            row = conn.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
        return dict(row)

    def update_comment(self, cid: str, *, body: str | None = None,
                       status: str | None = None, actor: str = "") -> dict | None:
        fields, args = [], []
        if body is not None:
            fields.append("body=?")
            args.append(body)
        if status is not None:
            fields.append("status=?")
            args.append(status)
            if status == "resolved":
                fields.extend(["resolved_at=?", "resolved_by=?"])
                args.extend([now_iso(), actor])
            else:
                fields.extend(["resolved_at=NULL", "resolved_by=NULL"])
        if not fields:
            return self.get_comment(cid)
        args.append(cid)
        with self.db.connect() as conn:
            conn.execute(f"UPDATE comments SET {', '.join(fields)} WHERE id=?", args)
            row = conn.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
        return dict(row) if row else None

    def get_comment(self, cid: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
        return _row(row)

    # ---------------- confirmations ----------------
    def active_confirmations(self, wid: str, unit_id: str) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM confirmations WHERE workspace_id=? AND unit_id=?"
                " AND invalidated_at IS NULL ORDER BY created_at",
                (wid, unit_id),
            ).fetchall()
        return [dict(r) for r in rows]

    def list_confirmations(self, wid: str, unit_id: str | None = None) -> list[dict]:
        with self.db.connect() as conn:
            if unit_id:
                rows = conn.execute(
                    "SELECT * FROM confirmations WHERE workspace_id=? AND unit_id=?"
                    " AND invalidated_at IS NULL ORDER BY created_at",
                    (wid, unit_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM confirmations WHERE workspace_id=?"
                    " AND invalidated_at IS NULL ORDER BY created_at",
                    (wid,),
                ).fetchall()
        return [dict(row) for row in rows]

    def get_confirmation(self, wid: str, unit_id: str, block_id: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM confirmations WHERE workspace_id=? AND unit_id=? AND block_id=?"
                " AND invalidated_at IS NULL ORDER BY created_at DESC LIMIT 1",
                (wid, unit_id, block_id),
            ).fetchone()
        return _row(row)

    def add_confirmation(self, *, wid: str, unit_id: str, block_id: str, kind: str,
                         fingerprint: str, actor: str, group_id: str | None) -> dict:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE confirmations SET invalidated_at=?, invalid_reason='superseded' "
                "WHERE workspace_id=? AND unit_id=? AND block_id=? AND invalidated_at IS NULL",
                (now_iso(), wid, unit_id, block_id),
            )
            cid = short_id("cf_")
            conn.execute(
                "INSERT INTO confirmations (id, workspace_id, unit_id, block_id, kind,"
                " fingerprint, actor, created_at, group_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (cid, wid, unit_id, block_id, kind, fingerprint, actor, now_iso(), group_id),
            )
            row = conn.execute("SELECT * FROM confirmations WHERE id=?", (cid,)).fetchone()
        return dict(row)

    def invalidate_confirmation(self, wid: str, unit_id: str, block_id: str,
                                reason: str) -> list[dict]:
        with self.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM confirmations WHERE workspace_id=? AND unit_id=? AND block_id=?"
                " AND invalidated_at IS NULL",
                (wid, unit_id, block_id),
            ).fetchall()
            if rows:
                conn.execute(
                    "UPDATE confirmations SET invalidated_at=?, invalid_reason=? "
                    "WHERE workspace_id=? AND unit_id=? AND block_id=? AND invalidated_at IS NULL",
                    (now_iso(), reason, wid, unit_id, block_id),
                )
        return [dict(r) for r in rows]

    def invalidated_confirmations(self, wid: str, unit_id: str, *,
                                  limit: int = 500) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM confirmations WHERE workspace_id=? AND unit_id=?"
                " AND invalidated_at IS NOT NULL ORDER BY invalidated_at DESC LIMIT ?",
                (wid, unit_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def count_confirmations(self, wid: str, unit_id: str) -> int:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM confirmations WHERE workspace_id=? AND unit_id=?"
                " AND invalidated_at IS NULL",
                (wid, unit_id),
            ).fetchone()
        return int(row["n"] if row else 0)

    def count_confirmed_today(self, wid: str) -> int:
        day = now_iso()[:10]
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM confirmations WHERE workspace_id=?"
                " AND substr(created_at, 1, 10)=? AND invalidated_at IS NULL",
                (wid, day),
            ).fetchone()
        return int(row["n"] if row else 0)

    # ---------------- parks ----------------
    def set_park(self, *, wid: str, unit_id: str, block_id: str, parked: bool,
                 reason: str, actor: str, source: str = "manual") -> dict:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO parks (workspace_id, unit_id, block_id, parked, reason, actor,
                                   source, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workspace_id, unit_id, block_id) DO UPDATE SET
                    parked=excluded.parked, reason=excluded.reason,
                    actor=excluded.actor, source=excluded.source,
                    updated_at=excluded.updated_at
                """,
                (wid, unit_id, block_id, int(parked), reason, actor, source, now_iso()),
            )
            row = conn.execute(
                "SELECT * FROM parks WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            ).fetchone()
        return dict(row)

    def get_park(self, wid: str, unit_id: str, block_id: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM parks WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            ).fetchone()
        return _row(row)

    def list_parks(self, wid: str, unit_id: str) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM parks WHERE workspace_id=? AND unit_id=? AND parked=1",
                (wid, unit_id),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------------- jobs ----------------
    def create_job(self, *, wid: str, unit_id: str, kind: str, params: dict,
                   steps: list[dict], actor: str) -> dict:
        jid = short_id("jb_")
        with self.transaction() as conn:
            active = conn.execute(
                "SELECT id FROM jobs WHERE workspace_id=? AND unit_id=?"
                " AND status IN ('queued','running')",
                (wid, unit_id),
            ).fetchone()
            if active:
                from ..domain.errors import Conflict
                raise Conflict("同一单元已有作业在队列或执行中", code="JOB_ALREADY_RUNNING",
                               details={"job": active["id"]})
            conn.execute(
                "INSERT INTO jobs (id, workspace_id, unit_id, kind, status, params_json,"
                " steps_json, result_json, actor, created_at) VALUES (?, ?, ?, ?, 'queued', ?, ?, '{}', ?, ?)",
                (jid, wid, unit_id, kind, json.dumps(params, ensure_ascii=False),
                 json.dumps(steps, ensure_ascii=False), actor, now_iso()),
            )
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        return self._job(row)

    @staticmethod
    def _job(row) -> dict:
        data = dict(row)
        data["params"] = _loads(data.pop("params_json"), {})
        data["steps"] = _loads(data.pop("steps_json"), [])
        data["result"] = _loads(data.pop("result_json"), {})
        return data

    def update_job(self, jid: str, **fields) -> dict | None:
        mapping = {
            "status": "status", "error": "error", "started_at": "started_at",
            "finished_at": "finished_at",
        }
        sets, args = [], []
        for key, column in mapping.items():
            if key in fields:
                sets.append(f"{column}=?")
                args.append(fields[key])
        for key in ("steps", "result", "params"):
            if key in fields:
                sets.append(f"{key}_json=?")
                args.append(json.dumps(fields[key], ensure_ascii=False))
        if not sets:
            return self.get_job(jid)
        args.append(jid)
        with self.db.connect() as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id=?", args)
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        return self._job(row) if row else None

    def get_job(self, jid: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone()
        return self._job(row) if row else None

    def list_jobs(self, wid: str | None = None, limit: int = 50) -> list[dict]:
        with self.db.connect() as conn:
            if wid:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE workspace_id=? ORDER BY created_at DESC LIMIT ?",
                    (wid, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [self._job(r) for r in rows]

    def mark_interrupted_jobs(self) -> int:
        """服务重启：把排队/执行中的作业标为中断，并同步结束它们关联的 AI 提案。

        提案与作业必须一起结算。只改作业的话，提案会永远停在 queued/running，
        同一段再请求时一直 PROPOSAL_BUSY，而且忙碌提案不能通过放弃接口清理。
        没登记 job_id 的在途提案不可能有存活的作业，一并结束。
        """
        with self.transaction() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status='interrupted', finished_at=?,"
                " error='服务重启：作业被中断，请核查后重试' WHERE status IN ('queued','running')",
                (now_iso(),),
            )
            count = cur.rowcount
            conn.execute(
                "UPDATE ai_proposals SET status='failed', error=?, updated_at=?"
                " WHERE status IN ('queued','running')"
                " AND (job_id='' OR job_id IN (SELECT id FROM jobs WHERE status='interrupted'))",
                (INTERRUPTED_PROPOSAL_ERROR, now_iso()),
            )
        return count

    def fail_proposal_for_job(self, job_id: str, error: str) -> int:
        """工作线程异常退出：结束该作业关联且仍未结算的提案，返回更新的行数。"""
        if not job_id:
            return 0
        with self.db.connect() as conn:
            cur = conn.execute(
                "UPDATE ai_proposals SET status='failed', error=?, updated_at=?"
                " WHERE job_id=? AND status IN ('queued','running')",
                (error, now_iso(), job_id),
            )
            return int(cur.rowcount)

    # ---------------- audit ----------------
    @staticmethod
    def _chain_hash(prev: str, row) -> str:
        payload = "\x1f".join([
            prev, str(row["ts"]), str(row["actor"]), str(row["action"]),
            str(row["workspace_id"]), str(row["unit_id"]), str(row["block_id"]),
            str(row["detail_json"]), str(row["result"]),
        ])
        return sha256_text(payload)

    def append_audit(self, *, action: str, actor: str, wid: str = "", unit_id: str = "",
                     block_id: str = "", detail: dict | None = None, result: str = "") -> int:
        """追加审计记录并串入哈希链；只追加，任何路径都不更新或删除审计行。"""
        safe_detail = redact(detail or {})
        detail_json = json.dumps(safe_detail, ensure_ascii=False, sort_keys=True)
        with AUDIT_MIRROR_LOCK:
            # BEGIN IMMEDIATE 串行化并发写入，保证后一条记录接到前一条的链哈希。
            with self.transaction() as conn:
                last = conn.execute(
                    "SELECT chain_hash FROM audit_log WHERE chain_hash!='' ORDER BY id DESC LIMIT 1"
                ).fetchone()
                ts = now_iso()
                values = (ts, actor, action, wid, unit_id, block_id, detail_json, result)
                digest = self._chain_hash(str(last["chain_hash"]) if last else "", {
                    "ts": ts, "actor": actor, "action": action, "workspace_id": wid,
                    "unit_id": unit_id, "block_id": block_id, "detail_json": detail_json,
                    "result": result,
                })
                cur = conn.execute(
                    "INSERT INTO audit_log (ts, actor, action, workspace_id, unit_id, block_id,"
                    " detail_json, result, chain_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (*values, digest),
                )
                audit_id = int(cur.lastrowid)
            # WBS 3.13：事务提交后再写 JSONL 镜像；镜像失败只告警，不能反过来阻断业务。
            # 两步同在本进程锁内完成，完整性校验不会读到「库里有、镜像里还没有」的中间态。
            self._mirror_audit({
                "id": audit_id, "ts": ts, "actor": actor, "action": action,
                "workspace_id": wid, "unit_id": unit_id, "block_id": block_id,
                "detail": safe_detail, "result": result, "chain_hash": digest,
            })
        return audit_id

    def _mirror_audit(self, payload: dict) -> None:
        """把审计行追加到 runtime/audit/<YYYY-MM-DD>.jsonl（只追加，不重写）。"""
        try:
            settings = get_settings()
            settings.audit_dir.mkdir(parents=True, exist_ok=True)
            day = str(payload.get("ts") or now_iso())[:10]
            # ID 区分启用当天较早的历史行和应当镜像的新行。
            marker = settings.audit_dir / ".mirror-start"
            if not marker.exists():
                try:
                    with marker.open("x", encoding="utf-8") as handle:
                        handle.write(f"{day} {payload['id']}\n")
                except FileExistsError:
                    pass
            path = settings.audit_dir / f"{day}.jsonl"
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")
        except Exception as exc:  # noqa: BLE001
            logger.warning("审计 JSONL 镜像写入失败：%s", exc)

    def verify_audit_chain(self) -> dict:
        """校验审计哈希链；被改写或中途删除的记录会在这里断链。"""
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
        prev = ""
        checked = 0
        first_break = None
        for row in rows:
            if not row["chain_hash"]:
                continue  # 哈希链启用前的历史记录不参与校验
            if row["chain_hash"] != self._chain_hash(prev, row):
                first_break = {"id": int(row["id"]), "ts": row["ts"], "action": row["action"]}
                break
            prev = str(row["chain_hash"])
            checked += 1
        return {"ok": first_break is None, "checked": checked, "total": len(rows),
                "first_break": first_break}

    def verify_audit_mirror(self) -> dict:
        """校验 JSONL 镜像与 SQLite 审计行是否一一对应（WBS 3.13）。

        读两端期间持本进程锁，不会撞上 append_audit「库已提交、镜像未追加」的中间态；
        其它进程（脚本、另一个实例）的写入不受这把锁约束，所以发现不一致时先复核，
        只有复核后仍然存在的不一致才当作损坏上报，避免正常审校被误报警。
        """
        with AUDIT_MIRROR_LOCK:
            report = self._verify_audit_mirror_once()
            rechecks = 0
            while not report["ok"] and rechecks < MIRROR_RECHECK_ATTEMPTS - 1:
                time.sleep(MIRROR_RECHECK_DELAY)
                report = self._verify_audit_mirror_once()
                rechecks += 1
            report["rechecks"] = rechecks
            return report

    def _verify_audit_mirror_once(self) -> dict:
        """单遍对账。只比较「已经存在镜像文件」的日期；镜像功能启用前的旧记录计入
        untracked，不视为损坏。缺行、多行或任一字段被改写都会报 first_issue。
        """
        settings = get_settings()
        directory = settings.audit_dir
        with self.db.connect() as conn:
            rows = conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
        db_by_day: dict[str, dict[int, dict]] = {}
        for row in rows:
            day = str(row["ts"] or "")[:10]
            db_by_day.setdefault(day, {})[int(row["id"])] = dict(row)
        paths = sorted(
            path for path in directory.glob("*.jsonl")
            if len(path.stem) == 10 and path.stem[4] == "-" and path.stem[7] == "-"
        ) if directory.exists() else []
        mirror_days = {path.stem for path in paths}
        marker = directory / ".mirror-start"
        start_day, start_id = "", 0
        if marker.exists():
            try:
                parts = marker.read_text(encoding="utf-8").split()
                start_day = parts[0] if parts else ""
                start_id = int(parts[1]) if len(parts) == 2 else 0
            except (OSError, ValueError):
                pass
        if not start_day and mirror_days:
            start_day = min(mirror_days)
        checked = missing = extra = mismatched = 0
        first_issue: dict[str, Any] | None = None

        def issue(kind: str, day: str, audit_id: int | None = None,
                  detail: str = "") -> None:
            nonlocal first_issue
            if first_issue is None:
                first_issue = {"type": kind, "day": day, "id": audit_id, "detail": detail}

        for path in paths:
            day = path.stem
            db_rows = db_by_day.get(day, {})
            seen: set[int] = set()
            try:
                lines = path.read_text(encoding="utf-8").splitlines()
            except (OSError, UnicodeError) as exc:
                issue("unreadable", day, None, str(exc))
                continue
            for line in lines:
                if not line.strip():
                    continue
                checked += 1
                try:
                    payload = json.loads(line)
                    if not isinstance(payload, dict):
                        raise ValueError("audit mirror row must be an object")
                    audit_id = int(payload.get("id"))
                except (TypeError, ValueError):
                    issue("unparsable", day)
                    continue
                row = db_rows.get(audit_id)
                if row is None or audit_id in seen:
                    extra += 1
                    issue("extra" if row is None else "duplicate", day, audit_id)
                    continue
                seen.add(audit_id)
                expected = {
                    "ts": row["ts"], "actor": row["actor"], "action": row["action"],
                    "workspace_id": row["workspace_id"], "unit_id": row["unit_id"],
                    "block_id": row["block_id"], "result": row["result"],
                    "chain_hash": row["chain_hash"],
                }
                actual = {key: payload.get(key) for key in expected}
                detail_ok = (json.dumps(payload.get("detail") or {}, ensure_ascii=False,
                                        sort_keys=True) == (row["detail_json"] or "{}"))
                if actual != expected or not detail_ok:
                    mismatched += 1
                    issue("mismatched", day, audit_id,
                          "detail" if not detail_ok else "fields")
            for audit_id in sorted(set(db_rows) - seen):
                if day == start_day and audit_id < start_id:
                    continue
                missing += 1
                issue("missing", day, audit_id)

        untracked = sum(audit_id < start_id for audit_id in db_by_day.get(start_day, {}))
        for day, ids in db_by_day.items():
            if day in mirror_days:
                continue
            if start_day and day >= start_day:
                # 镜像启用后整份日文件被删除：按缺行处理，而不是当成历史遗留。
                ids = {audit_id: row for audit_id, row in ids.items()
                       if day != start_day or audit_id >= start_id}
                if not ids:
                    continue
                missing += len(ids)
                issue("missing_day", day, None, f"{len(ids)} 条记录无镜像文件")
            else:
                untracked += len(ids)
        return {
            "ok": first_issue is None,
            "checked": checked, "missing": missing, "extra": extra,
            "mismatched": mismatched, "untracked": untracked,
            "days": sorted(mirror_days), "first_issue": first_issue,
        }

    def query_audit(self, *, action: str | None = None, wid: str | None = None,
                    unit_id: str | None = None, block_id: str | None = None,
                    actor: str | None = None, since: str | None = None,
                    until: str | None = None, limit: int = 200,
                    actions: list[str] | None = None, category: str | None = None,
                    job_id: str | None = None) -> list[dict]:
        """按条件倒序查询审计记录；actions 为动作白名单（用于按高敏类别筛选）。"""
        sql = "SELECT * FROM audit_log WHERE 1=1"
        args: list[Any] = []
        for column, value in (("action", action), ("workspace_id", wid), ("unit_id", unit_id),
                              ("block_id", block_id), ("actor", actor)):
            if value:
                sql += f" AND {column}=?"
                args.append(value)
        if actions:
            sql += " AND action IN (%s)" % ",".join("?" for _ in actions)
            args.extend(actions)
        if category:
            # 类别 = 精确动作名 ∪ 前缀匹配；在 SQL 里过滤，保证分页与计数一致。
            exact = actions_for_category(category)
            prefixes = category_prefixes(category)
            clauses = []
            if exact:
                clauses.append("action IN (%s)" % ",".join("?" for _ in exact))
                args.extend(exact)
            for prefix in prefixes:
                clauses.append("action LIKE ?")
                args.append(prefix + ".%")
            if clauses:
                sql += " AND (%s)" % " OR ".join(clauses)
            excluded = category_exclusions(category)
            if excluded:
                sql += " AND action NOT IN (%s)" % ",".join("?" for _ in excluded)
                args.extend(excluded)
        if job_id:
            sql += " AND (detail_json LIKE ? OR detail_json LIKE ?)"
            args.extend([f'%"job": "{job_id}"%', f'%"job_id": "{job_id}"%'])
        if since:
            sql += " AND ts>=?"
            args.append(since)
        if until:
            sql += " AND ts<=?"
            args.append(until)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.db.connect() as conn:
            rows = conn.execute(sql, args).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["detail"] = _loads(item.pop("detail_json"), {})
            out.append(item)
        return out

    def audit_action_counts(self) -> dict[str, int]:
        """各动作出现次数，供审计面板展示可筛选项。"""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT action, COUNT(*) AS n FROM audit_log GROUP BY action ORDER BY action"
            ).fetchall()
        return {str(row["action"]): int(row["n"]) for row in rows}

    def audit_context(self, audit_id: int, before: int = 5, after: int = 5) -> list[dict]:
        """某条审计记录前后的记录（同一 ID 序列），用于查前因后果。"""
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_log WHERE id BETWEEN ? AND ? ORDER BY id",
                (audit_id - before, audit_id + after),
            ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["detail"] = _loads(item.pop("detail_json"), {})
            out.append(item)
        return out

    # ---------------- block marks（M4 人工标记问题） ----------------
    def set_block_mark(self, *, wid: str, unit_id: str, block_id: str, kind: str,
                       note: str, actor: str) -> dict:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO block_marks (workspace_id, unit_id, block_id, kind, note, actor,
                                         created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workspace_id, unit_id, block_id) DO UPDATE SET
                    kind=excluded.kind, note=excluded.note, actor=excluded.actor,
                    updated_at=excluded.updated_at
                """,
                (wid, unit_id, block_id, kind, note, actor, now_iso(), now_iso()),
            )
            row = conn.execute(
                "SELECT * FROM block_marks WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            ).fetchone()
        return dict(row) if row else {}

    def clear_block_mark(self, wid: str, unit_id: str, block_id: str) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "DELETE FROM block_marks WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            )

    def list_block_marks(self, wid: str, unit_id: str) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM block_marks WHERE workspace_id=? AND unit_id=? ORDER BY updated_at",
                (wid, unit_id),
            ).fetchall()
        return [dict(r) for r in rows]

    # ---------------- ai proposals（M4 待处理结果区） ----------------
    def create_proposal(self, *, pid: str, wid: str, unit_id: str, block_id: str, kind: str,
                        endpoint: str, instruction: str, base_rev: int,
                        base_output_version: str, base_draft_sha256: str,
                        lease_generation: int, actor: str) -> dict:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO ai_proposals (id, workspace_id, unit_id, block_id, kind, endpoint,
                                          status, instruction, base_rev, base_output_version,
                                          base_draft_sha256, lease_generation, actor,
                                          created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (pid, wid, unit_id, block_id, kind, endpoint, instruction, base_rev,
                 base_output_version, base_draft_sha256, lease_generation, actor,
                 now_iso(), now_iso()),
            )
            row = conn.execute("SELECT * FROM ai_proposals WHERE id=?", (pid,)).fetchone()
        return self._proposal(row)

    def update_proposal(self, pid: str, **fields) -> dict | None:
        allowed = {"status", "job_id", "result_text", "result_json", "error"}
        sets, args = [], []
        for key in fields:
            if key not in allowed:
                continue
            if key == "result_json":
                sets.append("result_json=?")
                args.append(json.dumps(fields[key], ensure_ascii=False))
            else:
                sets.append(f"{key}=?")
                args.append(fields[key])
        if not sets:
            return self.get_proposal(pid)
        sets.append("updated_at=?")
        args.append(now_iso())
        args.append(pid)
        with self.db.connect() as conn:
            conn.execute(f"UPDATE ai_proposals SET {', '.join(sets)} WHERE id=?", args)
            row = conn.execute("SELECT * FROM ai_proposals WHERE id=?", (pid,)).fetchone()
        return self._proposal(row) if row else None

    @staticmethod
    def _proposal(row) -> dict:
        data = dict(row)
        data["result_json"] = _loads(data.get("result_json"), {})
        return data

    def get_proposal(self, pid: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM ai_proposals WHERE id=?", (pid,)).fetchone()
        return self._proposal(row) if row else None

    def list_proposals(self, wid: str, unit_id: str, *,
                       block_id: str | None = None, status: str | None = None) -> list[dict]:
        sql = "SELECT * FROM ai_proposals WHERE workspace_id=? AND unit_id=?"
        args: list[Any] = [wid, unit_id]
        if block_id:
            sql += " AND block_id=?"
            args.append(block_id)
        if status:
            sql += " AND status=?"
            args.append(status)
        sql += " ORDER BY created_at DESC"
        with self.db.connect() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [self._proposal(r) for r in rows]

    # ---------------- attention events（M5 注意力度量） ----------------
    def add_attention_event(self, *, metric: str, value: float, actor: str = "",
                            context: dict | None = None) -> int:
        with self.db.connect() as conn:
            cur = conn.execute(
                "INSERT INTO attention_events (ts, actor, metric, value, context_json)"
                " VALUES (?, ?, ?, ?, ?)",
                (now_iso(), actor, metric, float(value),
                 json.dumps(context or {}, ensure_ascii=False)),
            )
            return int(cur.lastrowid)

    def attention_summary(self, since: str | None = None) -> list[dict]:
        """按指标聚合（次数、合计、均值、最大值），供试点体检卡使用。"""
        sql = ("SELECT metric, COUNT(*) AS n, SUM(value) AS total, AVG(value) AS avg,"
               " MAX(value) AS peak FROM attention_events")
        args: list[Any] = []
        if since:
            sql += " WHERE ts>=?"
            args.append(since)
        sql += " GROUP BY metric ORDER BY metric"
        with self.db.connect() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def confirmation_metrics(self, since: str | None = None) -> dict:
        """注意力体检卡的服务端派生指标：确认吞吐与「无解释状态失效」。

        「无解释失效」= 确认被作废但没有写失效原因；它应当恒为 0，出现即为口径缺陷。
        """
        confirmed_sql = ("SELECT COUNT(*) AS n, MIN(created_at) AS first, MAX(created_at) AS last"
                         " FROM confirmations WHERE invalidated_at IS NULL")
        invalid_sql = ("SELECT COUNT(*) AS n FROM confirmations"
                       " WHERE invalidated_at IS NOT NULL AND TRIM(COALESCE(invalid_reason, '')) = ''")
        args: list[Any] = []
        invalid_args: list[Any] = []
        if since:
            confirmed_sql += " AND created_at>=?"
            invalid_sql += " AND invalidated_at>=?"
            args.append(since)
            invalid_args.append(since)
        with self.db.connect() as conn:
            confirmed = dict(conn.execute(confirmed_sql, args).fetchone())
            unexplained = int(conn.execute(invalid_sql, invalid_args).fetchone()["n"])
        return {"confirmed": int(confirmed.get("n") or 0),
                "first": confirmed.get("first") or "",
                "last": confirmed.get("last") or "",
                "unexplained": unexplained}

    # ---------------- alignment overrides（M4.3 句组重对齐） ----------------
    def set_alignment_override(self, *, wid: str, unit_id: str, block_id: str, cn_sha256: str,
                               en_count: int, groups: list[dict], method: str, baseline_evidence: str,
                               source_proposal_id: str = "", actor: str = "",
                               en_sha256: str = "") -> dict:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO alignment_overrides (workspace_id, unit_id, block_id, cn_sha256, en_count,
                                                 groups_json, method, source_proposal_id, actor,
                                                 created_at, updated_at, baseline_evidence, en_sha256)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(workspace_id, unit_id, block_id) DO UPDATE SET
                    cn_sha256=excluded.cn_sha256, en_count=excluded.en_count,
                    groups_json=excluded.groups_json, method=excluded.method,
                    source_proposal_id=excluded.source_proposal_id, actor=excluded.actor,
                    updated_at=excluded.updated_at, baseline_evidence=excluded.baseline_evidence,
                    en_sha256=excluded.en_sha256
                """,
                (wid, unit_id, block_id, cn_sha256, int(en_count),
                 json.dumps(groups, ensure_ascii=False), method, source_proposal_id, actor,
                 now_iso(), now_iso(), baseline_evidence, en_sha256),
            )
            row = conn.execute(
                "SELECT * FROM alignment_overrides WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            ).fetchone()
        return self._override(row)

    @staticmethod
    def _override(row) -> dict:
        data = dict(row)
        data["groups"] = _loads(data.pop("groups_json"), [])
        return data

    def get_alignment_override(self, wid: str, unit_id: str, block_id: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM alignment_overrides WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            ).fetchone()
        return self._override(row) if row else None

    def list_alignment_overrides(self, wid: str, unit_id: str) -> list[dict]:
        with self.db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM alignment_overrides WHERE workspace_id=? AND unit_id=? ORDER BY block_id",
                (wid, unit_id),
            ).fetchall()
        return [self._override(r) for r in rows]

    def clear_alignment_override(self, wid: str, unit_id: str, block_id: str) -> int:
        with self.db.connect() as conn:
            cur = conn.execute(
                "DELETE FROM alignment_overrides WHERE workspace_id=? AND unit_id=? AND block_id=?",
                (wid, unit_id, block_id),
            )
            return int(cur.rowcount)

    # ---------------- daily progress ----------------
    def bump_progress(self, wid: str, day: str, delta: int) -> int:
        with self.db.connect() as conn:
            conn.execute(
                """
                INSERT INTO daily_progress (workspace_id, day, confirmed) VALUES (?, ?, ?)
                ON CONFLICT(workspace_id, day) DO UPDATE SET confirmed = confirmed + excluded.confirmed
                """,
                (wid, day, max(0, delta)),
            )
            row = conn.execute(
                "SELECT confirmed FROM daily_progress WHERE workspace_id=? AND day=?", (wid, day)
            ).fetchone()
        return int(row["confirmed"]) if row else 0

    def get_progress(self, wid: str, day: str) -> int:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT confirmed FROM daily_progress WHERE workspace_id=? AND day=?", (wid, day)
            ).fetchone()
        return int(row["confirmed"]) if row else 0

    # ---------------- cache documents ----------------
    def cache_get(self, key: str) -> dict | None:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM cache_documents WHERE key=?", (key,)).fetchone()
        if not row:
            return None
        return _loads(row["payload_json"], None)

    def cache_put(self, key: str, kind: str, payload: dict) -> None:
        with self.db.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO cache_documents (key, kind, payload_json, created_at)"
                " VALUES (?, ?, ?, ?)",
                (key, kind, json.dumps(payload, ensure_ascii=False), now_iso()),
            )

    def cache_clear(self) -> None:
        with self.db.connect() as conn:
            conn.execute("DELETE FROM cache_documents")
