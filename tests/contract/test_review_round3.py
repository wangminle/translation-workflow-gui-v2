"""第三轮评审修复的回归用例（2026-11-30）：网关白名单、AI 提案基线、生产闸门复验、
发布门禁与批准、正式件下载、句组覆盖与 Word 往返。

每条用例对应一条评审意见，断言的是「修复前会出错的那一步」。全部离线：引擎、门禁工具与
交付批次都由假件代替，重点验证纪律而不是工具输出。
"""
from __future__ import annotations

import re
import shutil
import time
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from server.gateway.adapters import WorkspaceScanner
from server.gateway.runner import CommandResult, EngineGateway
from server.services.production_gate import get_production_gate
from tests.contract.test_ai_proposals import _install as _install_ai
from tests.contract.test_ai_proposals import _mark, _unit, _wait_job
from tests.contract.test_commit_chain import FakeManual, prepare_confirmations, wait_job
from tests.contract.test_exchange import _external_docx
from tests.contract.test_release_gate import _approve, _install, _run_gate

BASE = "/api/v1/workspaces/{wid}"
UNIT = BASE + "/units/卷一/章一"
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _base(client):
    return BASE.format(wid=client.wid)


def _status(client, **params):
    return client.get(_base(client) + "/release/status", params={"target": "卷一"}).json()


# ---------------- P1：网关白名单 ----------------


def test_release_gate_approve_flags_pass_the_real_gateway_check(tmp_path, monkeypatch):
    """批准用例以前替换了 run_tool()，没经过白名单；这里走真实 run_tool 的参数校验。"""
    import subprocess

    from server.config import Settings
    from server.domain.errors import Forbidden

    pipeline = tmp_path / "pipeline"
    (pipeline / "3-基础设施" / "src").mkdir(parents=True)
    (pipeline / "3-基础设施" / "src" / "run.py").write_text('APP_VERSION = "V0.3.2"\n')
    (pipeline / "3-基础设施" / "src" / "manual_revision.py").write_text("")
    managed = pipeline / "3-基础设施" / ".venv" / "bin"
    managed.mkdir(parents=True)
    (managed / "python").touch()
    prod = pipeline / "7-成果输出"
    settings = Settings(repo_root=tmp_path, pipeline_root=pipeline, output_roots=[prod],
                        db_path=tmp_path / "db.sqlite", exports_dir=tmp_path / "exports")
    gateway = EngineGateway(settings)
    batch = prod / "20261130-批次"
    (batch / "卷一" / "章一").mkdir(parents=True)
    captured = {}

    class Completed:
        returncode = 0
        stdout = "已写入批准记录"
        stderr = ""

    def fake_run(argv, **kwargs):
        captured["argv"] = argv
        return Completed()

    monkeypatch.setattr(subprocess, "run", fake_run)
    args = ["--book=demo", "--volume=卷一", "approve",
            "--approver=核定人甲", "--basis=K–T 列已复核"]
    result = gateway.run_tool("release_gate", args, book_slug="demo", output_root=batch,
                              mode="production", writable=True)
    assert result.ok and captured["argv"][1:] == ["src/release_gate.py", *args]
    # 两个自由文本参数只随 approve 子命令放行；别的工具与子命令仍然拒绝。
    for tool, bad in (("release_gate", ["--book=demo", "--volume=卷一", "check", "--approver=x"]),
                      ("release_gate", ["--book=demo", "--volume=卷一", "check", "--basis=x"]),
                      ("ledger_cli", ["--book=demo", "batch", "commit", "--approver=x"])):
        try:
            EngineGateway.tool_argv(tool, bad)
        except Forbidden:
            continue
        raise AssertionError(f"白名单外参数未被拒绝：{tool} {bad}")


# ---------------- P1：AI 提案 ----------------


def test_adopt_refuses_a_result_computed_before_a_later_human_edit(client, monkeypatch):
    """I-08：AI 作业先完成、人工随后改同一段。存储状态仍是 pending_review，乐观锁也会放行，
    必须按提案绑定的基线拦住旧结果。"""
    original = "The third paragraph stays short and closes the section."
    preview = original.replace("short", "brief")
    _install_ai(monkeypatch, client, gap={"old": "short", "new": "brief", "preview": preview})
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"])
    resp = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "old_text": "short"})
    assert resp.status_code == 200, resp.text
    job = _wait_job(client, resp.json()["job_id"])
    assert job["status"] == "succeeded" and job["result"]["stale"] is False
    pid = resp.json()["id"]

    human = original.replace("short", "concise")
    saved = client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": human, "base_rev": 0, "base_output_version": block["output_version"]})
    assert saved.status_code == 200, saved.text
    listed = client.get(unit_url + "/proposals").json()[0]
    assert listed["status"] == "pending_review" and listed["still_current"] is False

    adopt_url = unit_url + f"/proposals/{pid}/adopt"
    refused = client.post(adopt_url, json={"base_rev": 1, "base_output_version": block["output_version"]})
    assert refused.status_code == 422, refused.text
    assert refused.json()["error"]["code"] == "PROPOSAL_STALE_EDIT_REQUIRED"
    assert client.get(unit_url + "/drafts").json()[0]["text"] == human, "人工的第二版草稿被旧 AI 结果覆盖"
    assert client.get(unit_url + "/proposals").json()[0]["status"] == "stale"
    merged = human.replace("closes", "ends")
    ok = client.post(adopt_url, json={"base_rev": 1, "base_output_version": block["output_version"],
                                      "edited_text": merged})
    assert ok.status_code == 200 and ok.json()["draft"]["text"] == merged


def test_production_endpoint_is_rechecked_right_before_the_manuscript_leaves(client, monkeypatch):
    """WBS 4.2：入队时鉴权过不代表执行时仍解锁。重新上锁、解锁到期、管理员关闭开关三种情况
    都必须在稿件发出前拦住。"""
    from server.services.ai import get_ai_service
    from server.services.jobs import JobService

    calls = _install_ai(monkeypatch, client, gap={"old": "short", "new": "brief", "preview": "x"})
    monkeypatch.setattr(JobService, "enqueue", lambda self, job_id: None)   # 作业停在队列里，由用例决定何时执行
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"])
    client.app_settings.ai_production_endpoint = True
    status = client.get(BASE.format(wid=client.wid) + "/ai/endpoint").json()
    assert client.post(BASE.format(wid=client.wid) + "/ai/endpoint/unlock", json={
        "confirm_phrase": status["confirm_phrase"], "reason": "测试", "unlock_minutes": 5}).status_code == 200

    def enqueue_one():
        resp = client.post(unit_url + "/proposals", json={
            "block_id": block["id"], "kind": "gap_fill", "instruction": "x",
            "old_text": "short", "endpoint": "production"})
        assert resp.status_code == 200, resp.text
        return resp.json()["job_id"]

    def run_by_hand(job_id):
        from server.db import get_database
        from server.db.repository import Repository

        get_ai_service().run_job(Repository(get_database()).get_job(job_id))
        return client.get(f"/api/v1/jobs/{job_id}").json()

    # 1) 入队后操作人重新锁定正式端点。
    job_id = enqueue_one()
    assert client.post(BASE.format(wid=client.wid) + "/ai/endpoint/lock", json={}).status_code == 200
    done = run_by_hand(job_id)
    assert done["status"] == "failed" and done["result"]["code"] == "ENDPOINT_LOCKED", done
    # 2) 重新解锁、再次入队，然后解锁到期。
    client.post(BASE.format(wid=client.wid) + "/ai/endpoint/unlock", json={
        "confirm_phrase": status["confirm_phrase"], "reason": "测试", "unlock_minutes": 5})
    job_id = enqueue_one()
    get_ai_service()._unlock = {**get_ai_service()._unlock, "until": 0}
    done = run_by_hand(job_id)
    assert done["status"] == "failed" and done["result"]["code"] == "ENDPOINT_LOCKED", done
    # 3) 管理员在入队后关闭开关。
    client.post(BASE.format(wid=client.wid) + "/ai/endpoint/unlock", json={
        "confirm_phrase": status["confirm_phrase"], "reason": "测试", "unlock_minutes": 5})
    job_id = enqueue_one()
    client.app_settings.ai_production_endpoint = False
    done = run_by_hand(job_id)
    assert done["status"] == "failed" and done["result"]["code"] == "ENDPOINT_ADMIN_LOCKED", done
    # 三次都没有把中英文送往正式端点；提案同步结束，不再占着这一段。
    assert not [call for call in calls if call["op"] == "gap_fill"]
    proposals = client.get(unit_url + "/proposals").json()
    assert len(proposals) == 3 and {p["status"] for p in proposals} == {"failed"}


def test_interrupted_jobs_settle_their_proposals(client, monkeypatch):
    """服务重启或工作线程异常退出后，提案不能停在 queued/running 把这一段锁死。"""
    from server.db import get_database
    from server.db.repository import Repository
    from server.services.jobs import JobService

    repo = Repository(get_database())
    real_enqueue = JobService.enqueue
    monkeypatch.setattr(JobService, "enqueue", lambda self, job_id: None)
    _install_ai(monkeypatch, client, gap={"old": "short", "new": "brief", "preview": "x"})
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"])
    body = {"block_id": block["id"], "kind": "gap_fill", "instruction": "x", "old_text": "short"}
    first = client.post(unit_url + "/proposals", json=body).json()
    assert first["status"] == "queued"
    busy = client.post(unit_url + "/proposals", json=body)
    assert busy.status_code == 422 and busy.json()["error"]["code"] == "PROPOSAL_BUSY"

    # 服务重启：作业标为中断，关联提案一并结束；同一段随即可以重新发起。
    assert repo.mark_interrupted_jobs() == 1
    settled = client.get(unit_url + "/proposals").json()[0]
    assert settled["status"] == "failed" and "中断" in settled["error"]
    again = client.post(unit_url + "/proposals", json=body)
    assert again.status_code == 200, again.text
    # 作业已终止而提案仍挂着的孤儿：允许通过放弃接口清理，不再无路可走。
    repo.update_job(again.json()["job_id"], status="failed")
    assert client.post(unit_url + f"/proposals/{again.json()['id']}/discard", json={}).status_code == 200

    # 工作线程异常退出（非 WorkbenchError）：作业与提案一起失败，后续请求不被占用。
    monkeypatch.setattr(JobService, "enqueue", real_enqueue)
    _install_ai(monkeypatch, client, gap=RuntimeError("bridge exploded"))
    crashed = client.post(unit_url + "/proposals", json=body)
    assert crashed.status_code == 200, crashed.text
    job = _wait_job(client, crashed.json()["job_id"])
    assert job["status"] == "failed" and "作业线程异常" in job["error"]
    proposal = next(p for p in client.get(unit_url + "/proposals").json() if p["id"] == crashed.json()["id"])
    assert proposal["status"] == "failed", "线程异常退出后提案仍挂着"
    assert client.post(unit_url + "/proposals", json=body).status_code == 200


# ---------------- P1：生产写入闸门复验 ----------------


def _prepare_production_commit(prod_client):
    from server.domain.models import ConfirmRequest, DraftPutRequest
    from server.db import Repository, get_database
    from server.services.editing import get_editing_service
    from server.services.preflight import get_preflight_service
    from server.services.workspaces import get_workspace_service

    env = {"settings": prod_client.app_settings, "scenario": prod_client.scenario,
           "repo": Repository(get_database()), "workspaces": get_workspace_service(),
           "editing": get_editing_service(), "preflight": get_preflight_service()}
    unit = prepare_confirmations(None, env)
    wid = unit.workspace_id
    text = "A changed closing sentence."
    env["editing"].put_draft(wid, "卷一/章一", unit.blocks[3].id,
                             DraftPutRequest(text=text, base_rev=0,
                                             base_output_version=unit.blocks[3].output_version), "tester")
    assert not env["editing"].confirm(
        wid, "卷一/章一", ConfirmRequest(mode="single", block_ids=[unit.blocks[3].id],
                                        seen_texts={unit.blocks[3].id: text}), "tester").blocked
    return env, wid, unit


def test_commit_rechecks_gate_after_the_long_readonly_validation(prod_client, monkeypatch):
    """WBS 3.8：整卷校验最长 300 秒。其间重新上锁后，不得再创建生产备份、写入 Step4。"""
    from server.domain.models import CommitRequest
    from server.gateway.runner import get_gateway
    from server.services.jobs import get_job_service

    env, wid, unit = _prepare_production_commit(prod_client)
    get_gateway().run_manual = FakeManual(workspace=unit)
    original = Path(unit.step4_path).read_bytes()
    real_bridge = EngineGateway.bridge
    seen = []

    def bridge_then_lock(self, op, payload, *, timeout=120):
        data = real_bridge(self, op, payload, timeout=timeout)
        if op == "validate_refresh":
            seen.append(op)
            get_production_gate().lock("tester")      # 只读校验期间操作人重新上锁
        return data

    monkeypatch.setattr(EngineGateway, "bridge", bridge_then_lock)
    req = CommitRequest(unit_id="卷一/章一", basis="闸门复验")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings     # 勾选知悉质检警告
    report = env["preflight"].run(wid, req)
    assert report.ok, report.model_dump()
    job = get_job_service().submit_commit(wid, req, "tester")
    done = wait_job(get_job_service(), job.id)
    assert seen == ["validate_refresh"], "作业没有走到整卷校验之后的复验点"
    assert done.status == "failed" and "生产写入闸门拒绝执行" in done.error, done.error
    assert Path(unit.step4_path).read_bytes() == original
    assert not (Path(prod_client.scenario["batch"]) / "_work" / "workbench" / "backup").exists(), \
        "闸门已锁仍创建了生产备份"


def test_approve_rechecks_gate_before_the_first_production_write(prod_client, monkeypatch):
    """WBS 3.8：批准的第一次闸门检查在耗时的门禁之前；门禁跑完、写批准记录之前必须再验。"""
    state = {}
    _install(monkeypatch, prod_client, state)
    base = _base(prod_client)
    # 页面流程：先检查门禁、拿到报告指纹；此时闸门仍开着。
    fingerprint = _run_gate(prod_client)["warn_fingerprint"]
    get_production_gate().status().unlocked is True
    checks_before = sum(1 for tool, args, _ in state["calls"] if tool == "release_gate")
    real_tool = EngineGateway.run_tool

    def tool_then_lock(self, tool, args, **kwargs):
        result = real_tool(self, tool, args, **kwargs)
        if tool == "release_gate" and "check" in args:
            get_production_gate().lock("tester")      # 门禁检查期间重新上锁
        return result

    monkeypatch.setattr(EngineGateway, "run_tool", tool_then_lock)
    body = {"approver": "核定人甲", "basis": "逐段复核完成",
            "acknowledgements": [{"id": "rg-1", "reason": "术语变体已逐条核对"}],
            "warn_fingerprint": fingerprint}
    resp = prod_client.post(base + "/release/approve?target=卷一", json=body)
    # 批准流程确实越过了入口处的闸门检查并跑完了门禁（期间才上锁），然后才被复验拦下。
    assert sum(1 for tool, args, _ in state["calls"] if tool == "release_gate") > checks_before
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"]["code"] == "PRODUCTION_WRITE_LOCKED"
    assert [tool for tool, _, writable in state["calls"] if writable] == []
    assert not (Path(prod_client.scenario["batch"]) / "卷一" / "发布批准.json").exists()


# ---------------- P1：正式导出与交付批次 ----------------


def test_export_reruns_the_gate_and_refuses_on_fail_outside_the_approval(client, monkeypatch):
    """WBS 4.4：批准指纹有效不代表此刻门禁没有 FAIL。"""
    state = {}
    _install(monkeypatch, client, state)
    base = _base(client)
    assert _approve(client).status_code == 200
    export = client.post(base + "/release/export?target=卷一", json={})
    assert export.status_code == 200, export.text

    # 合订 Markdown 一字未动（批准仍有效），只让批准文件集合之外的检查失败。
    state["format_fail"] = True
    resp = client.post(base + "/release/export?target=卷一", json={})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "RELEASE_GATE_FAILED", resp.text
    state["format_fail"] = False
    state["struct_fail"] = True
    resp = client.post(base + "/release/export?target=卷一", json={})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "RELEASE_GATE_FAILED", resp.text
    state["struct_fail"] = False
    assert client.post(base + "/release/export?target=卷一", json={}).status_code == 200


STALE = "清单快照与当前状态不一致 delivery.md.manifest.json"
CORRUPT = "批次文件被改动 delivery.md"
CONTENT = "U03-P0007: human_review 未通过"


def _install_ledger_lifecycle(monkeypatch, client):
    """台账轨生命周期：none（尚无批次）→ ok → stale（落稿后台账前进）→ blocked / corrupt。

    批准状态按磁盘证据缓存，所以每次状态变化都同时动一下台账证据文件，和真实的落稿 /
    篡改一样会留下磁盘痕迹。
    """
    state = {"ledger": True, "delivery": True, "regenerated": False}
    _install(monkeypatch, client, state)
    ledger_file = Path(client.scenario["batch"]) / ".ledger" / "demo.events.jsonl"
    ledger_file.parent.mkdir(parents=True, exist_ok=True)
    ledger_file.write_text("{}\n", encoding="utf-8")
    state["touch"] = lambda: ledger_file.write_text(
        ledger_file.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
    real_tool, real_bridge = EngineGateway.run_tool, EngineGateway.bridge

    def reasons_now():
        if state.get("corrupt"):
            return [CORRUPT]
        if not state.get("delivered"):
            return ["尚无已提交交付批次"]
        if state["regenerated"]:
            return []
        return [STALE, CONTENT] if state.get("blocked") else [STALE]

    def tool(self, tool_name, args, **kwargs):
        result = real_tool(self, tool_name, args, **kwargs)
        if tool_name == "release_gate" and "check" in args:
            reasons = reasons_now()
            if reasons:
                return CommandResult(False, 1, result.argv,
                                     stdout="✗ " + "\n✗ ".join(reasons) + "\n" + result.stdout,
                                     stderr=result.stderr)
        return result

    def bridge(self, op, payload, *, timeout=120):
        data = real_bridge(self, op, payload, timeout=timeout)
        if op == "approval_status":
            reasons = reasons_now()
            name = "corrupt" if state.get("corrupt") else (
                "none" if not state.get("delivered") else (
                    "ok" if state["regenerated"] else ("blocked" if state.get("blocked") else "stale")))
            data["ledger_state"] = name
            data["ledger_reasons"] = reasons
            data["ledger_regenerable"] = [] if name == "corrupt" else [r for r in reasons if r != CONTENT]
            data["evidence"] = [str(ledger_file)]
            if reasons:
                data["problems"] = list(dict.fromkeys([*data["problems"], *reasons]))
                data["valid"] = False
        if op == "delivery_commit":
            state["delivered"] = True
            state["regenerated"] = True
            state["touch"]()
        return data

    monkeypatch.setattr(EngineGateway, "run_tool", tool)
    monkeypatch.setattr(EngineGateway, "bridge", bridge)
    return state


def _writable_tools(state):
    return [tool for tool, _, writable in state["calls"] if writable]


def _approve_seen(client, **overrides):
    """与页面一致：按当前报告里的全部 WARN 逐条签收（条目 ID 会随输出位置漂移，不能写死）。"""
    report = _run_gate(client)
    acks = [{"id": item["id"], "reason": "已知悉"}
            for group in report["groups"] if group["tool"] != "approval"
            for item in group["items"] if item["level"] == "warn"]
    body = {"approver": "核定人甲", "basis": "逐段复核完成", "acknowledgements": acks,
            "warn_fingerprint": report["warn_fingerprint"]}
    body.update(overrides)
    return client.post(_base(client) + "/release/approve?target=卷一", json=body)


def test_stale_delivery_snapshot_regenerates_a_new_batch_but_a_corrupt_one_blocks(client, monkeypatch):
    """WBS 4.5：正常落稿后旧清单快照过期是常态，应生成新批次再过闸；批次受损才不可恢复。"""
    state = _install_ledger_lifecycle(monkeypatch, client)
    resp = _approve_seen(client)                        # 尚无批次 → 生成初始批次
    assert resp.status_code == 200, resp.text
    assert _writable_tools(state) == ["delivery_commit", "release_gate"]
    assert _status(client)["approval"]["valid"] is True

    # 正常落稿：台账前进，旧交付批次的清单快照对不上，但批次本身完好。
    state["regenerated"] = False
    state["touch"]()
    status = _status(client)
    assert status["stale"] is True and STALE in status["approval"]["problems"]
    report = _run_gate(client)
    item = next(i for i in report["groups"][0]["items"] if i["message"] == STALE)
    assert item["level"] == "fail" and item["blocks_approval"] is False, "快照过期不应视为不可恢复"
    resp = _approve_seen(client, basis="落稿后重新批准")
    assert resp.status_code == 200, resp.text
    assert _writable_tools(state).count("delivery_commit") == 2, "没有为过期快照生成新交付批次"
    assert resp.json()["approval"]["valid"] is True
    assert _status(client)["approval"]["valid"] is True

    # 快照过期之外还有重建解决不了的原因（某块未通过人工核定）：不重建批次，内容问题继续阻断。
    state.update(regenerated=False, blocked=True)
    state["touch"]()
    report = _run_gate(client)
    levels = {item["message"]: item["blocks_approval"] for item in report["groups"][0]["items"]}
    assert levels[STALE] is False and levels[CONTENT] is True, "内容问题被当成了重建批次就能解决的原因"
    resp = _approve_seen(client, basis="试图越过未核定块")
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "RELEASE_GATE_FAILED", resp.text
    assert _writable_tools(state).count("delivery_commit") == 2

    # 批次文件被改动：不可恢复，既不自动重建，也不写批准。
    state.update(regenerated=False, corrupt=True)
    state.pop("blocked", None)
    state["touch"]()
    approval_path = Path(client.scenario["batch"]) / "卷一" / "发布批准.json"
    before = approval_path.read_bytes()
    report = _run_gate(client)
    corrupt_item = next(i for i in report["groups"][0]["items"] if i["message"] == CORRUPT)
    assert corrupt_item["blocks_approval"] is True
    resp = _approve_seen(client, basis="试图越过受损批次")
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "RELEASE_GATE_FAILED", resp.text
    assert _writable_tools(state).count("delivery_commit") == 2
    assert approval_path.read_bytes() == before


# ---------------- P2：门禁重跑、告警签收、下载与缓存 ----------------


def _real_fails(report):
    """除批准记录之外、真正拦住批准的 FAIL。"""
    return [item for group in report["groups"] if group["tool"] != "approval"
            for item in group["items"] if item["level"] == "fail" and item["blocks_approval"]]


def test_rerun_actually_reruns_the_gate(client, monkeypatch):
    """「重新检查」必须真的重跑：修好了要消失，新冒出的格式错误要出现。"""
    state = {"fail": True}
    _install(monkeypatch, client, state)
    base = _base(client)
    first = client.post(base + "/release/gate", json={"target": "卷一"}).json()
    assert any("缺 step4" in item["message"] for item in _real_fails(first))
    state["fail"] = False
    second = client.post(base + "/release/gate", json={"target": "卷一"}).json()
    assert _real_fails(second) == [], "修好之后仍返回缓存的旧报告"
    state["format_fail"] = True
    third = client.post(base + "/release/gate", json={"target": "卷一"}).json()
    assert any(item["tool"] == "delivery_format_check" for item in _real_fails(third)), \
        "新冒出的格式错误没有出现"
    assert client.get(base + "/release/gate", params={"target": "卷一"}).json()["generated_at"] == third["generated_at"]


def test_warn_acknowledgement_is_bound_to_the_displayed_warning_content(client, monkeypatch):
    """WBS 4.5：rg-1 只由位置决定。第一条 WARN 换了内容，旧理由不能当成对新告警的签收。"""
    state = {}
    _install(monkeypatch, client, state)
    real_tool = EngineGateway.run_tool

    def tool(self, tool_name, args, **kwargs):
        result = real_tool(self, tool_name, args, **kwargs)
        if tool_name == "release_gate" and state.get("warn"):
            return CommandResult(result.ok, result.returncode, result.argv,
                                 stdout=result.stdout.replace("术语冲突 3 处", state["warn"]),
                                 stderr=result.stderr)
        return result

    monkeypatch.setattr(EngineGateway, "run_tool", tool)
    shown = _run_gate(client)
    warn = next(i for i in shown["groups"][0]["items"] if i["level"] == "warn")
    assert warn["id"] == "rg-1" and warn["message"] == "术语冲突 3 处" and shown["warn_fingerprint"]

    # 没带报告指纹：拒绝（不能跳过绑定）。
    missing = _approve(client, warn_fingerprint="")
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "WARN_CHANGED"
    approval_path = Path(client.scenario["batch"]) / "卷一" / "发布批准.json"

    # 展示后第一条 WARN 换成了另一条，ID 仍是 rg-1：沿用旧指纹与旧理由必须被拒。
    state["warn"] = "进度含 failed 步骤（卷一·第4步）"
    stale = _approve(client, warn_fingerprint=shown["warn_fingerprint"])
    assert stale.status_code == 422 and stale.json()["error"]["code"] == "WARN_CHANGED", stale.text
    assert not approval_path.exists(), "把旧理由写成了对新告警的签收"

    # 重新检查、按新告警填写理由：批准依据里记录的是新告警。
    fresh = _run_gate(client)
    assert fresh["warn_fingerprint"] != shown["warn_fingerprint"]
    ok = _approve(client, warn_fingerprint=fresh["warn_fingerprint"],
                  acknowledgements=[{"id": "rg-1", "reason": "已核查失败步骤"}])
    assert ok.status_code == 200, ok.text
    assert "进度含 failed 步骤" in ok.json()["approval"]["basis"]
    assert "术语冲突 3 处" not in ok.json()["approval"]["basis"]


def test_warn_change_after_delivery_batch_regeneration_requires_reconfirmation(client, monkeypatch):
    state = {"ledger": True}
    _install(monkeypatch, client, state)
    real_tool, real_bridge = EngineGateway.run_tool, EngineGateway.bridge

    def tool(self, tool_name, args, **kwargs):
        result = real_tool(self, tool_name, args, **kwargs)
        if tool_name == "release_gate" and state.get("warn") and "check" in args:
            return CommandResult(result.ok, result.returncode, result.argv,
                                 stdout=result.stdout.replace("术语冲突 3 处", state["warn"]),
                                 stderr=result.stderr)
        return result

    def bridge(self, op, payload, *, timeout=120):
        data = real_bridge(self, op, payload, timeout=timeout)
        if op == "delivery_commit":
            state["warn"] = "交付后新出现的告警"     # 批次重建后告警变了
        return data

    monkeypatch.setattr(EngineGateway, "run_tool", tool)
    monkeypatch.setattr(EngineGateway, "bridge", bridge)
    fingerprint = _run_gate(client)["warn_fingerprint"]
    resp = _approve(client, warn_fingerprint=fingerprint)
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "WARN_CHANGED", resp.text
    assert "release_gate" not in _writable_tools(state), "告警已变仍写入了批准"
    assert "delivery_commit" in _writable_tools(state)


def test_formal_download_rechecks_the_bound_approval(client, monkeypatch):
    """WBS 4.5「批准失效即阻断下载」：生成时核对过不够，每次下载都要复核。"""
    state = {}
    final = _install(monkeypatch, client, state)
    base = _base(client)
    download = "/api/v1/exports/download"
    assert _approve(client).status_code == 200
    exported = client.post(base + "/release/export?target=卷一", json={}).json()
    docx = next(f for f in exported["files"] if f["kind"] == "formal_docx")
    manifest = next(f for f in exported["files"] if f["kind"] == "delivery_manifest")
    assert client.get(download, params={"path": docx["path"]}).status_code == 200

    # 批准后改动了已批准的源稿：旧链接不得继续交付旧 Word。
    final.write_text(final.read_text(encoding="utf-8") + "edited\n", encoding="utf-8")
    blocked = client.get(download, params={"path": docx["path"]})
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "APPROVAL_INVALID", blocked.text
    assert client.get(download, params={"path": manifest["path"]}).status_code == 409

    # 重新批准是另一份批准记录：旧正式件仍不可下载；重新导出的新件可以。
    assert _approve(client, basis="第二次复核").status_code == 200
    assert client.get(download, params={"path": docx["path"]}).status_code == 409
    again = client.post(base + "/release/export?target=卷一", json={}).json()
    new_docx = next(f for f in again["files"] if f["kind"] == "formal_docx")
    assert client.get(download, params={"path": new_docx["path"]}).status_code == 200

    # 正式件本身被改动：拒绝。普通工作预览件不受影响。
    tampered = Path(new_docx["path"])
    tampered.write_bytes(tampered.read_bytes() + b"tampered")
    resp = client.get(download, params={"path": str(tampered)})
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "DELIVERY_FILE_CHANGED"
    preview = Path(client.app_settings.exports_dir) / "批次" / "预览" / "校对稿.md"
    preview.parent.mkdir(parents=True)
    preview.write_text("preview", encoding="utf-8")
    assert client.get(download, params={"path": str(preview)}).status_code == 200


def test_approval_status_cache_is_invalidated_by_ledger_evidence_changes(client, monkeypatch):
    """WBS 4.5：重新落稿只改台账与章节文件时，顶栏轮询不能一直复用旧的「有效」。"""
    state = {"ledger": True}
    _install(monkeypatch, client, state)
    assert _approve(client).status_code == 200
    batch = Path(client.scenario["batch"])
    events = batch / ".ledger" / "demo.events.jsonl"
    events.parent.mkdir(parents=True, exist_ok=True)
    events.write_text("{}\n", encoding="utf-8")
    step4 = WorkspaceScanner(client.app_settings).scan()[0].units[0].step4_path
    calls = []
    real_bridge = EngineGateway.bridge

    def bridge(self, op, payload, *, timeout=120):
        data = real_bridge(self, op, payload, timeout=timeout)
        if op == "approval_status":
            calls.append(op)
            data["evidence"] = [str(events)]
            if state.get("ledger_moved"):
                data["valid"] = False
                data["problems"] = [*data["problems"], STALE]
        return data

    monkeypatch.setattr(EngineGateway, "bridge", bridge)
    # 之前缓存的批准状态还没把证据路径算进指纹；先清掉，让接下来的投影带上证据路径。
    from server.services.release import get_release_service

    get_release_service()._status_cache.clear()
    assert _status(client)["approval"]["valid"] is True
    projected = len(calls)
    assert projected > 0
    assert _status(client)["approval"]["valid"] is True
    assert len(calls) == projected, "证据未变时不必重新投影"

    # 台账事件流前进（批准文件与合订本一字未动）。
    time.sleep(0.01)
    state["ledger_moved"] = True
    events.write_text("{}\n{}\n", encoding="utf-8")
    fresh = _status(client)
    assert len(calls) > projected and fresh["stale"] is True and fresh["approval"]["valid"] is False

    # 只动了章节文件：同样要重新投影。
    projected = len(calls)
    step4.write_text(step4.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    _status(client)
    assert len(calls) > projected, "章节文件变了仍复用旧的批准状态"


# ---------------- P2：句组覆盖 ----------------


def test_alignment_override_is_invalidated_by_a_same_count_reorder(client):
    """WBS 3.10：审校人把两句对调、句数不变，旧覆盖不能继续按旧 E 号配英文句。"""
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    split = "The third paragraph stays short. It closes the section."
    assert client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": split, "base_rev": 0, "base_output_version": block["output_version"]}).status_code == 200
    confirmed = client.post(unit_url + "/alignment/confirm", json={
        "block_id": block["id"], "method": "manual", "groups": [{"cn_ids": [1], "en_ids": [1, 2]}]})
    assert confirmed.status_code == 200, confirmed.text
    shown = client.get(unit_url + "/workspace").json()["blocks"][3]
    assert shown["align_status"] == "ok"
    assert shown["effective_en_sentences"] == ["The third paragraph stays short.", "It closes the section."]

    swapped = "It closes the section. The third paragraph stays short."
    assert client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": swapped, "base_rev": 1, "base_output_version": block["output_version"]}).status_code == 200
    shown = client.get(unit_url + "/workspace").json()["blocks"][3]
    assert len(shown["effective_en_sentences"]) == 2
    assert shown["align_status"] == "pending", "等句数重排后旧覆盖仍被标为 ok"
    assert "英文句列已变化" in shown["align_reason"]
    assert any("英文句列已变化" in reason for reason in shown["stale_reasons"])


# ---------------- P2：Word 往返 ----------------


def _duplicate_cn(client):
    """让第 2 段与第 4 段的中文完全相同（英文不同）。"""
    from server.services.workspaces import get_workspace_service

    for workspace in client.scenario["workspaces"].values():
        workspace["blocks"][3]["cn"] = workspace["blocks"][1]["cn"]
        workspace["blocks"][3]["cn_sentences"] = list(workspace["blocks"][1]["cn_sentences"])
    get_workspace_service().cache.clear()


def _strip_bookmarks(src: Path, dst: Path) -> None:
    """去掉导出稿里的块标识书签，模拟没有稳定标识的外部稿。"""
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                for prefix, uri in re.findall(rb'xmlns:(\w+)="([^"]+)"', data[:4096]):
                    ET.register_namespace(prefix.decode(), uri.decode())
                root = ET.fromstring(data)
                for parent in root.iter():
                    for child in list(parent):
                        if child.tag in (W_NS + "bookmarkStart", W_NS + "bookmarkEnd"):
                            parent.remove(child)
                data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            zout.writestr(item, data)


def test_duplicate_chinese_rows_are_located_by_block_id_not_guessed(client, tmp_path):
    """WBS 5.2：同章两段中文相同、英文不同。有块标识时按标识对块；没有标识时不猜。"""
    _duplicate_cn(client)
    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    first, second = unit["blocks"][1], unit["blocks"][3]
    assert first["cn"] == second["cn"] and first["en"] != second["en"]

    # 1) 工作台导出的稿子带块标识：只改了第一段，提案就落在第一段，不会挂到最后一个块。
    external = _external_docx(client, {first["id"]: first["en"].replace("plain English", "elegant English")},
                              tmp_path / "with-id.docx")
    report = client.post(unit_url + "/exchange/word/import",
                         files={"file": ("with-id.docx", external.read_bytes())}).json()
    assert report["matched"] == len(unit["blocks"]) and report["unmatched"] == 0
    replaces = [p for p in report["proposals"] if p["kind"] == "replace"]
    assert [p["block_id"] for p in replaces] == [first["id"]], report["proposals"]

    # 2) 没有块标识的外部稿：两行中文都撞车，交给人工定位，不生成任何猜测出来的提案。
    plain = tmp_path / "no-id.docx"
    _strip_bookmarks(external, plain)
    report = client.post(unit_url + "/exchange/word/import",
                         files={"file": ("no-id.docx", plain.read_bytes())}).json()
    assert report["proposals"] == [] and report["unmatched"] == 2, report
    ambiguous = [w for w in report["warnings"] if "无法唯一对块" in w]
    assert ambiguous and all(first["id"] in w and second["id"] in w for w in ambiguous)
    assert any("人工定位" in w for w in ambiguous)

    # 3) 单栏稿靠顺序对齐，重复中文不影响它认块。
    from docx import Document

    single = tmp_path / "single.docx"
    shutil.copyfile(external, single)
    doc = Document(str(single))
    for row in doc.tables[0].rows[1:]:
        row.cells[0].text = ""
    doc.save(str(single))
    report = client.post(unit_url + "/exchange/word/import",
                         files={"file": ("single.docx", single.read_bytes())}).json()
    replaces = [p for p in report["proposals"] if p["kind"] == "replace"]
    assert report["unmatched"] == 0 and [p["block_id"] for p in replaces] == [first["id"]], report


def test_word_proposal_cannot_replace_text_landed_after_import(client, tmp_path):
    """WBS 5.2：导入后这一段已正式落稿（没有活动草稿），旧外部文本不能未经合并覆盖新落稿。"""
    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    block = unit["blocks"][1]
    external = _external_docx(client, {block["id"]: block["en"].replace("plain English", "elegant English")},
                              tmp_path / "external.docx")
    report = client.post(unit_url + "/exchange/word/import",
                         files={"file": ("external.docx", external.read_bytes())}).json()
    proposal = next(p for p in report["proposals"] if p["kind"] == "replace")

    # 导入之后这一段在网页里改定并正式落稿：磁盘正文换成新版，没有活动草稿。
    step4 = WorkspaceScanner(client.app_settings).scan()[0].units[0].step4_path
    landed = block["en"].replace("plain English", "simple English") + " Landed."
    step4.write_text(step4.read_text(encoding="utf-8").replace(block["en"], landed), encoding="utf-8")
    assert client.get(unit_url + "/drafts").json() == []

    base = unit_url + f"/exchange/word/imports/{report['import_id']}/proposals/"
    refused = client.post(base + proposal["id"], json={"action": "accept"})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "WORD_IMPORT_CONFLICT", refused.text
    merged = client.post(base + proposal["id"], json={"action": "accept", "text": landed + " Merged."})
    assert merged.status_code == 200 and merged.json()["draft"]["text"].endswith("Merged.")


def test_workbench_comments_do_not_come_back_as_proposals(client, tmp_path):
    """WBS 5.2：导出稿带着工作台原有批注。原样回传不产生提案；外部新增的回复才算数。"""
    from docx import Document

    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    other = unit["blocks"][3]
    assert client.post(unit_url + "/comments", json={
        "block_id": other["id"], "kind": "query_term", "body": "术语「plain」是否保留？"}).status_code == 200
    exported = client.post(unit_url + "/exchange/word/export").json()
    original = Path(exported["file"]["path"])
    assert exported["comments"] == 1

    untouched = client.post(unit_url + "/exchange/word/import",
                            files={"file": ("back.docx", original.read_bytes())}).json()
    assert untouched["proposals"] == [], untouched["proposals"]
    assert untouched["original_comments"] == 1 and untouched["rows"] == len(unit["blocks"])

    replied = tmp_path / "replied.docx"
    shutil.copyfile(original, replied)
    doc = Document(str(replied))
    row = next(r for r in doc.tables[0].rows if r.cells[0].text == other["cn"])
    doc.add_comment(runs=row.cells[1].paragraphs[0].runs[0], text="保留 plain，不改。",
                    author="外部编辑", initials="EXT")
    doc.save(str(replied))
    report = client.post(unit_url + "/exchange/word/import",
                         files={"file": ("replied.docx", replied.read_bytes())}).json()
    assert [p["kind"] for p in report["proposals"]] == ["comment"], report["proposals"]
    reply = report["proposals"][0]
    assert reply["comments"][0]["text"] == "保留 plain，不改。" and reply["comments"][0]["author"] == "外部编辑"
    assert reply["block_id"] == other["id"] and report["original_comments"] == 1
