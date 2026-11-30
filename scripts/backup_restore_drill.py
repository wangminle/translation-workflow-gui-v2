#!/usr/bin/env python3
"""数据库备份恢复演练（WBS 5.5）：在线备份 → 还原到临时库 → 全表计数与审计哈希链核对。

绝不写生产库：还原目标是临时目录里的新文件，演练结束即删除；生产库全程只读。
默认使用配置里的 backup_dir（runtime/backups），并像每日备份一样滚动保留 30 份。

用法：
  python3 scripts/backup_restore_drill.py                     # 演练并保留本次备份
  python3 scripts/backup_restore_drill.py --backup runtime/backups/workbench-xxx.db
  python3 scripts/backup_restore_drill.py --no-keep-backup --json
退出码：0 全部一致；1 有任何不一致。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from server.db import Repository  # noqa: E402
from server.db.database import Database  # noqa: E402

# 私有资产（3.13 第 3 条）：无法由流水线文件重建，必须靠备份，因此逐表核对。
TABLES = [
    "workspaces", "positions", "drafts", "draft_history", "decisions", "comments",
    "confirmations", "parks", "jobs", "audit_log", "cache_documents", "daily_progress",
    "block_marks", "ai_proposals", "attention_events", "alignment_overrides",
]


def _counts(db: Database) -> dict[str, int]:
    with db.connect() as conn:
        missing = {name for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        return {table: int(conn.execute(f'SELECT COUNT(*) AS n FROM "{table}"').fetchone()["n"])
                for table in TABLES if table in missing}


def _schema_version(db: Database) -> int:
    with db.connect() as conn:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _integrity(db: Database) -> str:
    with db.connect() as conn:
        return str(conn.execute("PRAGMA integrity_check").fetchone()[0])


def drill(db_path: str | Path, *, backup_dir: str | Path | None = None,
          backup: str | Path | None = None, keep_backup: bool = True,
          keep: int = 30) -> dict:
    """执行一次演练，返回结构化结果（不抛异常，失败信息放 problems）。"""
    source = Path(db_path).expanduser().resolve()
    result: dict = {"db": str(source), "ok": False, "problems": [], "backup": "",
                    "tables": {}, "audit": {}, "schema_version": 0}
    if not source.is_file():
        result["problems"].append(f"数据库不存在：{source}")
        return result

    live = Database(source)
    before_integrity = _integrity(live)
    if before_integrity != "ok":
        result["problems"].append(f"生产库 integrity_check 失败：{before_integrity}")
        return result
    live_counts = _counts(live)
    live_version = _schema_version(live)
    result["schema_version"] = live_version

    chosen = Path(backup).expanduser().resolve() if backup else None
    snapshot_dir: Path | None = None
    if chosen is None:
        if keep_backup:
            target_dir = Path(backup_dir).expanduser().resolve() if backup_dir else None
            if target_dir is None:
                from server.config import load_settings

                target_dir = Path(load_settings().backup_dir).resolve()
        else:
            # 不保留本次备份的演练不进常规备份目录：备份目录已到保留上限时，
            # Database.backup 的滚动清理会先删掉一份本来可用的恢复点，而演练结束时新备份
            # 又被删掉。快照放临时目录，就不参与轮转。
            snapshot_dir = Path(tempfile.mkdtemp(prefix="workbench-drill-backup-"))
            target_dir = snapshot_dir
        created = live.backup(target_dir, keep=keep)
        if created is None:
            result["problems"].append("在线备份未生成（数据库为空？）")
            return result
        chosen = Path(created).resolve()
        result["backup_created"] = True
    if not chosen.is_file():
        result["problems"].append(f"备份文件不存在：{chosen}")
        return result
    result["backup"] = str(chosen)

    scratch = Path(tempfile.mkdtemp(prefix="workbench-drill-"))
    restored_path = scratch / "restored.db"
    try:
        Database(restored_path).restore_from(chosen)
        restored = Database(restored_path)
        integrity = _integrity(restored)
        if integrity != "ok":
            result["problems"].append(f"还原库 integrity_check 失败：{integrity}")
        restored_version = _schema_version(restored)
        if restored_version != live_version:
            result["problems"].append(
                f"schema 版本不一致：备份 {restored_version} / 生产 {live_version}")
        restored_counts = _counts(restored)
        for table, count in live_counts.items():
            restored_count = int(restored_counts.get(table, 0))
            result["tables"][table] = {"live": count, "restored": restored_count,
                                       "ok": count == restored_count}
            if count != restored_count:
                result["problems"].append(
                    f"表 {table} 记录数不一致：生产 {count} / 还原 {restored_count}")
        audit = Repository(restored).verify_audit_chain()
        result["audit"] = audit
        if not audit.get("ok"):
            result["problems"].append(f"还原库审计哈希链断链：{audit.get('first_break')}")
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        if snapshot_dir is not None:
            shutil.rmtree(snapshot_dir, ignore_errors=True)
            result["backup"] = ""
        elif result.get("backup_created") and not keep_backup:
            chosen.unlink(missing_ok=True)
            result["backup"] = ""

    result["ok"] = not result["problems"]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="数据库备份恢复演练（只写临时还原库）")
    parser.add_argument("--db", default="", help="workbench.db 路径；默认读配置")
    parser.add_argument("--backup-dir", default="", help="备份目录；默认读配置的 backup_dir")
    parser.add_argument("--backup", default="", help="指定已有备份文件（不新建备份）")
    parser.add_argument("--no-keep-backup", action="store_true",
                        help="快照放临时目录：不进备份目录，也不参与滚动清理")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    db_path = args.db
    if not db_path:
        from server.config import load_settings

        db_path = str(load_settings().db_path)
    report = drill(db_path, backup_dir=args.backup_dir or None, backup=args.backup or None,
                   keep_backup=not args.no_keep_backup)

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    print("数据库备份恢复演练")
    print(f"生产库：{report['db']}")
    print(f"备份件：{report['backup'] or '—'}")
    print(f"schema 版本：{report.get('schema_version')}")
    print()
    print(f"{'表':<22}{'生产':>8}{'还原':>8}  结果")
    print("-" * 48)
    for table, row in report["tables"].items():
        print(f"{table:<22}{row['live']:>8}{row['restored']:>8}  {'ok' if row['ok'] else '不一致'}")
    audit = report.get("audit") or {}
    print()
    print(f"审计哈希链：{'ok' if audit.get('ok') else '断链'}（校验 {audit.get('checked', 0)} 条）")
    if report["problems"]:
        print()
        print("问题：")
        for problem in report["problems"]:
            print(f"  - {problem}")
        return 1
    print()
    print("全部一致：备份可恢复私有资产，生产库全程未被写入。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
