"""WBS 4.1 / 4.2 / 4.3：人工标记触发的 AI 提案、端点硬防呆、迟到结果隔离与句组重对齐。

全部离线：模型调用、租约读取都由假桥接代替；重点验证纪律而不是模型输出。
"""
from __future__ import annotations

import threading
import time

from server.gateway.runner import EngineGateway
from server.services.ai import validate_groups

BASE = "/api/v1/workspaces/{wid}"
UNIT = BASE + "/units/卷一/章一"


def _unit(client):
    return UNIT.format(wid=client.wid)


def _wait_job(client, job_id, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/api/v1/jobs/{job_id}").json()
        if job["status"] in {"succeeded", "failed", "interrupted"}:
            return job
        time.sleep(0.03)
    raise AssertionError("AI 作业未结束")


def _install(monkeypatch, client, *, gap=None, align=None, lease_gen=0, gate: threading.Event | None = None):
    original = EngineGateway.bridge
    calls: list[dict] = []

    def fake_bridge(self, op, payload, *, timeout=120):
        calls.append({"op": op, "payload": dict(payload)})
        if op == "lease":
            return {"enabled": True, "active": False, "unit_id": "U01",
                    "lease": {"gen": lease_gen} if lease_gen else None}
        if op == "gap_fill":
            if gate is not None:
                gate.wait(timeout=10)
            if isinstance(gap, Exception):
                raise gap
            return dict(gap or {})
        if op == "align_suggest":
            if gate is not None:
                gate.wait(timeout=10)
            return dict(align or {})
        return original(self, op, payload, timeout=timeout)

    monkeypatch.setattr(EngineGateway, "bridge", fake_bridge)
    return calls


def _mark(client, block_id, kind="missing", note="后半句漏译"):
    resp = client.put(_unit(client) + "/marks", json={"block_id": block_id, "kind": kind, "note": note})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_validate_groups_requires_full_partition():
    ok = validate_groups([{"cn_ids": [1, 2], "en_ids": [1]}, {"cn_ids": [3], "en_ids": [2, 3]}], 3, 3)
    assert ok == [{"cn_ids": [1, 2], "en_ids": [1]}, {"cn_ids": [3], "en_ids": [2, 3]}]
    for bad, code in (
        ([{"cn_ids": [1], "en_ids": [1]}], "GROUP_COVERAGE"),            # 漏句
        ([{"cn_ids": [1], "en_ids": [1]}, {"cn_ids": [1, 2], "en_ids": [2]}], "GROUP_COVERAGE"),  # 重复
        ([{"cn_ids": [1], "en_ids": [4]}, {"cn_ids": [2], "en_ids": [2, 3]}], "GROUP_OUT_OF_RANGE"),
        ([{"cn_ids": [], "en_ids": [1]}, {"cn_ids": [1, 2], "en_ids": [2, 3]}], "GROUP_EMPTY"),
    ):
        try:
            validate_groups(bad, 2, 3)
        except Exception as exc:  # noqa: BLE001
            assert getattr(exc, "code", "") == code, (bad, getattr(exc, "code", ""))
        else:
            raise AssertionError(f"应拒绝：{bad}")


def test_ai_entry_requires_mark_guard_or_pending_alignment(client, monkeypatch):
    _install(monkeypatch, client)
    unit = client.get(_unit(client) + "/workspace").json()
    plain = unit["blocks"][3]["id"]
    # 未标记：没有 AI 入口。
    resp = client.post(_unit(client) + "/proposals", json={
        "block_id": plain, "kind": "gap_fill", "instruction": "补全后半句"})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "BLOCK_NOT_MARKED"
    assert client.post(_unit(client) + "/proposals", json={
        "block_id": plain, "kind": "patch_retry"}).json()["error"]["code"] == "NO_GUARD_PATCH"
    assert client.post(_unit(client) + "/alignment/suggest", json={
        "block_id": plain}).json()["error"]["code"] == "ALIGNMENT_NOT_PENDING"
    # 标记后入口出现，但补译要求不能为空。
    _mark(client, plain)
    assert client.post(_unit(client) + "/proposals", json={
        "block_id": plain, "kind": "gap_fill"}).json()["error"]["code"] == "INSTRUCTION_REQUIRED"
    marks = client.get(_unit(client) + "/marks").json()
    assert [m["block_id"] for m in marks] == [plain] and marks[0]["kind"] == "missing"
    # 清除标记后入口再次关闭。
    assert client.delete(_unit(client) + f"/marks/{plain}").json()["removed"] is True
    assert client.get(_unit(client) + "/marks").json() == []
    assert client.post(_unit(client) + "/proposals", json={
        "block_id": plain, "kind": "gap_fill", "instruction": "x"}).status_code == 422
    # 旧批次轨不能做单块重跑（--select ids= 需要台账块 ID）。
    _mark(client, plain)
    from server.services.workspaces import get_workspace_service

    for workspace in client.scenario["workspaces"].values():
        workspace["track"] = "legacy"
    get_workspace_service().cache.clear()   # 轨道来自装配结果，清缓存让新轨道生效
    resp = client.post(_unit(client) + "/proposals", json={
        "block_id": plain, "kind": "block_rerun", "instruction": "x"})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "RERUN_NEEDS_LEDGER"
    for workspace in client.scenario["workspaces"].values():
        workspace["track"] = "ledger"
    get_workspace_service().cache.clear()


def test_block_rerun_stages_scratch_root_and_reads_back(client, monkeypatch):
    """台账轨单块重跑：既有产物先暂存进独立测试输出根，再以 --test 重跑单块，结果只作为提案。"""
    import json as _json
    from pathlib import Path

    from server.gateway.runner import CommandResult

    block_id = "U01-P0004"
    new_text = "The third paragraph was re-translated by the test endpoint."
    calls = _install(monkeypatch, client)
    tool_calls: list[tuple] = []
    scenario = client.scenario
    picked = scenario["workspaces"]["C"]

    def fake_tool(self, tool, args, *, book_slug, output_root, mode, timeout=600, writable=False):
        tool_calls.append((tool, list(args), str(output_root), mode, writable))
        # 模拟流水线在暂存根里写出了新的 step4；回读经 bridge assemble。
        scratch = Path(str(output_root))
        step4 = scratch / "卷一" / "章一" / "章一-第4步-AI初审-20261101.md"
        step4.parent.mkdir(parents=True, exist_ok=True)
        step4.write_text("# Chapter One\n\n" + new_text + "\n\n---\n\n## AI初审意见\n", encoding="utf-8")
        return CommandResult(True, 0, ["python", "src/run.py", *args], stdout="ok\n")

    monkeypatch.setattr(EngineGateway, "run_tool", fake_tool)
    real_fake = EngineGateway.bridge

    def rerun_bridge(self, op, payload, *, timeout=120):
        if op == "assemble" and "workbench-rerun-" in str(payload.get("output_root")):
            data = _json.loads(_json.dumps(picked))
            for block in data["blocks"]:
                if block["id"] == block_id:
                    block["en"] = new_text
            return data
        return real_fake(self, op, payload, timeout=timeout)

    monkeypatch.setattr(EngineGateway, "bridge", rerun_bridge)
    unit_url = _unit(client)
    _mark(client, block_id)
    resp = client.post(unit_url + "/proposals", json={
        "block_id": block_id, "kind": "block_rerun", "instruction": "重译"})
    assert resp.status_code == 200, resp.text
    job = _wait_job(client, resp.json()["job_id"])
    assert job["status"] == "succeeded", job
    proposal = client.get(unit_url + "/proposals").json()[0]
    assert proposal["status"] == "pending_review" and proposal["result_text"] == new_text
    assert proposal["result_json"]["scratch_root"].endswith("-workbench-rerun-" + proposal["id"][-8:])
    tool, args, output_root, mode, writable = tool_calls[0]
    assert tool == "run" and writable is True and mode == "test"
    assert args[0] == "--book=demo" and args[1] == "卷一"
    assert args[2] == f"--select=ids={block_id}" and "--test" in args and "--candidates=1" in args
    assert Path(output_root).name.startswith("20261101-demo-workbench-rerun-")
    assert Path(output_root).parent.name == "6-测试和对比"
    # 暂存根里预先放好了该章既有产物；原批次目录没有被改动。
    staged = Path(output_root) / "卷一" / "章一"
    assert any(p.name.endswith(".alignment.json") for p in staged.iterdir())
    # run.py 的白名单：不带 --test 一律拒绝。
    from server.domain.errors import Forbidden

    try:
        EngineGateway.tool_argv("run", ["--book=demo", "卷一", "--select=ids=U01-P0004"])
    except Forbidden:
        pass
    else:
        raise AssertionError("没有 --test 的 run.py 调用必须被拒绝")
    audit = [r for r in client.get("/api/v1/audit", params={"action": "job.command"}).json()
             if r["detail"].get("step") == "block_rerun"]
    assert audit and audit[0]["detail"]["script"] == "run.py" and audit[0]["detail"]["returncode"] == 0


def test_production_endpoint_is_locked_until_unlocked(client, monkeypatch):
    calls = _install(monkeypatch, client, gap={"old": "short", "new": "brief", "preview": "The third paragraph stays brief and closes the section."})
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"])
    status = client.get(BASE.format(wid=client.wid) + "/ai/endpoint").json()
    assert status["production_unlocked"] is False and status["confirm_phrase"]
    locked = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "endpoint": "production"})
    assert locked.status_code == 403 and locked.json()["error"]["code"] == "ENDPOINT_LOCKED"

    unlock_url = BASE.format(wid=client.wid) + "/ai/endpoint/unlock"
    body = {"confirm_phrase": status["confirm_phrase"], "reason": "测试端点不可用", "unlock_minutes": 5}
    admin_locked = client.post(unlock_url, json=body)
    assert admin_locked.status_code == 403 and admin_locked.json()["error"]["code"] == "ENDPOINT_ADMIN_LOCKED"

    client.app_settings.ai_production_endpoint = True
    wrong = client.post(unlock_url, json={**body, "confirm_phrase": "随便写"})
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "PHRASE_MISMATCH"
    no_reason = client.post(unlock_url, json={**body, "reason": "  "})
    assert no_reason.status_code == 422 and no_reason.json()["error"]["code"] == "REASON_REQUIRED"
    unlocked = client.post(unlock_url, json=body)
    assert unlocked.status_code == 200 and unlocked.json()["production_unlocked"] is True
    assert unlocked.json()["unlocked_until"] and unlocked.json()["unlocked_reason"] == "测试端点不可用"

    accepted = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "endpoint": "production"})
    assert accepted.status_code == 200 and accepted.json()["endpoint"] == "production"
    job = _wait_job(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    gap_calls = [c for c in calls if c["op"] == "gap_fill"]
    assert gap_calls and gap_calls[0]["payload"]["profile"] == "translation"
    # 单块重跑固定走隔离测试根；即使正式端点已解锁，也不能静默降级成 --test，必须明确拒绝。
    rerun = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "block_rerun", "instruction": "x", "endpoint": "production"})
    assert rerun.status_code == 422 and rerun.json()["error"]["code"] == "RERUN_TEST_ONLY"
    # 密钥类字段绝不进入提案与审计；正式端点解锁留痕。
    proposal = client.get(unit_url + "/proposals").json()[0]
    assert "api_key" not in str(proposal)
    audit = client.get("/api/v1/audit", params={"category": "endpoint"}).json()
    assert any(row["action"] == "endpoint.unlock" and row["detail"]["reason"] == "测试端点不可用" for row in audit)

    locked_again = client.post(BASE.format(wid=client.wid) + "/ai/endpoint/lock", json={})
    assert locked_again.json()["production_unlocked"] is False
    assert client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "endpoint": "production"}
    ).status_code == 403


def test_gap_fill_is_proposal_only_and_adopt_uses_optimistic_lock(client, monkeypatch):
    original = "The third paragraph stays short and closes the section."
    preview = original.replace("short", "brief")
    _install(monkeypatch, client, gap={"old": "short", "new": "brief", "preview": preview,
                                       "model": "test-model", "note": " tighter"})
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"], kind="mistranslation")
    resp = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "short 改为更准确的词", "old_text": "short"})
    assert resp.status_code == 200, resp.text
    proposal = resp.json()
    assert proposal["status"] == "queued" and proposal["endpoint"] == "test" and proposal["job_id"]
    job = _wait_job(client, proposal["job_id"])
    assert job["status"] == "succeeded", job
    assert job["result"]["stale"] is False
    listed = client.get(unit_url + "/proposals").json()
    assert listed[0]["status"] == "pending_review" and listed[0]["still_current"] is True
    assert listed[0]["result_text"] == preview and listed[0]["result_json"]["model"] == "test-model"
    # 采纳前：没有任何草稿，工作区正文不变（I-04 / 4.1 DoD）。
    assert client.get(unit_url + "/drafts").json() == []
    assert client.get(unit_url + "/workspace").json()["blocks"][3]["en"] == original

    adopt_url = unit_url + f"/proposals/{proposal['id']}/adopt"
    stale_rev = client.post(adopt_url, json={"base_rev": 7, "base_output_version": block["output_version"]})
    assert stale_rev.status_code == 409 and stale_rev.json()["error"]["code"] == "DRAFT_REV_CONFLICT"
    adopted = client.post(adopt_url, json={"base_rev": 0, "base_output_version": block["output_version"]})
    assert adopted.status_code == 200, adopted.text
    assert adopted.json()["draft"]["text"] == preview and adopted.json()["draft"]["rev"] == 1
    assert adopted.json()["proposal"]["status"] == "adopted"
    # 再次采纳被拒；审计里有采纳记录。
    assert client.post(adopt_url, json={"base_rev": 1, "base_output_version": block["output_version"]}).status_code == 422
    audit = client.get("/api/v1/audit", params={"category": "proposal"}).json()
    actions = [row["action"] for row in audit]
    assert "ai.proposal.request" in actions and "ai.proposal.result" in actions and "ai.proposal.adopt" in actions


def test_late_result_never_overwrites_human_edit(client, monkeypatch):
    """不变量 I-08：补译运行期间人工改稿并保存，AI 返回后草稿毫发无损，结果进待处理区。"""
    gate = threading.Event()
    original = "The third paragraph stays short and closes the section."
    preview = original.replace("short", "brief")
    _install(monkeypatch, client, gap={"old": "short", "new": "brief", "preview": preview}, gate=gate)
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"])
    resp = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "old_text": "short"})
    proposal = resp.json()
    # 等作业真正进入模型调用，再模拟人工在另一标签页改稿保存。
    deadline = time.time() + 5
    while time.time() < deadline and client.get(f"/api/v1/jobs/{proposal['job_id']}").json()["status"] != "running":
        time.sleep(0.02)
    human = original.replace("short", "concise")
    saved = client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": human, "base_rev": 0, "base_output_version": block["output_version"]})
    assert saved.status_code == 200, saved.text
    gate.set()
    job = _wait_job(client, proposal["job_id"])
    assert job["status"] == "succeeded" and job["result"]["stale"] is True
    listed = client.get(unit_url + "/proposals").json()[0]
    assert listed["status"] == "stale" and listed["still_current"] is False
    drafts = client.get(unit_url + "/drafts").json()
    assert drafts[0]["text"] == human and drafts[0]["rev"] == 1, "人工草稿不能被迟到结果覆盖"
    # 基线已变：不能直接采纳，必须人工改后采纳。
    adopt_url = unit_url + f"/proposals/{proposal['id']}/adopt"
    refused = client.post(adopt_url, json={"base_rev": 1, "base_output_version": block["output_version"]})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "PROPOSAL_STALE_EDIT_REQUIRED"
    merged = human.replace("closes", "ends")
    ok = client.post(adopt_url, json={"base_rev": 1, "base_output_version": block["output_version"],
                                      "edited_text": merged})
    assert ok.status_code == 200 and ok.json()["draft"]["text"] == merged and ok.json()["draft"]["rev"] == 2
    # 放弃一个待处置提案。
    other = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "old_text": "concise"})
    assert other.status_code == 200, other.text
    _wait_job(client, other.json()["job_id"])
    discarded = client.post(unit_url + f"/proposals/{other.json()['id']}/discard", json={})
    assert discarded.status_code == 200 and discarded.json()["status"] == "discarded"


def test_ambiguous_old_fragment_is_rejected_without_touching_anything(client, monkeypatch):
    from server.domain.errors import WorkbenchError

    _install(monkeypatch, client, gap=WorkbenchError(
        "old 片段在当前译文中出现 2 次，无法唯一替换，已拒收", code="OLD_NOT_UNIQUE", status_code=502))
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"])
    resp = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "old_text": "the"})
    job = _wait_job(client, resp.json()["job_id"])
    assert job["status"] == "failed"
    listed = client.get(unit_url + "/proposals").json()[0]
    assert listed["status"] == "failed" and "已拒收" in listed["error"]
    assert client.get(unit_url + "/drafts").json() == []


def test_lease_generation_change_marks_result_stale(client, monkeypatch):
    original = "The third paragraph stays short and closes the section."
    gate = threading.Event()
    calls = _install(monkeypatch, client, gap={"old": "short", "new": "brief",
                                                 "preview": original.replace("short", "brief")}, gate=gate)
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"])
    resp = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "old_text": "short"})
    assert resp.json()["lease_generation"] == 0
    deadline = time.time() + 5
    while time.time() < deadline and client.get(f"/api/v1/jobs/{resp.json()['job_id']}").json()["status"] != "running":
        time.sleep(0.02)
    # 期间外部流水线在该单元上取过一次租约（代次 +1）。
    real_fake = EngineGateway.bridge

    def bumped(self, op, payload, *, timeout=120):
        data = real_fake(self, op, payload, timeout=timeout)
        if op == "lease":
            return {**data, "lease": {"gen": 1}}
        return data

    monkeypatch.setattr(EngineGateway, "bridge", bumped)
    gate.set()
    job = _wait_job(client, resp.json()["job_id"])
    assert job["result"]["stale"] is True
    assert client.get(unit_url + "/proposals").json()[0]["status"] == "stale"


def test_alignment_override_clears_pending_and_survives_until_text_changes(client, monkeypatch):
    calls = _install(monkeypatch, client, align={"groups": [{"cn_ids": [1], "en_ids": [1, 2]}],
                                                 "method": "semantic", "model": "test-model",
                                                 "source": "model"})
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    # 整段编辑把一句拆成两句：句级对齐转为待核验。
    split = "The third paragraph stays short. It closes the section."
    client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": split, "base_rev": 0, "base_output_version": block["output_version"]})
    shown = client.get(unit_url + "/workspace").json()["blocks"][3]
    assert shown["align_status"] == "pending" and any("句级对齐待核验" in r for r in shown["stale_reasons"])

    resp = client.post(unit_url + "/alignment/suggest", json={"block_id": block["id"]})
    assert resp.status_code == 200, resp.text
    job = _wait_job(client, resp.json()["job_id"])
    assert job["status"] == "succeeded", job
    # 建议必须针对当前草稿切句（两句），否则确认环节按草稿句数校验必然 GROUP_COVERAGE。
    align_calls = [call for call in calls if call["op"] == "align_suggest"]
    assert align_calls and align_calls[-1]["payload"]["en_sentences"] == [
        "The third paragraph stays short.", "It closes the section."]
    proposal = client.get(unit_url + "/proposals").json()[0]
    assert proposal["status"] == "pending_review" and proposal["result_json"]["groups"] == [{"cn_ids": [1], "en_ids": [1, 2]}]

    confirm_url = unit_url + "/alignment/confirm"
    bad = client.post(confirm_url, json={"block_id": block["id"],
                                         "groups": [{"cn_ids": [1], "en_ids": [1]}]})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "GROUP_COVERAGE"
    ok = client.post(confirm_url, json={"block_id": block["id"], "method": "ai_confirmed",
                                        "source_proposal_id": proposal["id"]})
    assert ok.status_code == 200 and ok.json()["groups"] == [{"cn_ids": [1], "en_ids": [1, 2]}]
    assert ok.json()["align_status"] == "ok"
    shown = client.get(unit_url + "/workspace").json()["blocks"][3]
    assert shown["align_status"] == "ok" and not any("句级对齐待核验" in r for r in shown["stale_reasons"])
    group = shown["groups"][0]
    assert group["cn_ids"] == [1] and group["en_ids"] == [1, 2] and group["ratio"] == "1:2"
    assert group["status"] == "exact" and group["en_text"].startswith("The third paragraph stays short. It closes")
    assert client.get(unit_url + "/proposals").json()[0]["status"] == "adopted"
    overrides = client.get(unit_url + "/alignment").json()
    assert overrides and overrides[0]["method"] == "ai_confirmed" and overrides[0]["en_count"] == 2

    # 句数再变：覆盖不再匹配，重新回到待核验（不盲挂旧句组）。
    client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": split + " Really.", "base_rev": 1, "base_output_version": block["output_version"]})
    shown = client.get(unit_url + "/workspace").json()["blocks"][3]
    assert shown["align_status"] == "pending"
    # 清除覆盖。
    assert client.delete(unit_url + f"/alignment/{block['id']}").json()["removed"] is True
    assert client.get(unit_url + "/alignment").json() == []


def test_same_text_upstream_group_change_requires_alignment_review(client):
    from server.services.workspaces import get_workspace_service

    unit_url = _unit(client)
    initial = [{"cn_ids": [1], "en_ids": [1]}, {"cn_ids": [2], "en_ids": [2]}]
    raw_blocks = [ws["blocks"][1] for ws in client.scenario["workspaces"].values()]
    for raw in raw_blocks:
        raw["cn_sentences"] = ["甲。", "乙。"]
        raw["en_sentences"] = ["First.", "Second."]
        raw["groups"] = initial
    get_workspace_service().cache.clear()
    before = client.get(unit_url + "/workspace").json()["blocks"][1]
    response = client.post(unit_url + "/alignment/confirm", json={
        "block_id": before["id"], "groups": initial,
    })
    assert response.status_code == 200, response.text
    for raw in raw_blocks:
        raw["groups"] = [{"cn_ids": [1, 2], "en_ids": [1, 2]}]
    get_workspace_service().cache.clear()
    after = client.get(unit_url + "/workspace").json()["blocks"][1]
    assert after["en"] == before["en"] and after["output_version"] == before["output_version"]
    assert after["align_status"] == "pending" and "句组证据已变化" in after["align_reason"]
