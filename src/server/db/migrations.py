"""SQLite Schema 迁移（WAL）。迁移按版本顺序执行，只增不改。"""
from __future__ import annotations

import sqlite3

MIGRATIONS: list[tuple[int, list[str]]] = [
    (
        1,
        [
            """
            CREATE TABLE IF NOT EXISTS workspaces (
                id TEXT PRIMARY KEY,
                path TEXT NOT NULL UNIQUE,
                book_slug TEXT NOT NULL DEFAULT '',
                book_name TEXT NOT NULL DEFAULT '',
                track TEXT NOT NULL DEFAULT '',
                batch_kind TEXT NOT NULL DEFAULT 'unknown',
                readonly INTEGER NOT NULL DEFAULT 1,
                meta_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL,
                last_opened_at TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS positions (
                workspace_id TEXT PRIMARY KEY,
                unit_id TEXT NOT NULL DEFAULT '',
                unit_name TEXT NOT NULL DEFAULT '',
                block_id TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                FOREIGN KEY (workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS drafts (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                text TEXT NOT NULL,
                rev INTEGER NOT NULL DEFAULT 1,
                base_rev INTEGER NOT NULL DEFAULT 0,
                base_output_version TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE (workspace_id, unit_id, block_id)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS draft_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                text TEXT NOT NULL,
                rev INTEGER NOT NULL,
                base_output_version TEXT NOT NULL DEFAULT '',
                archived_at TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT ''
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS decisions (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                opinion_id TEXT NOT NULL,
                action TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                replacement TEXT,
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                UNIQUE (workspace_id, unit_id, block_id, opinion_id)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS comments (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                body TEXT NOT NULL,
                anchor_text TEXT NOT NULL DEFAULT '',
                sentence_no INTEGER,
                parent_id TEXT,
                status TEXT NOT NULL DEFAULT 'open',
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                resolved_at TEXT,
                resolved_by TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS confirmations (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                kind TEXT NOT NULL DEFAULT 'single',
                fingerprint TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                invalidated_at TEXT,
                invalid_reason TEXT,
                group_id TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_confirmations_block "
            "ON confirmations(workspace_id, unit_id, block_id, invalidated_at)",
            """
            CREATE TABLE IF NOT EXISTS parks (
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                parked INTEGER NOT NULL DEFAULT 1,
                reason TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL,
                PRIMARY KEY (workspace_id, unit_id, block_id)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'queued',
                params_json TEXT NOT NULL DEFAULT '{}',
                steps_json TEXT NOT NULL DEFAULT '[]',
                result_json TEXT NOT NULL DEFAULT '{}',
                error TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL,
                workspace_id TEXT NOT NULL DEFAULT '',
                unit_id TEXT NOT NULL DEFAULT '',
                block_id TEXT NOT NULL DEFAULT '',
                detail_json TEXT NOT NULL DEFAULT '{}',
                result TEXT NOT NULL DEFAULT ''
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS cache_documents (
                key TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS daily_progress (
                workspace_id TEXT NOT NULL,
                day TEXT NOT NULL,
                confirmed INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (workspace_id, day)
            )
            """,
        ],
    ),
    (
        2,
        [
            "ALTER TABLE parks ADD COLUMN source TEXT NOT NULL DEFAULT 'manual'",
            "CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts)",
            "CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(workspace_id, unit_id, status)",
        ],
    ),
    (
        3,
        [
            # 裁决绑定意见内容与基底版本；重新评审后同 ID 的新意见不得沿用旧裁决。
            "ALTER TABLE decisions ADD COLUMN opinion_sha256 TEXT NOT NULL DEFAULT ''",
        ],
    ),
    (
        4,
        [
            # M4：人工标记的段落问题。只有显式标记过的段落才浮现 AI 补译入口。
            """
            CREATE TABLE IF NOT EXISTS block_marks (
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (workspace_id, unit_id, block_id)
            )
            """,
            # M4：AI 结果只进提案区，永不直写草稿；绑定发起时的草稿版本与基底版本，
            # 迟到结果按版本比对转入待处理区。
            """
            CREATE TABLE IF NOT EXISTS ai_proposals (
                id TEXT PRIMARY KEY,
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                job_id TEXT NOT NULL DEFAULT '',
                kind TEXT NOT NULL,
                endpoint TEXT NOT NULL DEFAULT 'test',
                status TEXT NOT NULL DEFAULT 'queued',
                instruction TEXT NOT NULL DEFAULT '',
                base_rev INTEGER NOT NULL DEFAULT 0,
                base_output_version TEXT NOT NULL DEFAULT '',
                base_draft_sha256 TEXT NOT NULL DEFAULT '',
                lease_generation INTEGER NOT NULL DEFAULT 0,
                result_text TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL DEFAULT '{}',
                error TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_ai_proposals_unit "
            "ON ai_proposals(workspace_id, unit_id, status)",
            # M5：注意力指标只写本机日志表，零外传。
            """
            CREATE TABLE IF NOT EXISTS attention_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                actor TEXT NOT NULL DEFAULT '',
                metric TEXT NOT NULL,
                value REAL NOT NULL,
                context_json TEXT NOT NULL DEFAULT '{}'
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_attention_ts ON attention_events(ts)",
            "CREATE INDEX IF NOT EXISTS idx_audit_action ON audit_log(action)",
        ],
    ),
    (
        5,
        [
            # 审计记录哈希链：每条记录带上前一条的链哈希，事后篡改或删除可被检出。
            "ALTER TABLE audit_log ADD COLUMN chain_hash TEXT NOT NULL DEFAULT ''",
        ],
    ),
    (
        6,
        [
            # M4.3：人工确认的句组对齐覆盖。绑定中文指纹与英文句数，文本再变即自动回到待核验。
            """
            CREATE TABLE IF NOT EXISTS alignment_overrides (
                workspace_id TEXT NOT NULL,
                unit_id TEXT NOT NULL,
                block_id TEXT NOT NULL,
                cn_sha256 TEXT NOT NULL,
                en_count INTEGER NOT NULL,
                groups_json TEXT NOT NULL,
                method TEXT NOT NULL DEFAULT 'manual',
                source_proposal_id TEXT NOT NULL DEFAULT '',
                actor TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (workspace_id, unit_id, block_id)
            )
            """,
        ],
    ),
    (
        7,
        ["ALTER TABLE alignment_overrides ADD COLUMN baseline_evidence TEXT NOT NULL DEFAULT ''"],
    ),
    (
        8,
        [
            # 人工确认的句组绑定确认时的「有效英文句列」指纹。只认句数的话，审校人把两句
            # 对调后旧覆盖仍是 ok，并按旧 E 号给中文句配上错误的英文句。
            "ALTER TABLE alignment_overrides ADD COLUMN en_sha256 TEXT NOT NULL DEFAULT ''",
        ],
    ),
]


def current_version(conn: sqlite3.Connection) -> int:
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def migrate(conn: sqlite3.Connection) -> int:
    version = current_version(conn)
    for target, statements in MIGRATIONS:
        if target <= version:
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            for sql in statements:
                conn.execute(sql)
            conn.execute(f"PRAGMA user_version = {int(target)}")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        version = target
    return version
