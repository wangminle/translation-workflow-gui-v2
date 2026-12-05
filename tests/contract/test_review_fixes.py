import json
import os
import stat
import time
from pathlib import Path

import pytest

from server.db import get_database
from server.db.repository import Repository
from server.domain.errors import Conflict, Unprocessable, WorkbenchError
from server.domain.models import (
    Block, ConfirmRequest, DecisionRequest, DraftPutRequest, Opinion, UnitWorkspace,
)
from server.gateway.runner import EngineGateway, get_gateway
from server.services.exports import export_filename
from server.services.jobs import JobService
from server.services.step4_writer import strip_u
from server.util import atomic_write_text, sha256_text
from tests.unit.test_runner import make_settings


def _unit(env):
    wid = env["workspaces"].list_workspaces()[0].id
    return wid, env["workspaces"].unit(wid, "卷一/章一")


def test_guard_rescue_replaces_only_target_sentence(services_env):
    env = services_env
    block = Block(
        id="P0001", seq=1, kind="body", cn="三句",
        en="Sentence one. Sentence two. Sentence three.",
        en_step3="Sentence one. Sentence two. Sentence three.",
        en_sentences=["Sentence one.", "Sentence two.", "Sentence three."],
        groups=[], fingerprint="fp", output_version="ov",
    )
    opinion = Opinion(
        id="P0001:S01:1", block_id="P0001", code="1.1.3", severity="redline",
        before="Sentence two.", after="Sentence two fixed.",
        apply_result="guard_rejected", patch_rejected=True,
    )
    text, replaced = env["editing"]._replace_guard_sentence(block.en, block, opinion)
    assert replaced == "Sentence two."
    assert text == "Sentence one. Sentence two fixed. Sentence three."
    assert "Sentence one." in text and "Sentence three." in text


def test_guard_sentence_dedupes_before_and_sent_no(services_env):
    env = services_env
    block = Block(
        id="P0001", seq=1, kind="body", cn="重复句",
        en="Sentence one. Repeated sentence. Repeated sentence.",
        en_step3="Sentence one. Repeated sentence. Repeated sentence.",
        en_sentences=["Sentence one.", "Repeated sentence.", "Repeated sentence."],
        groups=[], fingerprint="fp", output_version="ov",
    )
    env["editing"]._sentences = lambda text: text.split(". ")
    opinion = Opinion(
        id="P0001:S03:1", block_id="P0001", code="1.1.3", severity="redline",
        sent_no=3, before="Repeated sentence.", after="Fixed sentence.",
        apply_result="guard_rejected", patch_rejected=True,
    )
    text, replaced = env["editing"]._replace_guard_sentence(block.en, block, opinion)
    assert replaced == "Repeated sentence."
    assert text == "Sentence one. Repeated sentence. Fixed sentence."


def test_guard_rescue_does_not_auto_accept(services_env):
    env = services_env
    wid, unit = _unit(env)
    guard = next(b for b in unit.blocks
                 if any(op.apply_result == "guard_rejected" for op in b.opinions))
    result = env["editing"].guard_rescue(
        wid, "卷一/章一", guard.id, action="apply", note="只落入草稿", actor="tester")
    assert result["decision"] is None
    assert result["requires_decision"] is True
    decisions = env["repo"].list_decisions(wid, "卷一/章一")
    assert not any(row["block_id"] == guard.id and row["action"] == "accept"
                   for row in decisions)


def test_guard_rescue_existing_draft_requires_overwrite(services_env):
    env = services_env
    wid, unit = _unit(env)
    guard = next(b for b in unit.blocks
                 if any(op.apply_result == "guard_rejected" for op in b.opinions))
    env["editing"].put_draft(
        wid, "卷一/章一", guard.id,
        DraftPutRequest(text=guard.en + " Existing.", base_rev=0,
                        base_output_version=guard.output_version), "tester")
    with pytest.raises(Conflict) as exc:
        env["editing"].guard_rescue(wid, "卷一/章一", guard.id, action="apply",
                                    note="覆盖测试", actor="tester")
    assert exc.value.code == "DRAFT_EXISTS"
    result = env["editing"].guard_rescue(wid, "卷一/章一", guard.id, action="apply",
                                         note="确认覆盖", actor="tester", overwrite=True)
    assert result["draft_rev"] >= 2


def test_guard_cannot_be_accepted_without_applying_patch(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = next(b for b in unit.blocks
                 if any(op.apply_result == "guard_rejected" for op in b.opinions))
    guard = next(op for op in block.opinions if op.apply_result == "guard_rejected")
    with pytest.raises(Unprocessable) as exc:
        env["editing"].put_decision(
            wid, "卷一/章一",
            DecisionRequest(block_id=block.id, opinion_id=guard.id, action="accept"),
            "tester")
    assert exc.value.code == "GUARD_NOT_APPLIED"
    assert env["repo"].list_decisions(wid, "卷一/章一") == []

    env["editing"].guard_rescue(wid, "卷一/章一", block.id, action="apply",
                                note="把补丁落入草稿", actor="tester")
    decision = env["editing"].put_decision(
        wid, "卷一/章一",
        DecisionRequest(block_id=block.id, opinion_id=guard.id, action="accept"),
        "tester")
    assert decision.action == "accept"


def test_guard_can_be_accepted_after_manual_edit(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = next(b for b in unit.blocks
                 if any(op.apply_result == "guard_rejected" for op in b.opinions))
    guard = next(op for op in block.opinions if op.apply_result == "guard_rejected")
    env["editing"].put_draft(
        wid, "卷一/章一", block.id,
        DraftPutRequest(text=block.en + " Manual fix.", base_rev=0,
                        base_output_version=block.output_version), "tester")
    decision = env["editing"].put_decision(
        wid, "卷一/章一",
        DecisionRequest(block_id=block.id, opinion_id=guard.id, action="accept"),
        "tester")
    assert decision.action == "accept"


def test_redline_actions_are_accept_or_reject_only(client):
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    op = next(o for b in unit["blocks"] for o in b["opinions"] if o["severity"] == "redline")
    for action in ("query", "partial"):
        resp = client.post(
            f"/api/v1/workspaces/{client.wid}/units/卷一/章一/decisions",
            json={"block_id": op["block_id"], "opinion_id": op["id"],
                  "action": action, "note": "x", "replacement": "y"},
        )
        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "REDLINE_ACTION_INVALID"


def test_draft_can_restart_after_commit(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = unit.blocks[1]
    env["editing"].put_draft(
        wid, "卷一/章一", block.id,
        DraftPutRequest(text=block.en + " v1", base_rev=0,
                        base_output_version=block.output_version), "tester")
    env["repo"].mark_unit_committed(wid, "卷一/章一")
    assert env["repo"].get_draft(wid, "卷一/章一", block.id) is None
    response = env["editing"].put_draft(
        wid, "卷一/章一", block.id,
        DraftPutRequest(text=block.en + " v2", base_rev=0,
                        base_output_version=block.output_version), "tester")
    assert response.draft.rev == 1
    assert response.draft.text.endswith("v2")


def test_manual_park_survives_unrelated_comment(client):
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    block = unit["blocks"][3]
    parked = client.post(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/blocks/{block['id']}/park",
        json={"block_id": block["id"], "parked": True, "reason": "人工等待法师答复"},
    )
    assert parked.status_code == 200
    comment = client.post(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/comments",
        json={"block_id": block["id"], "kind": "supplement", "body": "补充说明"},
    )
    cid = comment.json()["id"]
    client.patch(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/comments/{cid}",
        json={"status": "resolved"},
    )
    refreshed = client.get(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    again = next(b for b in refreshed["blocks"] if b["id"] == block["id"])
    assert again["parked"] is True


def test_candidate_selection_changes_workspace(client):
    scenario = client.scenario
    for workspace in scenario["workspaces"].values():
        for block in workspace["blocks"]:
            block["opinions"] = []
        workspace["opinions"] = []
    selected = client.post(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/candidates/select",
        json={"candidate": "C", "basis": "红线已清零"},
    )
    assert selected.status_code == 200
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    assert unit["candidate"] == "C"
    assert any("(candidate C)" in block["en"] for block in unit["blocks"])


def test_archived_batch_rejects_editing(services_env):
    from server.domain.errors import EngineReadOnly
    from server.domain.models import DraftPutRequest

    env = services_env
    (env["scenario"]["batch"] / "SHA256SUMS.txt").write_text("sealed\n", encoding="utf-8")
    env["workspaces"].scanner.invalidate()
    wid = env["workspaces"].list_workspaces()[0].id
    unit = env["workspaces"].unit(wid, "卷一/章一")
    assert unit.readonly
    with pytest.raises(EngineReadOnly):
        env["editing"].put_draft(
            wid, "卷一/章一", unit.blocks[1].id,
            DraftPutRequest(text="forbidden", base_rev=0,
                            base_output_version=unit.blocks[1].output_version), "tester")


def test_reading_position_works_when_engine_is_readonly(client):
    client.app_settings.allow_write = False  # type: ignore[attr-defined]
    gateway = get_gateway()
    gateway.doctor(force=True)
    resp = client.post(f"/api/v1/workspaces/{client.wid}/position",
                       json={"unit_id": "卷一/章一", "block_id": "U01-P0001",
                             "unit_name": "章一"})
    assert resp.status_code == 200
    assert resp.json()["block_id"] == "U01-P0001"
    unit = client.get(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    block = unit["blocks"][1]
    denied = client.put(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/drafts/{block['id']}",
        json={"text": "readonly", "base_rev": 0,
              "base_output_version": block["output_version"]},
    )
    assert denied.status_code == 403


def test_scanner_orders_units_by_catalog_not_codepoint(tmp_path):
    from server.config import Settings
    from server.gateway.adapters import WorkspaceScanner

    batch = tmp_path / "batch"
    for volume, chapter in (("卷一", "第二章"), ("卷一", "第十章"), ("卷二", "第一章")):
        folder = batch / volume / chapter
        folder.mkdir(parents=True)
        (folder / f"{chapter}-第4步-AI初审-20260101.md").write_text(
            f"# {chapter}\n\nBody.\n", encoding="utf-8")
    catalog = [{
        "slug": "demo", "name": "测试书",
        "volumes": {"卷二": ["第一章"], "卷一": ["第十章", "第二章"]},
    }]
    scanner = WorkspaceScanner(Settings(repo_root=tmp_path))
    ref = scanner.scan_batch(batch, catalog, batch_kind="production", readonly=False)
    assert ref is not None
    assert [(unit.volume, unit.unit) for unit in ref.units] == [
        ("卷二", "第一章"), ("卷一", "第十章"), ("卷一", "第二章"),
    ]


def test_certificate_without_upstream_is_not_green(services_env):
    env = services_env
    wid, unit = _unit(env)
    cert_path = Path(unit.step4_path + ".alignment.json")
    cert = json.loads(cert_path.read_text(encoding="utf-8"))
    cert["upstream"] = ""
    cert_path.write_text(json.dumps(cert, ensure_ascii=False), encoding="utf-8")
    for data in env["scenario"]["workspaces"].values():
        data["contract"] = [c for c in data["contract"] if c["key"] != "cert_upstream"]
        data["contract"].append({"key": "cert_upstream", "ok": False,
                                 "message": "证书未记录上游 Step3 指纹"})
    refreshed = env["workspaces"].unit(wid, "卷一/章一", use_cache=False)
    upstream_check = next(c for c in refreshed.contract if c.key == "cert_upstream")
    assert upstream_check.ok is False


def test_pdf_without_config_returns_404(client):
    for book in client.scenario["books"]:
        book["reference_pdf"] = ""
    gateway = get_gateway()
    gateway._books = []
    gateway._books_at = 0.0
    resp = client.get(f"/api/v1/workspaces/{client.wid}/origin-pdf")
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "PDF_NOT_FOUND"


def test_range_suffix_returns_last_bytes(client):
    pdf = Path(client.scenario["books"][0]["reference_pdf"])
    data = pdf.read_bytes()
    resp = client.get(f"/api/v1/workspaces/{client.wid}/origin-pdf",
                      headers={"Range": "bytes=-10"})
    assert resp.status_code == 206
    assert resp.content == data[-10:]
    assert resp.headers["content-range"] == f"bytes {len(data)-10}-{len(data)-1}/{len(data)}"


def test_scanner_skips_old_backup_directories(scenario, tmp_path, monkeypatch):
    from tests.conftest import _reset_singletons, install_fake_engine, make_settings

    settings = make_settings(tmp_path, scenario)
    _reset_singletons(settings)
    install_fake_engine(monkeypatch, scenario, settings)
    batch = scenario["batch"]
    backup_dir = batch / "卷一" / "章二.old-20260101-120000"
    backup_dir.mkdir(parents=True, exist_ok=True)
    source = next((batch / "卷一" / "章一").glob("*第4步*.md"))
    (backup_dir / "章二-第4步-AI初审-20260101.md").write_text(
        source.read_text(encoding="utf-8"), encoding="utf-8")
    from server.gateway.adapters import WorkspaceScanner

    scanner = WorkspaceScanner(settings)
    batches = scanner.scan(force=True)
    units = [u.unit for b in batches for u in b.units]
    assert "章二" not in units
    assert "章一" in units


def test_export_filename_distinguishes_same_chapter_names():
    class Ws:
        name = "章一"
        label = "卷一·章一"

    class Ws2:
        name = "章一"
        label = "卷二·章一"

    assert "卷一" in export_filename(Ws(), "final_md")
    assert export_filename(Ws(), "final_md") != export_filename(Ws2(), "final_md")


def test_atomic_write_preserves_mode(tmp_path):
    path = tmp_path / "file.md"
    path.write_text("old", encoding="utf-8")
    os.chmod(path, 0o640)
    atomic_write_text(path, "new")
    assert path.read_text(encoding="utf-8") == "new"
    assert stat.S_IMODE(path.stat().st_mode) == 0o640


def test_bridge_timeout_returns_504(tmp_path, monkeypatch):
    import subprocess

    import server.gateway.runner as runner

    settings = make_settings(tmp_path)
    gateway = EngineGateway(settings)

    def boom(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="bridge", timeout=1)

    monkeypatch.setattr(runner.subprocess, "run", boom)
    with pytest.raises(WorkbenchError) as exc:
        gateway.bridge("doctor", {})
    assert exc.value.status_code == 504


def test_doctor_marks_broken_module_readonly(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    gateway = EngineGateway(settings)
    monkeypatch.setattr(
        EngineGateway, "bridge",
        lambda self, op, payload, **kw: {
            "version": settings.pipeline_version, "errors": [],
            "modules": {"manual_revision": "error: missing"},
        },
    )
    status = gateway.doctor(force=True)
    assert status.readonly is True
    assert "manual_revision" in status.reason


def test_sse_resume_is_immediate(services_env):
    env = services_env
    job = env["repo"].create_job(wid="w", unit_id="u", kind="commit", params={},
                                 steps=[{"key": "preflight"}], actor="tester")
    env["repo"].update_job(job["id"], status="succeeded")
    service = JobService(repo=env["repo"], gateway=env["workspaces"].gateway,
                         workspaces=env["workspaces"], preflight=env["preflight"],
                         settings=env["settings"])
    started = time.monotonic()
    chunks = list(service.stream(job["id"], last_event=10, timeout=2))
    elapsed = time.monotonic() - started
    assert elapsed < 0.5
    assert "id: 11" in "".join(chunks)


def test_rollback_restores_backup(services_env):
    env = services_env
    wid, unit = _unit(env)
    step4 = Path(unit.step4_path)
    original = step4.read_bytes()
    backup = env["settings"].repo_root / "runtime" / "backup-test.bak"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(original)
    job = env["repo"].create_job(wid=wid, unit_id="卷一/章一", kind="commit",
                                 params={}, steps=[], actor="tester")
    step4.write_text("broken", encoding="utf-8")
    env["repo"].update_job(job["id"], status="interrupted",
                           result={"backup": str(backup), "step4": str(step4),
                                   "cert": str(step4) + ".alignment.json",
                                   "written_sha256": __import__("hashlib").sha256(
                                       step4.read_bytes()).hexdigest(),
                                   "apply_started": False, "apply_done": False})
    service = JobService(repo=env["repo"], gateway=env["workspaces"].gateway,
                         workspaces=env["workspaces"], preflight=env["preflight"],
                         settings=env["settings"])
    rolled = service.rollback(job["id"], "tester")
    assert rolled.result["rolled_back"] is True
    assert step4.read_bytes() == original


def test_keep_disk_does_not_archive_committed_draft(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = unit.blocks[1]
    env["editing"].put_draft(
        wid, "卷一/章一", block.id,
        DraftPutRequest(text=block.en + " committed", base_rev=0,
                        base_output_version=block.output_version), "tester")
    env["repo"].mark_unit_committed(wid, "卷一/章一")
    env["editing"].resolve_conflict(
        wid, "卷一/章一", block.id,
        __import__("server.domain.models", fromlist=["DraftResolveRequest"]).DraftResolveRequest(
            strategy="keep_disk", base_rev=0), "tester")
    row = env["repo"].get_draft(wid, "卷一/章一", block.id, status=None)
    assert row["status"] == "committed"
    restarted = env["editing"].put_draft(
        wid, "卷一/章一", block.id,
        DraftPutRequest(text=block.en + " restarted", base_rev=0,
                        base_output_version=block.output_version), "tester")
    assert restarted.draft.rev == 1


def test_client_draft_id_is_idempotent(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = unit.blocks[1]
    req = DraftPutRequest(text=block.en + " idem", base_rev=0,
                          base_output_version=block.output_version,
                          client_draft_id="same-id")
    first = env["editing"].put_draft(wid, "卷一/章一", block.id, req, "tester")
    second = env["editing"].put_draft(wid, "卷一/章一", block.id, req, "tester")
    assert first.draft.rev == second.draft.rev == 1
    assert first.draft.text == second.draft.text


def test_draft_audit_is_throttled(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = unit.blocks[1]
    before = len(env["repo"].query_audit(action="draft.put", wid=wid))
    for index in range(3):
        env["editing"].put_draft(
            wid, "卷一/章一", block.id,
            DraftPutRequest(text=block.en + " " + str(index), base_rev=index,
                            base_output_version=block.output_version), "tester")
    after = len(env["repo"].query_audit(action="draft.put", wid=wid))
    assert after - before == 1


def test_fill_manifest_uses_normalized_text(services_env):
    env = services_env
    wid, unit = _unit(env)
    texts = {}
    for block in unit.blocks:
        suffix = "   " if block.kind == "body" else ""
        texts[block.id] = block.en + suffix
        env["repo"].add_confirmation(
            wid=wid, unit_id="卷一/章一", block_id=block.id, kind="single",
            fingerprint=sha256_text(texts[block.id]), actor="tester", group_id=None)
    manifest = env["settings"].repo_root / "runtime" / "manifest-test.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    paragraphs = [
        {"source_id": b.source_id, "cn": b.cn, "step3": b.en_step3,
         "en": b.en, "confirmed": False}
        for b in unit.blocks if b.kind != "title"
    ]
    manifest.write_text(json.dumps({
        "schema": 1, "title": "Chapter One", "title_confirmed": False,
        "reviewer": "", "basis": "", "paragraphs": paragraphs,
    }, ensure_ascii=False), encoding="utf-8")
    service = JobService(repo=env["repo"], gateway=env["workspaces"].gateway,
                         workspaces=env["workspaces"], preflight=env["preflight"],
                         settings=env["settings"])
    filled, gaps = service._fill_manifest(wid, "卷一/章一", unit, texts, manifest,
                                          "tester", "依据")
    assert not gaps and filled == 3
    data = json.loads(manifest.read_text(encoding="utf-8"))
    for paragraph in data["paragraphs"]:
        assert paragraph["en"] == paragraph["en"].strip()
        assert not paragraph["en"].endswith(" ")
    assert data["title_confirmed"] is True
    assert data["reviewer"] == "tester"


def test_sentence_count_change_marks_alignment_pending(client):
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    block = unit["blocks"][3]
    resp = client.put(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/drafts/{block['id']}",
        json={"text": "One sentence. Two sentences.", "base_rev": 0,
              "base_output_version": block["output_version"]},
    )
    assert resp.status_code == 200
    refreshed = client.get(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    again = next(b for b in refreshed["blocks"] if b["id"] == block["id"])
    assert again["align_status"] == "pending"
    assert "句级对齐" in (again["align_reason"] or "")
