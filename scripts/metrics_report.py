#!/usr/bin/env python3
"""注意力指标汇总（WBS 3.11 / 5.5）：只读打工作台 SQLite，输出 8 项试点体检卡。

用法：
  python3 scripts/metrics_report.py                 # 最近 7 天
  python3 scripts/metrics_report.py --days 30
  python3 scripts/metrics_report.py --since 2026-11-01 --json
  python3 scripts/metrics_report.py --db runtime/workbench.db --all

只读：以 SQLite `mode=ro` 打开，不建表、不迁移、不写任何文件；数据始终在本机。
口径与 src/server/services/attention.py 的 METRICS 单一对应。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from server.db.database import parse_ts  # noqa: E402
from server.services.attention import build_report  # noqa: E402
from server.util import TZ  # noqa: E402


def _connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _summary(conn: sqlite3.Connection, since: str) -> list[dict]:
    sql = ("SELECT metric, COUNT(*) AS n, SUM(value) AS total, AVG(value) AS avg,"
           " MAX(value) AS peak FROM attention_events")
    args: list[str] = []
    if since:
        sql += " WHERE ts>=?"
        args.append(since)
    sql += " GROUP BY metric ORDER BY metric"
    return [dict(row) for row in conn.execute(sql, args).fetchall()]


def _confirmation_stats(conn: sqlite3.Connection, since: str) -> dict:
    confirmed_sql = ("SELECT COUNT(*) AS n, MIN(created_at) AS first, MAX(created_at) AS last"
                     " FROM confirmations WHERE invalidated_at IS NULL")
    invalid_sql = ("SELECT COUNT(*) AS n FROM confirmations"
                   " WHERE invalidated_at IS NOT NULL AND TRIM(COALESCE(invalid_reason, '')) = ''")
    args: list[str] = []
    invalid_args: list[str] = []
    if since:
        confirmed_sql += " AND created_at>=?"
        invalid_sql += " AND invalidated_at>=?"
        args.append(since)
        invalid_args.append(since)
    confirmed = dict(conn.execute(confirmed_sql, args).fetchone())
    return {"confirmed": int(confirmed.get("n") or 0),
            "first": confirmed.get("first") or "", "last": confirmed.get("last") or "",
            "unexplained": int(conn.execute(invalid_sql, invalid_args).fetchone()["n"])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="注意力 8 项指标汇总（只读）")
    parser.add_argument("--db", default="", help="workbench.db 路径；默认读配置")
    parser.add_argument("--days", type=int, default=7, help="统计最近 N 天（默认 7）")
    parser.add_argument("--since", default="", help="显式 ISO 起始时间，覆盖 --days")
    parser.add_argument("--all", action="store_true", help="不做时间过滤")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    args = parser.parse_args(argv)

    db_path = Path(args.db).expanduser() if args.db else None
    if db_path is None:
        from server.config import load_settings

        db_path = load_settings().db_path
    db_path = db_path.resolve()
    if not db_path.is_file():
        print(f"找不到数据库：{db_path}（先启动一次工作台，或显式传 --db）", file=sys.stderr)
        return 2

    if args.since:
        boundary = args.since
    elif args.all:
        boundary = ""
    else:
        boundary = (datetime.now(TZ) - timedelta(days=max(1, args.days))).isoformat()
    if boundary:
        parsed = parse_ts(boundary)
        if parsed is None:
            print(f"时间格式不合法：{boundary}", file=sys.stderr)
            return 2
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TZ)
        boundary = parsed.astimezone(TZ).isoformat()

    conn = _connect(db_path)
    try:
        report = build_report(_summary(conn, boundary),
                              _confirmation_stats(conn, boundary),
                              since=boundary, enabled=True)
    finally:
        conn.close()

    if args.json:
        print(json.dumps(report.model_dump(), ensure_ascii=False, indent=2))
        return 0

    print(f"注意力试点体检卡（本地只读）")
    print(f"数据库：{db_path}")
    print(f"统计区间：{boundary or '全部'}")
    print()
    print(f"{'指标':<28}{'数值':>10}{'单位':<6}{'目标':<10}{'样本':>6}")
    print("-" * 66)
    for row in report.metrics:
        value = "—" if row.value is None else f"{row.value:g}"
        print(f"{row.metric:<28}{value:>10}{row.unit:<6}{row.target:<10}{row.n:>6}")
    print()
    print("口径：avg 看均值、peak 看峰值、total 看累计；state.unexplained / throughput 由确认记录派生。")
    print("数据只写本机 SQLite 与 runtime/logs/metrics.jsonl，零外传。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
