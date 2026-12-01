"""第三轮评审修复的单元级回归用例（2026-11-30）：桥接交付状态分类、运维脚本、
依赖下限、审计镜像校验与作业/提案结算。不依赖真实流水线与 lwa。
"""
from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
import threading
import time
import tomllib
import types
from pathlib import Path

import pytest

from server.db.database import Database
from server.db.repository import Repository
from server.domain.errors import Unprocessable
from server.util import sha256_file

ROOT = Path(__file__).resolve().parents[2]
STALE_REASON = "清单快照与当前状态不一致 delivery.md.manifest.json"


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_test", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# ---------------- P1：台账交付状态分类（桥接） ----------------


class _Book:
    def __init__(self, root: Path):
        self.root = root

    def ledger_dir(self) -> Path:
        return self.root / "ledger"

    def events_path(self) -> Path:
        return self.ledger_dir() / "demo.events.jsonl"

    def structure_path(self) -> Path:
        return self.ledger_dir() / "demo.structure.r1.jsonl"


def _committed_batch(book: _Book) -> dict:
    """一个完好的已提交交付批次：文件与清单同提交登记逐字节一致。"""
    base = book.ledger_dir() / "batches" / "B1"
    base.mkdir(parents=True)
    for name in ("delivery.md", "delivery.docx", "delivery.md.manifest.json", "delivery.docx.manifest.json"):
        (base / name).write_text(name, encoding="utf-8")
    return {
        "_path": str(base / "commit.json"), "purpose": "delivery",
        "files": {name: {"name": name, "sha256": sha256_file(base / name)}
                  for name in ("delivery.md", "delivery.docx")},
        "manifests": [{"purpose": "delivery", "name": name, "sha256": sha256_file(base / name)}
                      for name in ("delivery.md.manifest.json", "delivery.docx.manifest.json")],
    }


def _fake_ledger_modules(monkeypatch, latest, gate):
    manifest = types.ModuleType("ledger_manifest")
    manifest.file_sha256 = lambda path: sha256_file(path)
    batch = types.ModuleType("ledger_batch")

    class BatchError(Exception):
        pass

    batch.BatchError = BatchError
    batch.latest_commit = lambda root, strict=False: latest
    gates = types.ModuleType("ledger_gates")
    gates.delivery_gate_for_book = gate
    for name, module in (("ledger_manifest", manifest), ("ledger_batch", batch), ("ledger_gates", gates)):
        monkeypatch.setitem(sys.modules, name, module)
    return batch


def _bridge():
    from tests.unit.test_bridge_worker import _bridge as load

    return load()


CONTENT_REASON = "U03-P0007: human_review 未通过"
NONE_REASON = "尚无已提交交付批次"


def test_ledger_delivery_state_separates_stale_snapshot_from_corrupt_batch(tmp_path, monkeypatch):
    bridge = _bridge()
    book = _Book(tmp_path)
    latest = _committed_batch(book)
    gate = {"result": (True, [])}
    _fake_ledger_modules(monkeypatch, latest, lambda b, volume=None: gate["result"])

    assert bridge._ledger_delivery_state(None, book, "卷一") == ("ok", [], [])
    # 闸门不通过，但批次自身完好，原因只是清单落后于台账：重建批次即可。
    gate["result"] = (False, [STALE_REASON, "U03-P0007: 产物版本已过期",
                              "U03-P0007: 清单正文偏离台账采用正文"])
    state, reasons, regenerable = bridge._ledger_delivery_state(None, book, "卷一")
    assert state == "stale" and regenerable == reasons
    # 批次文件被改动：不可自动重建，也没有任何原因可推迟。
    (book.ledger_dir() / "batches" / "B1" / "delivery.md").write_text("tampered", encoding="utf-8")
    state, reasons, regenerable = bridge._ledger_delivery_state(None, book, "卷一")
    assert state == "corrupt" and regenerable == []
    assert "批次文件被改动 delivery.md" in reasons
    # 清单缺失、不是交付件，同样按受损处理。
    (book.ledger_dir() / "batches" / "B1" / "delivery.md.manifest.json").unlink()
    state, reasons, regenerable = bridge._ledger_delivery_state(None, book, "卷一")
    assert state == "corrupt" and "批次清单文件缺失 delivery.md.manifest.json" in reasons
    latest["purpose"] = "review"
    assert "最新批次不是正式交付件" in bridge._batch_damage(latest)


def test_ledger_delivery_state_keeps_content_problems_blocking(tmp_path, monkeypatch):
    """重建批次解决不了的原因（块未通过人工核定、仍有未关闭问题）必须继续阻断批准。"""
    bridge = _bridge()
    book = _Book(tmp_path)
    latest = _committed_batch(book)
    gate = {"result": (False, [STALE_REASON, CONTENT_REASON, "U03-P0009: 仍有未关闭问题"])}
    _fake_ledger_modules(monkeypatch, latest, lambda b, volume=None: gate["result"])
    state, reasons, regenerable = bridge._ledger_delivery_state(None, book, "卷三")
    assert state == "blocked" and reasons == gate["result"][1]
    assert regenerable == [STALE_REASON], "内容问题被当成了重建批次就能解决的原因"
    # 认不出的原因一律不推迟（宁严勿宽）。
    assert bridge.is_delivery_drift("清单快照与当前状态不一致 delivery.md.manifest.json")
    assert bridge.is_delivery_drift("U03-P0007: 状态标签与台账不一致")
    assert bridge.is_delivery_drift("缺 U03-P0007, U03-P0008")
    for reason in (CONTENT_REASON, "批次文件被改动 delivery.md", "交付件混用候选 A, B",
                   "U03-P0007: src_fp 已过期", "某条从未见过的新原因: 产物版本已过期也不算"):
        assert not bridge.is_delivery_drift(reason), reason


def test_ledger_delivery_state_reports_missing_and_unreadable_batch(tmp_path, monkeypatch):
    bridge = _bridge()
    book = _Book(tmp_path)
    batch = _fake_ledger_modules(monkeypatch, None, lambda b, volume=None: (False, [NONE_REASON]))
    assert bridge._ledger_delivery_state(None, book, "卷一") == ("none", [NONE_REASON], [NONE_REASON])

    def broken(root, strict=False):
        raise batch.BatchError("commit record unreadable")

    batch.latest_commit = broken
    state, reasons, regenerable = bridge._ledger_delivery_state(None, book, "卷一")
    assert state == "corrupt" and regenerable == []
    assert any("交付批次状态异常" in reason for reason in reasons)
    # 闸门自身抛异常也必须显性失败，不能当成通过或可重建。
    gates = sys.modules["ledger_gates"]
    gates.delivery_gate_for_book = lambda b, volume=None: (_ for _ in ()).throw(RuntimeError("boom"))
    assert bridge._ledger_delivery_state(None, book, "卷一") == ("corrupt", ["交付闸门异常：boom"], [])


def test_ledger_evidence_paths_cover_events_structure_and_batches(tmp_path, monkeypatch):
    bridge = _bridge()
    book = _Book(tmp_path)
    latest = _committed_batch(book)
    _fake_ledger_modules(monkeypatch, latest, lambda b, volume=None: (True, []))
    paths = bridge._ledger_evidence_paths(book)
    assert paths == [str(book.events_path()), str(book.structure_path()),
                     str(book.ledger_dir() / "batches"), latest["_path"]]


# ---------------- P1：暂存脚本不得删除非暂存目录 ----------------


def _fake_repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    for name in ("main.py", "requirements.txt", "pyproject.toml"):
        (root / name).write_text("x", encoding="utf-8")
    (root / "config").mkdir()
    (root / "config" / "workbench.example.toml").write_text("", encoding="utf-8")
    (root / "config" / "workbench.toml").write_text("local", encoding="utf-8")
    (root / "src" / "server").mkdir(parents=True)
    (root / "src" / "server" / "__init__.py").write_text("", encoding="utf-8")
    (root / "src" / "web" / "dist").mkdir(parents=True)
    (root / "src" / "web" / "index.html").write_text("source", encoding="utf-8")
    (root / "src" / "web" / "dist" / "index.html").write_text("built", encoding="utf-8")
    return root


def test_stage_refuses_directories_it_does_not_own_before_deleting_anything(tmp_path):
    stage = _load_script("stage_lwa_source").stage
    root = _fake_repo(tmp_path)

    # 误指向项目内的源码目录：拒绝，目录原样保留。
    with pytest.raises(SystemExit) as exc:
        stage(root / "src" / "web", root)
    assert "项目内" in str(exc.value)
    assert (root / "src" / "web" / "index.html").read_text() == "source"
    with pytest.raises(SystemExit):
        stage(root / "runtime", root)
    with pytest.raises(SystemExit):
        stage(root, root)
    with pytest.raises(SystemExit):
        stage(root.parent, root)

    # 项目外非空、却没有本脚本归属标记的目录：同样拒绝。
    foreign = tmp_path / "elsewhere"
    foreign.mkdir()
    (foreign / "data.db").write_text("keep", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        stage(foreign, root)
    assert "不是本脚本暂存" in str(exc.value)
    assert (foreign / "data.db").read_text() == "keep"


def test_stage_refuses_existing_file_destination_without_touching_it(tmp_path):
    stage = _load_script("stage_lwa_source").stage
    root = _fake_repo(tmp_path)
    dest = tmp_path / "existing-file"
    dest.write_text("keep", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        stage(dest, root)
    assert "不是目录" in str(exc.value)
    assert dest.read_text(encoding="utf-8") == "keep"


def test_stage_validates_sources_before_replacing_the_managed_directory(tmp_path):
    module = _load_script("stage_lwa_source")
    root = _fake_repo(tmp_path)
    dest = module.managed_dest(root)
    assert module.stage(dest, root) == 0
    sentinel = dest / "main.py"
    assert sentinel.read_text() == "x"
    assert module.marker_path(dest).is_file()
    staged = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    assert "config/workbench.toml" not in staged and not any("/dist/" in p for p in staged)

    # 源文件缺失：先报错，已有的暂存目录一个字节都不动。
    (root / "requirements.txt").unlink()
    with pytest.raises(SystemExit) as exc:
        module.stage(dest, root)
    assert "未改动任何目录" in str(exc.value) and "requirements.txt" in str(exc.value)
    assert sentinel.read_text() == "x" and (dest / "requirements.txt").is_file()


def test_stage_replaces_only_marked_directories_and_marks_its_own(tmp_path):
    module = _load_script("stage_lwa_source")
    root = _fake_repo(tmp_path)
    custom = tmp_path / "staging" / "custom-source"
    assert module.stage(custom, root) == 0
    assert (custom / "main.py").is_file() and module.belongs_to_this_tool(custom, root)
    (root / "main.py").write_text("updated", encoding="utf-8")
    assert module.stage(custom, root) == 0 and (custom / "main.py").read_text() == "updated"
    # 标记被抹掉之后，这个非空目录就不再被视为本脚本的暂存目录。
    module.marker_path(custom).unlink()
    with pytest.raises(SystemExit):
        module.stage(custom, root)


# ---------------- P2：部署命令带同一个工作区 ----------------


def test_deploy_passes_the_explicit_workspace_to_every_lwa_command(tmp_path, monkeypatch):
    module = _load_script("deploy_lwa")
    workspace = tmp_path / "lwa-workspace"
    (workspace / "apps").mkdir(parents=True)
    pipeline = tmp_path / "pipeline"
    (pipeline / "3-基础设施" / "src").mkdir(parents=True)
    (pipeline / "3-基础设施" / "src" / "run.py").write_text("", encoding="utf-8")
    recorded = []

    def fake_run(argv, *, capture=False):
        recorded.append(list(argv))
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(module, "run", fake_run)
    monkeypatch.setattr(module, "patch_manifest",
                        lambda app_dir, *, mount_mode, alias=None: recorded.append(("patch", app_dir)))
    monkeypatch.setattr(module, "ensure_env_local",
                        lambda app_dir, config: recorded.append(("env", app_dir)))
    monkeypatch.setattr(module, "workspace_root",
                        lambda explicit: workspace if explicit else tmp_path / "default-workspace")
    monkeypatch.setattr(sys, "argv", ["deploy_lwa.py", "--pipeline", str(pipeline),
                                      "--workspace", str(workspace)])

    assert module.main() == 0
    lwa_commands = [cmd for cmd in recorded if isinstance(cmd, list) and cmd[0] == "lwa"]
    assert [cmd[3] for cmd in lwa_commands] == ["import", "configure", "configure", "restart"]
    assert all(cmd[1:3] == ["--workspace", str(workspace)] for cmd in lwa_commands), lwa_commands
    direct = [cmd for cmd in recorded if isinstance(cmd, tuple)]
    assert direct and all(path == workspace / "apps" / module.INSTANCE_ID for _, path in direct)


def test_deploy_discovers_instance_id_derived_by_lwa(tmp_path):
    """首次导入时 lwa 会按显示名称推导实例 ID，部署脚本要按别名找回目录。"""
    import json

    module = _load_script("deploy_lwa")
    workspace = tmp_path / "ws"
    app = workspace / "apps" / "m5"
    app.mkdir(parents=True)
    (app / "local-web.json").write_text(
        json.dumps({"desiredAlias": "translation-workbench-demo"}), encoding="utf-8")
    requested = workspace / "apps" / "lwa-demo"
    assert module.select_app_dir(requested, workspace, "translation-workbench-demo") == app
    assert module.select_app_dir(requested, workspace, "another-alias") is None


def test_deploy_honours_instance_alias_and_name_options(tmp_path, monkeypatch):
    module = _load_script("deploy_lwa")
    workspace = tmp_path / "lwa-workspace"
    (workspace / "apps").mkdir(parents=True)
    pipeline = tmp_path / "pipeline"
    (pipeline / "3-基础设施" / "src").mkdir(parents=True)
    (pipeline / "3-基础设施" / "src" / "run.py").write_text("", encoding="utf-8")
    recorded = []

    def fake_run(argv, *, capture=False):
        recorded.append(list(argv))
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(module, "run", fake_run)
    monkeypatch.setattr(module, "patch_manifest",
                        lambda app_dir, *, mount_mode, alias=None: recorded.append(("patch", app_dir)))
    monkeypatch.setattr(module, "ensure_env_local",
                        lambda app_dir, config: recorded.append(("env", app_dir)))
    monkeypatch.setattr(module, "workspace_root", lambda explicit: workspace)
    monkeypatch.setattr(sys, "argv", [
        "deploy_lwa.py", "--pipeline", str(pipeline), "--workspace", str(workspace),
        "--mode", "test-write", "--instance", "lwa-demo",
        "--alias", "translation-workbench-demo", "--name", "翻译工作台（M5 可写演示）",
    ])

    assert module.main() == 0
    assert module.INSTANCE_ID == "lwa-demo"
    imported = next(cmd for cmd in recorded if isinstance(cmd, list) and "import" in cmd)
    assert "--name" in imported and "翻译工作台（M5 可写演示）" in imported
    assert "translation-workbench-demo" in imported
    direct = [cmd for cmd in recorded if isinstance(cmd, tuple)]
    assert direct and all(path == workspace / "apps" / "lwa-demo" for _, path in direct)


def test_deploy_new_instance_rebuilds_when_frontend_dist_is_missing(tmp_path, monkeypatch):
    """首次导入只做 restart 不会执行 hostBuild，镜像内没有 dist，首页会 404。"""
    module = _load_script("deploy_lwa")
    workspace = tmp_path / "lwa-workspace"
    (workspace / "apps").mkdir(parents=True)
    pipeline = tmp_path / "pipeline"
    (pipeline / "3-基础设施" / "src").mkdir(parents=True)
    (pipeline / "3-基础设施" / "src" / "run.py").write_text("", encoding="utf-8")
    recorded = []

    def fake_run(argv, *, capture=False):
        recorded.append(list(argv))
        if "import" in argv:
            (workspace / "apps" / "lwa-demo" / "current" / "src" / "web").mkdir(parents=True)
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(module, "run", fake_run)
    monkeypatch.setattr(module, "patch_manifest",
                        lambda app_dir, *, mount_mode, alias=None: recorded.append(("patch", app_dir)))
    monkeypatch.setattr(module, "ensure_env_local",
                        lambda app_dir, config: recorded.append(("env", app_dir)))
    monkeypatch.setattr(module, "workspace_root", lambda explicit: workspace)
    monkeypatch.setattr(sys, "argv", [
        "deploy_lwa.py", "--pipeline", str(pipeline), "--workspace", str(workspace),
        "--mode", "test-write", "--instance", "lwa-demo",
        "--alias", "translation-workbench-demo",
    ])

    assert module.main() == 0
    actions = [cmd[3] for cmd in recorded if isinstance(cmd, list) and cmd[0] == "lwa"]
    assert actions == ["import", "configure", "configure", "rebuild"]


def test_deploy_refuses_a_missing_workspace_instead_of_falling_back(tmp_path, monkeypatch):
    module = _load_script("deploy_lwa")
    pipeline = tmp_path / "pipeline"
    (pipeline / "3-基础设施" / "src").mkdir(parents=True)
    (pipeline / "3-基础设施" / "src" / "run.py").write_text("", encoding="utf-8")
    recorded = []
    monkeypatch.setattr(module, "run", lambda argv, **kw: recorded.append(list(argv)))
    monkeypatch.setattr(module, "workspace_root", lambda explicit: tmp_path / "nowhere")
    monkeypatch.setattr(sys, "argv", ["deploy_lwa.py", "--pipeline", str(pipeline)])
    with pytest.raises(SystemExit) as exc:
        module.main()
    assert "LWA 工作区不存在" in str(exc.value)
    assert not [cmd for cmd in recorded if cmd[0] == "lwa"], "工作区不存在时不应执行任何 lwa 子命令"


# ---------------- P2：依赖下限 ----------------


def _floor(spec: str, name: str) -> tuple[int, ...]:
    match = re.search(re.escape(name) + r">=\s*([0-9][0-9.]*)", spec)
    assert match, f"{name} 没有声明下限：{spec}"
    return tuple(int(part) for part in match.group(1).split("."))


def test_python_docx_floor_is_12_in_both_install_entries():
    """Document.add_comment() 自 python-docx 1.2 才提供；项目与容器两个入口必须同步。"""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert _floor("\n".join(project["project"]["dependencies"]), "python-docx")[:2] >= (1, 2)
    assert _floor((ROOT / "requirements.txt").read_text(encoding="utf-8"), "python-docx")[:2] >= (1, 2)


def test_word_export_fails_clearly_when_python_docx_cannot_write_comments(services_env, monkeypatch, tmp_path):
    from docx.document import Document as DocxDocument

    from server.services.exchange import write_review_docx

    monkeypatch.delattr(DocxDocument, "add_comment")
    ws = services_env["workspaces"].unit(
        services_env["workspaces"].list_workspaces()[0].id, "卷一/章一")
    texts = {block.id: block.en for block in ws.blocks}
    comment = {"block_id": ws.blocks[1].id, "kind": "query_term", "body": "保留吗？",
               "status": "open", "actor": "tester", "id": "cm_1"}
    with pytest.raises(Unprocessable) as exc:
        write_review_docx(ws, texts, [comment], tmp_path / "with-comment.docx")
    assert exc.value.code == "DOCX_COMMENT_UNSUPPORTED"
    assert not (tmp_path / "with-comment.docx").exists()
    # 没有待写批注时不依赖 add_comment，旧环境仍能导出。
    write_review_docx(ws, texts, [], tmp_path / "plain.docx")
    assert (tmp_path / "plain.docx").is_file()


# ---------------- P2：备份演练不参与备份轮转 ----------------


def test_drill_without_keeping_backup_leaves_existing_restore_points_alone(tmp_path):
    drill = _load_script("backup_restore_drill").drill
    db = Database(tmp_path / "workbench.db")
    db.initialize()
    backup_dir = tmp_path / "backups"
    first = db.backup(backup_dir, keep=2)
    time.sleep(0.01)
    second = db.backup(backup_dir, keep=2)
    existing = sorted(path.name for path in backup_dir.iterdir())
    assert first is not None and second is not None and len(existing) == 2

    report = drill(db.path, backup_dir=backup_dir, keep_backup=False, keep=2)
    assert report["ok"] is True and report["problems"] == [] and report["backup"] == ""
    assert sorted(path.name for path in backup_dir.iterdir()) == existing, \
        "不保留新备份的演练动了常规备份目录里的恢复点"


# ---------------- P2：审计镜像校验 ----------------


def test_audit_verification_waits_for_an_append_that_is_still_in_flight(services_env, monkeypatch):
    """库已提交、JSONL 还没追加：校验不能插在两步之间读，否则正常写入被判成 missing。"""
    repo = services_env["repo"]
    entered, release = threading.Event(), threading.Event()
    real_mirror = repo._mirror_audit

    def slow_mirror(row):
        entered.set()
        assert release.wait(5)
        real_mirror(row)

    monkeypatch.setattr(repo, "_mirror_audit", slow_mirror)
    writer = threading.Thread(target=repo.append_audit, kwargs={"action": "draft.put", "actor": "a"})
    writer.start()
    assert entered.wait(5)
    result: dict = {}
    verifier = threading.Thread(target=lambda: result.update(repo.verify_audit_mirror()))
    verifier.start()
    time.sleep(0.2)
    assert verifier.is_alive(), "校验没有等在途写入完成就下了结论"
    release.set()
    writer.join(5)
    verifier.join(5)
    assert result["ok"] is True and result["checked"] == 1


def test_audit_verification_rechecks_before_reporting_a_mismatch(services_env, monkeypatch):
    repo = services_env["repo"]
    repo.append_audit(action="draft.put", actor="a")
    once = repo._verify_audit_mirror_once
    attempts = []

    def flaky():
        attempts.append(1)
        if len(attempts) == 1:
            # 模拟另一个进程恰在「提交库 → 追加镜像」之间被读到。
            return {"ok": False, "checked": 0, "missing": 1, "extra": 0, "mismatched": 0,
                    "untracked": 0, "days": [], "first_issue": {"type": "missing"}}
        return once()

    monkeypatch.setattr(repo, "_verify_audit_mirror_once", flaky)
    report = repo.verify_audit_mirror()
    assert report["ok"] is True and report["rechecks"] == 1 and len(attempts) == 2
    # 真损坏：复核后仍然存在，照常上报，不会被复核吞掉。
    monkeypatch.setattr(repo, "_verify_audit_mirror_once", lambda: {
        "ok": False, "checked": 1, "missing": 0, "extra": 0, "mismatched": 1, "untracked": 0,
        "days": [], "first_issue": {"type": "mismatched"}})
    report = repo.verify_audit_mirror()
    assert report["ok"] is False and report["rechecks"] == 2 and report["first_issue"]["type"] == "mismatched"


# ---------------- P2：作业与提案同生同灭 ----------------


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "review3.db")
    db.initialize()
    return Repository(db)


def _proposal(repo, pid, job_id=""):
    repo.create_proposal(pid=pid, wid="w", unit_id="u", block_id="b", kind="gap_fill",
                         endpoint="test", instruction="", base_rev=0, base_output_version="ov",
                         base_draft_sha256="x", lease_generation=0, actor="a")
    repo.update_proposal(pid, status="queued", job_id=job_id)


def test_interrupted_jobs_fail_their_proposals(repo):
    job = repo.create_job(wid="w", unit_id="u", kind="ai_proposal", params={}, steps=[], actor="a")
    _proposal(repo, "pr_with_job", job["id"])
    _proposal(repo, "pr_without_job")
    settled = repo.create_proposal(
        pid="pr_done", wid="w", unit_id="u", block_id="b", kind="gap_fill", endpoint="test",
        instruction="", base_rev=0, base_output_version="ov", base_draft_sha256="x",
        lease_generation=0, actor="a")
    repo.update_proposal("pr_done", status="pending_review", job_id="older")
    assert settled is not None

    assert repo.mark_interrupted_jobs() == 1
    assert repo.get_job(job["id"])["status"] == "interrupted"
    for pid in ("pr_with_job", "pr_without_job"):
        row = repo.get_proposal(pid)
        assert row["status"] == "failed" and "中断" in row["error"]
    assert repo.get_proposal("pr_done")["status"] == "pending_review", "已返回结果的提案不受影响"
    assert repo.mark_interrupted_jobs() == 0

    # 工作线程异常退出：只结束该作业关联、且仍未结算的提案。
    again = repo.create_job(wid="w", unit_id="u", kind="ai_proposal", params={}, steps=[], actor="a")
    _proposal(repo, "pr_crashed", again["id"])
    assert repo.fail_proposal_for_job(again["id"], "作业线程异常") == 1
    assert repo.fail_proposal_for_job(again["id"], "作业线程异常") == 0
    assert repo.get_proposal("pr_crashed")["status"] == "failed"
    assert repo.fail_proposal_for_job("", "x") == 0


def test_sha256_sentences_changes_on_reorder_and_boundary():
    from server.util import sha256_sentences

    assert sha256_sentences(["A.", "B."]) != sha256_sentences(["B.", "A."])
    assert sha256_sentences(["A. B."]) != sha256_sentences(["A.", "B."])
    assert sha256_sentences(["A.", "B."]) == sha256_sentences(["A.", "B."])
    assert sha256_sentences([]) == hashlib.sha256(b"[]").hexdigest()
