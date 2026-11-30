"""Repository 层：SQL 只在这里出现，业务层不写 SQL。

所有写表带 workspace_id；确认/决策/批注/草稿均按稳定块 ID 绑定，
不依赖展示序号，防止前部插入块后记录顺移错位（不变量 I-02）。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterable

from ..util import now_iso, short_id
from .database import Database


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
        with self.db.connect() as conn:
            cur = conn.execute(
                "UPDATE jobs SET status='interrupted', finished_at=?,"
                " error='服务重启：作业被中断，请核查后重试' WHERE status IN ('queued','running')",
                (now_iso(),),
            )
            return cur.rowcount

    # ---------------- audit ----------------
    def append_audit(self, *, action: str, actor: str, wid: str = "", unit_id: str = "",
                     block_id: str = "", detail: dict | None = None, result: str = "") -> int:
        with self.db.connect() as conn:
            cur = conn.execute(
                "INSERT INTO audit_log (ts, actor, action, workspace_id, unit_id, block_id,"
                " detail_json, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (now_iso(), actor, action, wid, unit_id, block_id,
                 json.dumps(detail or {}, ensure_ascii=False), result),
            )
            return int(cur.lastrowid)

    def query_audit(self, *, action: str | None = None, wid: str | None = None,
                    unit_id: str | None = None, block_id: str | None = None,
                    actor: str | None = None, since: str | None = None,
                    until: str | None = None, limit: int = 200) -> list[dict]:
        sql = "SELECT * FROM audit_log WHERE 1=1"
        args: list[Any] = []
        for column, value in (("action", action), ("workspace_id", wid), ("unit_id", unit_id),
                              ("block_id", block_id), ("actor", actor)):
            if value:
                sql += f" AND {column}=?"
                args.append(value)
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
