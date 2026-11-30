"""WBS 5.5 运维脚本：注意力汇总与数据库备份恢复演练。

脚本以子进程执行真实入口（与操作手册命令一致），只碰临时目录里的库与备份。
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from server.db import Repository
from server.db.database import Database

ROOT = Path(__file__).resolve().parents[2]


def _seed(tmp_path: Path) -> Path:
    path = tmp_path / "workbench.db"
    db = Database(path)
    db.initialize()
    repo = Repository(db)
    repo.upsert_workspace(wid="w1", path=str(tmp_path / "7-成果输出" / "批次"),
                          book_slug="kuaile", book_name="快乐之源", track="ledger",
                          batch_kind="production", readonly=False, meta={})
    repo.add_confirmation(wid="w1", unit_id="卷一/章一", block_id="P0001",
                          kind="single", fingerprint="f1", actor="tester", group_id=None)
    repo.append_audit(action="draft.put", actor="tester", wid="w1",
                      unit_id="卷一/章一", block_id="P0001", detail={"rev": 1})
    repo.add_attention_event(metric="space.ratio", value=79, actor="tester",
                             context={"viewport": "1440x900"})
    return path


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=ROOT, capture_output=True, text=True,
                          timeout=120)


def test_backup_restore_drill_reports_all_tables_and_audit_chain(tmp_path):
    db = _seed(tmp_path)
    proc = _run("scripts/backup_restore_drill.py", "--db", str(db),
                "--backup-dir", str(tmp_path / "backups"), "--no-keep-backup", "--json")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(proc.stdout)
    assert report["ok"] is True and report["problems"] == []
    assert report["tables"]["workspaces"]["restored"] == 1
    assert report["tables"]["audit_log"]["restored"] == 1
    assert report["audit"]["ok"] is True and report["audit"]["checked"] >= 1
    # --no-keep-backup：演练后不留本次新建的备份。
    assert report["backup"] == ""


def test_backup_restore_drill_detects_tampered_backup(tmp_path):
    db = _seed(tmp_path)
    tampered = tmp_path / "tampered.db"
    tampered.write_bytes(db.read_bytes())
    conn = sqlite3.connect(tampered)
    conn.execute("DELETE FROM drafts")
    conn.execute("DELETE FROM workspaces")
    conn.commit()
    conn.close()
    proc = _run("scripts/backup_restore_drill.py", "--db", str(db),
                "--backup", str(tampered), "--json")
    assert proc.returncode == 1
    report = json.loads(proc.stdout)
    assert report["ok"] is False and any("workspaces" in p for p in report["problems"])


def test_metrics_report_prints_eight_metrics_and_derived_card(tmp_path):
    db = _seed(tmp_path)
    proc = _run("scripts/metrics_report.py", "--db", str(db), "--all", "--json")
    assert proc.returncode == 0, proc.stderr + proc.stdout
    report = json.loads(proc.stdout)
    assert len(report["metrics"]) == 8
    rows = {row["metric"]: row for row in report["metrics"]}
    assert rows["space.ratio"]["value"] == 79 and rows["space.ratio"]["n"] == 1
    assert rows["state.unexplained"]["value"] == 0
    assert rows["throughput.blocks_per_hour"]["value"] is not None
