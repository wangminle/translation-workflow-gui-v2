"""14 条架构不变量的服务端/契约层断言（前端与 E2E 部分见 web 测试）。"""
import json
import re
from pathlib import Path

import pytest

from server.config import get_settings
from server.db import database
from server.domain.models import ConfirmRequest, DraftPutRequest
from server.gateway import runner
from server.gateway.runner import EngineGateway, get_gateway
from server.services.workspaces import WorkspaceService
from server.util import sha256_text

SRC = Path(__file__).resolve().parents[2] / "src" / "server"


def test_i01_i10_static_write_boundaries():
    offenders = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"events\.jsonl[\s\S]{0,120}(write_text|open\([^)]*[\"']w)", text):
            offenders.append((str(path), "events.jsonl"))
        if re.search(r"1-待译文章[\s\S]{0,160}(write_text|open\([^)]*[\"']w|shutil\.copy)", text):
            offenders.append((str(path), "1-待译文章"))
    assert not offenders, f"发现直接写台账/源稿的代码：{offenders}"


def test_i02_stable_ids_survive_insertion(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = env["workspaces"].unit(wid, "卷一/章一")
    target = unit.blocks[2]
    env["repo"].put_draft(wid=wid, unit_id="卷一/章一", block_id=target.id,
                          text="Stable draft.", base_rev=0,
                          base_output_version=target.output_version, actor="tester")
    env["repo"].add_confirmation(wid=wid, unit_id="卷一/章一", block_id=target.id,
                                 kind="single", fingerprint=sha256_text("Stable draft."),
                                 actor="tester", group_id=None)
    assert re.fullmatch(r"U\d+-P\d+(\.\d+)*", target.id)
    # 前部插入 U01-P0002.1 不改动既有记录键
    draft = env["repo"].get_draft(wid, "卷一/章一", target.id)
    assert draft["block_id"] == target.id
    assert env["repo"].get_confirmation(wid, "卷一/章一", target.id)


def test_i03_pending_alignment_is_explicit(client):
    scenario = client.scenario
    for workspace in scenario["workspaces"].values():
        block = workspace["blocks"][1]
        block["align_status"] = "pending"
        block["align_reason"] = "句级对齐待核验"
    block = next(iter(scenario["workspaces"].values()))["blocks"][1]
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    shown = next(b for b in unit["blocks"] if b["id"] == block["id"])
    assert shown["align_status"] == "pending"
    report = client.get(f"/api/v1/workspaces/{client.wid}/checkup",
                        params={"unit_ids": "卷一/章一"}).json()
    assert any(item["code"] == "ALIGN_PENDING" for item in report["items"])


def test_i04_autosave_never_touches_batch(client):
    batch = Path(client.scenario["batch"])
    before = {p: sha256_text(p.read_text(encoding="utf-8")) for p in batch.rglob("*.md")}
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    block = unit["blocks"][1]
    for i in range(20):
        resp = client.put(
            f"/api/v1/workspaces/{client.wid}/units/卷一/章一/drafts/{block['id']}",
            json={"text": f"Autosave {i}.", "base_rev": i,
                  "base_output_version": block["output_version"]})
        assert resp.status_code == 200
    after = {p: sha256_text(p.read_text(encoding="utf-8")) for p in batch.rglob("*.md")}
    assert before == after


def test_i06_without_confirmation_preflight_blocks(client):
    report = client.post(f"/api/v1/workspaces/{client.wid}/commit/preflight",
                         json={"unit_id": "卷一/章一", "basis": "x"}).json()
    assert report["ok"] is False
    assert report["gaps"]


def test_i11_no_secret_in_responses_and_errors(client, monkeypatch):
    canary = "sk-canary-1234567890"
    monkeypatch.setenv("ANTHROPIC_API_KEY", canary)
    for url in ("/api/v1/health", "/api/v1/config", "/api/v1/audit"):
        resp = client.get(url)
        assert canary not in resp.text
    resp = client.get(f"/api/v1/workspaces/{client.wid}/units/不存在/workspace")
    assert resp.status_code == 404
    assert canary not in resp.text


def test_i12_version_mismatch_blocks_writes(client, monkeypatch):
    def bad_bridge(self, op, payload, *, timeout=120):
        return {"version": "V0.3.1", "modules": {}, "errors": []}

    monkeypatch.setattr(EngineGateway, "bridge", bad_bridge)
    get_gateway().doctor(force=True)
    resp = client.put(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/drafts/U01-P0002",
        json={"text": "x", "base_rev": 0, "base_output_version": "ov-1"})
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "ENGINE_READONLY"


def test_i14_rebuild_after_database_loss(services_env):
    from tests.contract.test_commit_chain import (
        FakeManual, make_job_service, prepare_confirmations, wait_job,
    )

    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    env["editing"].put_draft(
        wid, "卷一/章一", unit.blocks[3].id,
        DraftPutRequest(text="Rebuilt after database loss.", base_rev=0,
                        base_output_version=unit.blocks[3].output_version), "tester")
    env["editing"].confirm(wid, "卷一/章一",
                           ConfirmRequest(mode="single", block_ids=[unit.blocks[3].id],
                           seen_texts={unit.blocks[3].id: "Rebuilt after database loss."}),
                           "tester")
    from server.domain.models import CommitRequest

    req = CommitRequest(unit_id="卷一/章一", basis="I-14")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    service = make_job_service(env, FakeManual(workspace=unit))
    job = service.submit_commit(wid, req, "tester")
    assert wait_job(service, job.id).status == "succeeded"

    db_path = env["settings"].db_path
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    database._db = None
    rebuilt = WorkspaceService(settings=env["settings"], gateway=env["workspaces"].gateway,
                               repo=__import__("server.db", fromlist=["Repository"]).Repository(
                                   database.get_database()))
    reopened = rebuilt.unit(wid, "卷一/章一", use_cache=False)
    block = next(b for b in reopened.blocks if b.id == unit.blocks[3].id)
    assert block.en == "Rebuilt after database loss."
    assert reopened.human_review is True
    assert any(check.key == "cert_file" and check.ok for check in reopened.contract)
