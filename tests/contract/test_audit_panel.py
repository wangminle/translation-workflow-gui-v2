"""WBS 4.6 审计面板后端：哈希链完整性、分类筛选、脱敏、冲突留痕与命令摘要。"""
from __future__ import annotations

import sqlite3

from server.domain.audit import audit_summary
from server.domain.errors import WorkbenchError
from server.gateway.runner import CommandResult


def _rows(client, **params):
    resp = client.get("/api/v1/audit", params=params)
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_audit_chain_detects_tamper_and_deletion(services_env):
    repo = services_env["repo"]
    repo.append_audit(action="draft.put", actor="a", wid="w", detail={"rev": 1})
    second = repo.append_audit(action="block.confirm", actor="a", wid="w", detail={"n": 2})
    third = repo.append_audit(action="commit.done", actor="a", wid="w", detail={"n": 3})
    report = repo.verify_audit_chain()
    assert report["ok"] and report["checked"] == 3 and report["first_break"] is None

    db_path = services_env["settings"].db_path

    def raw(sql, *args):
        conn = sqlite3.connect(db_path)
        conn.execute(sql, args)
        conn.commit()
        conn.close()

    # 事后改写一条记录的内容：链在原位断开。
    raw("UPDATE audit_log SET actor='someone-else' WHERE id=?", second)
    report = repo.verify_audit_chain()
    assert report["ok"] is False and report["first_break"]["id"] == second
    assert report["checked"] == 1

    # 中间一条被删除：后一条接不上前一条的链哈希。
    raw("UPDATE audit_log SET actor='a' WHERE id=?", second)
    raw("DELETE FROM audit_log WHERE id=?", second)
    report = repo.verify_audit_chain()
    assert report["ok"] is False and report["first_break"]["id"] == third
    assert report["total"] == 2


def test_audit_categories_and_category_filter(client):
    unit = "/api/v1/workspaces/{}/units/卷一/章一".format(client.wid)
    client.put(unit + "/drafts/U01-P0004", json={
        "text": "Draft for audit.", "base_rev": 0, "base_output_version": "ov-3"})
    client.get("/api/v1/workspaces")
    cats = client.get("/api/v1/audit/categories").json()
    by_key = {c["key"]: c for c in cats}
    assert by_key["draft"]["count"] >= 1 and by_key["draft"]["label"] == "草稿提交"
    assert by_key["commit"]["high_sensitivity"] is True
    assert by_key["decision"]["high_sensitivity"] is False
    # 高敏类别排在最前（WBS 3.8 新增生产写入解锁）。
    keys = [c["key"] for c in cats]
    assert set(keys[:6]) == {"commit", "conflict", "endpoint", "production", "approve", "export"}

    rows = _rows(client, category="draft")
    assert rows and all(r["category"] == "draft" for r in rows)
    assert all(r["category_label"] == "草稿提交" for r in rows)
    assert all(r["chained"] for r in rows), "哈希链启用后写入的记录都应带链"


def test_audit_detail_is_redacted(services_env, client):
    canary = "sk-canary-9f3a1c77"
    services_env["repo"].append_audit(
        action="endpoint.unlock", actor="admin", wid="w",
        detail={"api_key": canary, "reason": f"ANTHROPIC_API_KEY={canary} done",
                "nested": {"token": canary, "ok": "fine"}, "argv": [f"--key={canary}"]})
    body = client.get("/api/v1/audit", params={"category": "endpoint"}).text
    assert canary not in body
    assert "[已脱敏]" in body
    stored = services_env["repo"].query_audit(action="endpoint.unlock")[0]["detail"]
    assert stored["api_key"] == "[已脱敏]" and stored["nested"]["token"] == "[已脱敏]"
    assert stored["nested"]["ok"] == "fine"


def test_conflict_rejection_is_audited(client):
    unit = "/api/v1/workspaces/{}/units/卷一/章一".format(client.wid)
    block = client.get(unit + "/workspace").json()["blocks"][3]
    created = client.put(unit + f"/drafts/{block['id']}", json={
        "text": block["en"], "base_rev": 0, "base_output_version": block["output_version"]})
    assert created.status_code == 200
    stale = client.put(unit + f"/drafts/{block['id']}", json={
        "text": "stale write", "base_rev": 0, "base_output_version": block["output_version"]})
    assert stale.status_code == 409
    rows = [r for r in _rows(client, category="conflict")]
    assert rows and rows[0]["action"] == "conflict.rejected"
    assert rows[0]["block_id"] == block["id"] and rows[0]["unit_id"] == "卷一/章一"
    assert rows[0]["detail"]["code"] == "DRAFT_REV_CONFLICT"
    assert rows[0]["detail"]["draft_rev"] == 2 and rows[0]["detail"]["base_rev"] == 1
    assert rows[0]["summary"].startswith("DRAFT_REV_CONFLICT")
    assert rows[0]["result"] == "rejected"


def test_job_commands_are_audited_with_exit_code_and_hashes(services_env):
    from server.domain.models import CommitRequest
    from tests.contract.test_commit_chain import FakeManual, make_job_service, prepare_confirmations, wait_job

    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    base = FakeManual(workspace=unit)
    calls: list[str] = []

    def fake(action, **kwargs):
        calls.append(action)
        res = base(action, **kwargs)
        argv = ["/venv/bin/python", "src/manual_revision.py", action,
                "--volume", kwargs["volume"], "--chapter", kwargs["unit"],
                "--output-root", str(kwargs["output_root"])]
        if kwargs.get("manifest") is not None:
            argv += ["--manifest", str(kwargs["manifest"])]
        return CommandResult(res.ok, res.returncode, argv, stdout=res.stdout, duration_ms=12.5)

    service = make_job_service(env, fake)
    req = CommitRequest(unit_id="卷一/章一", basis="audit")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    job = service.submit_commit(wid, req, "tester")
    done = wait_job(service, job.id)
    assert done.status == "succeeded", done.error
    assert calls == ["prepare", "apply"]

    rows = sorted((r for r in env["repo"].query_audit(action="job.command")
                   if r["detail"].get("job") == job.id), key=lambda r: r["id"])
    assert [r["detail"]["step"] for r in rows] == ["prepare", "apply"]
    assert [r["result"] for r in rows] == ["ok", "ok"]
    first = rows[0]["detail"]
    assert first["script"] == "manual_revision.py"
    assert first["args"][:4] == ["prepare", "--volume", "卷一", "--chapter"]
    assert first["returncode"] == 0 and first["ok"] is True and first["duration_ms"] == 12.5
    assert first["changed"] == [] and "step4" in first["sha256_before"]
    assert "manifest.json" in first["args"][-1], "路径摘要应保留文件名以便定位"
    apply_row = rows[1]["detail"]
    assert apply_row["changed"] == ["cert"], "apply 改写了证书，审计应标出 cert 指纹变化"
    summary = audit_summary("job.command", first)
    assert "manual_revision.py" in summary and "退出码 0" in summary
    assert "改动 cert" in audit_summary("job.command", apply_row)
    # 审计里没有任何环境变量取值：命令行只含白名单脚本与路径。
    assert not any(str(a).startswith(("ANTHROPIC", "TRANSLATION_", "WORKBENCH_")) for a in first["args"])


def test_audit_mirror_flags_non_object_rows_and_exempts_pre_mirror_history(services_env, monkeypatch):
    repo = services_env["repo"]
    with monkeypatch.context() as disabled:
        disabled.setattr(repo, "_mirror_audit", lambda _row: None)
        repo.append_audit(action="test.history", actor="reviewer")
    repo.append_audit(action="test.new", actor="reviewer")
    assert repo.verify_audit_mirror()["ok"]
    assert repo.verify_audit_mirror()["untracked"] == 1
    path, = services_env["settings"].audit_dir.glob("*.jsonl")
    with path.open("a", encoding="utf-8") as handle:
        handle.write("[]\n")
    report = repo.verify_audit_mirror()
    assert not report["ok"] and report["first_issue"]["type"] == "unparsable"


def test_audit_jsonl_mirror_is_append_only_and_detects_tamper(services_env):
    """WBS 3.13：每条审计同时落到 runtime/audit/<date>.jsonl；缺行/改写都能被发现。"""
    import json

    from server.util import today

    env = services_env
    repo = env["repo"]
    ids = [
        repo.append_audit(action="draft.put", actor="a", wid="w", detail={"rev": 1}),
        repo.append_audit(action="block.confirm", actor="a", wid="w", detail={"n": 2}),
    ]
    path = env["settings"].audit_dir / f"{today()}.jsonl"
    assert path.is_file()
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert [json.loads(line)["id"] for line in lines] == ids
    report = repo.verify_audit_mirror()
    assert report["ok"] is True and report["checked"] == 2 and report["missing"] == 0
    # SQLite 是权威副本：镜像只追加，不影响审计查询与哈希链。
    assert repo.verify_audit_chain()["checked"] == 2

    # 改写镜像中的一条记录：对账必须报 mismatched，而不是静默通过。
    payloads = [json.loads(line) for line in lines]
    payloads[0]["actor"] = "mirror-tampered"
    path.write_text("\n".join(json.dumps(item, ensure_ascii=False) for item in payloads) + "\n",
                    encoding="utf-8")
    broken = repo.verify_audit_mirror()
    assert broken["ok"] is False and broken["mismatched"] == 1
    assert broken["first_issue"]["type"] == "mismatched"

    # 删掉一条镜像行：缺行同样失败，并指出是哪一天的哪条审计。
    path.write_text(json.dumps(payloads[1], ensure_ascii=False) + "\n", encoding="utf-8")
    missing = repo.verify_audit_mirror()
    assert missing["ok"] is False and missing["missing"] == 1
    assert missing["first_issue"]["type"] == "missing"

    # 整份日文件被删除：镜像起点标记仍能发现当天全部记录缺失。
    path.unlink()
    gone = repo.verify_audit_mirror()
    assert gone["ok"] is False and gone["missing"] == 2
    assert gone["first_issue"]["type"] == "missing_day"


def test_audit_context_and_integrity_endpoints(client):
    unit = "/api/v1/workspaces/{}/units/卷一/章一".format(client.wid)
    block = client.get(unit + "/workspace").json()["blocks"][3]
    client.put(unit + f"/drafts/{block['id']}", json={
        "text": block["en"], "base_rev": 0, "base_output_version": block["output_version"]})
    rows = _rows(client, limit=5)
    assert rows
    target = rows[-1]["id"]
    ctx = client.get(f"/api/v1/audit/{target}/context", params={"around": 2}).json()
    ids = [r["id"] for r in ctx]
    assert ids == sorted(ids) and target in ids
    integrity = client.get("/api/v1/audit/integrity").json()
    assert integrity["ok"] is True and integrity["checked"] == integrity["total"]
    assert integrity["mirror"] is not None and integrity["mirror"]["ok"] is True
    # 按作业 ID 能筛出该作业的全部命令记录。
    jobs = client.get("/api/v1/jobs").json()
    if jobs:
        by_job = _rows(client, job_id=jobs[0]["id"])
        assert by_job and all(jobs[0]["id"] in str(r["detail"]) for r in by_job)


def test_failed_command_is_audited_before_raising(services_env):
    from server.services.jobs import JobService

    env = services_env
    service = JobService(repo=env["repo"], gateway=env["workspaces"].gateway,
                         workspaces=env["workspaces"], preflight=env["preflight"],
                         settings=env["settings"])

    def boom(action, **kwargs):
        raise WorkbenchError("流水线命令超时（prepare）", code="ENGINE_TIMEOUT", status_code=504)

    env["workspaces"].gateway.run_manual = boom
    job = env["repo"].create_job(wid="w", unit_id="卷一/章一", kind="commit", params={}, steps=[], actor="t")
    try:
        service._audited_manual(job, "prepare", "prepare", step4=None, cert=None)
    except WorkbenchError:
        pass
    else:
        raise AssertionError("应向上抛出超时错误")
    row = env["repo"].query_audit(action="job.command")[0]
    assert row["result"] == "failed"
    assert "ENGINE_TIMEOUT" in row["detail"]["error"] and row["detail"]["step"] == "prepare"
    assert row["unit_id"] == "卷一/章一"
