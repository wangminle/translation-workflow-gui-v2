import hashlib
from pathlib import Path

import pytest

from server.domain.errors import Conflict, Unprocessable
from server.domain.models import BorrowRequest, ConfirmRequest, DecisionRequest, DraftPutRequest
from server.services.jobs import JobService
from tests.contract.test_commit_chain import (
    FakeManual, make_job_service, prepare_confirmations, wait_job,
)


def _unit(env):
    wid = env["workspaces"].list_workspaces()[0].id
    return wid, env["workspaces"].unit(wid, "卷一/章一")


def _requested(env, unit, *, block_index=3, text=None, basis="回归测试"):
    from server.domain.models import CommitRequest

    wid = env["workspaces"].list_workspaces()[0].id
    if text is not None:
        env["editing"].put_draft(
            wid, "卷一/章一", unit.blocks[block_index].id,
            DraftPutRequest(text=text, base_rev=0,
                            base_output_version=unit.blocks[block_index].output_version),
            "tester")
        env["editing"].confirm(
            wid, "卷一/章一",
            ConfirmRequest(mode="single", block_ids=[unit.blocks[block_index].id],
                           seen_texts={unit.blocks[block_index].id: text}), "tester")
    req = CommitRequest(unit_id="卷一/章一", basis=basis)
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    return wid, req


def test_flat_book_commits_with_volume_args(services_env, monkeypatch):
    env = services_env
    unit = prepare_confirmations(None, env)
    monkeypatch.setattr(env["workspaces"].gateway, "book",
                        lambda *args, **kwargs: {"mode": "flat"})
    manual = FakeManual(workspace=unit)
    service = make_job_service(env, manual)
    wid, req = _requested(env, unit)
    job = service.submit_commit(wid, req, "tester")
    assert job.params["volume_mode"] is True
    assert job.params["volume"] == "卷一"
    done = wait_job(service, job.id)
    assert done.status == "succeeded", done.error
    assert manual.calls == ["prepare", "apply"]


def test_commit_snapshot_rejects_draft_changed_after_submit(services_env):
    env = services_env
    unit = prepare_confirmations(None, env)
    manual = FakeManual(workspace=unit)
    service = make_job_service(env, manual)
    service._ensure_worker = lambda: None  # 手动驱动，制造提交后排队窗口
    wid, req = _requested(env, unit)
    job = service.submit_commit(wid, req, "tester")
    step4 = Path(unit.step4_path)
    before = step4.read_bytes()

    env["editing"].put_draft(
        wid, "卷一/章一", unit.blocks[3].id,
        DraftPutRequest(text="Changed while queued.", base_rev=0,
                        base_output_version=unit.blocks[3].output_version), "tester")
    service._run_commit(service.repo.get_job(job.id))
    latest = service.get(job.id)
    assert latest.status == "failed"
    assert "提交后草稿" in latest.error
    assert manual.calls == []
    assert step4.read_bytes() == before


def test_rollback_refuses_after_apply_and_on_disk_change(services_env):
    env = services_env
    wid, unit = _unit(env)
    step4 = Path(unit.step4_path)
    backup = env["settings"].repo_root / "runtime" / "rollback-guard.bak"
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(step4.read_bytes())
    service = JobService(repo=env["repo"], gateway=env["workspaces"].gateway,
                         workspaces=env["workspaces"], preflight=env["preflight"],
                         settings=env["settings"])

    applied = env["repo"].create_job(wid=wid, unit_id="卷一/章一", kind="commit",
                                     params={}, steps=[], actor="tester")
    env["repo"].update_job(applied["id"], status="failed",
                           result={"backup": str(backup), "step4": str(step4),
                                   "written_sha256": hashlib.sha256(
                                       step4.read_bytes()).hexdigest(),
                                   "apply_started": True})
    with pytest.raises(Unprocessable) as exc:
        service.rollback(applied["id"], "tester")
    assert exc.value.code == "ROLLBACK_AFTER_APPLY"

    changed = env["repo"].create_job(wid=wid, unit_id="卷一/章一", kind="commit",
                                     params={}, steps=[], actor="tester")
    env["repo"].update_job(changed["id"], status="failed",
                           result={"backup": str(backup), "step4": str(step4),
                                   "written_sha256": "0" * 64})
    with pytest.raises(Conflict) as exc2:
        service.rollback(changed["id"], "tester")
    assert exc2.value.code == "ROLLBACK_DISK_CHANGED"


def test_confirmation_rejects_text_reviewer_did_not_see(client):
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    block = unit["blocks"][0]
    resp = client.post(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/confirmations",
        json={"mode": "single", "block_ids": [block["id"]],
              "seen_texts": {block["id"]: block["en"] + " stale"}},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "CONFIRM_TEXT_MISMATCH"


def test_stale_decision_is_not_attached_after_opinion_change(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = unit.blocks[1]
    opinion = next(op for op in block.opinions if op.severity != "redline")
    env["editing"].put_decision(
        wid, "卷一/章一",
        DecisionRequest(block_id=block.id, opinion_id=opinion.id,
                        action="reject", note="先记录一条真实裁决"),
        "tester")
    # 模拟重新评审后同 ID 意见内容变化：旧裁决的指纹不再匹配。
    env["repo"].upsert_decision(
        wid=wid, unit_id="卷一/章一", block_id=block.id, opinion_id=opinion.id,
        action="accept", note="", replacement=None, actor="tester",
        opinion_sha256="stale-fingerprint")
    reloaded = env["workspaces"].unit(wid, "卷一/章一", use_cache=False)
    again = next(op for op in reloaded.block(block.id).opinions if op.id == opinion.id)
    assert again.decision is None


def test_decision_survives_commit_version_change_but_not_review_change(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = next(block for block in unit.blocks
                 if any(op.severity == "redline" for op in block.opinions))
    opinion = next(op for op in block.opinions if op.severity == "redline")
    env["editing"].put_decision(
        wid, "卷一/章一",
        DecisionRequest(block_id=block.id, opinion_id=opinion.id,
                        action="reject", note="保留原译"),
        "tester")
    for raw in env["scenario"]["workspaces"][unit.candidate]["blocks"]:
        if raw["id"] == block.id:
            raw["output_version"] = "new-step4-and-certificate-version"
    reloaded = env["workspaces"].unit(wid, "卷一/章一", use_cache=False)
    again = next(op for op in reloaded.block(block.id).opinions if op.id == opinion.id)
    assert again.decision is not None and again.decision.action == "reject"

    review_path = Path(unit.review_json)
    review_path.write_text(review_path.read_text(encoding="utf-8") + "\n",
                           encoding="utf-8")
    refreshed = env["workspaces"].unit(wid, "卷一/章一", use_cache=False)
    stale = next(op for op in refreshed.block(block.id).opinions if op.id == opinion.id)
    assert stale.decision is None


def test_borrow_sentence_keeps_other_draft_sentences(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = unit.block("U01-P0002")
    env["editing"].put_draft(
        wid, "卷一/章一", block.id,
        DraftPutRequest(text="First kept. Second changed.", base_rev=0,
                        base_output_version=block.output_version), "tester")
    result = env["editing"].borrow(
        wid, "卷一/章一",
        BorrowRequest(block_id=block.id, from_candidate="B",
                      source_sentence_no=1, target_sentence_no=1,
                      expected_rev=1),
        "tester")
    text = result["draft"]["text"]
    assert "Second changed." in text
    assert text != "First kept. Second changed."
    assert text.endswith(" Second changed.")


def test_borrow_existing_draft_requires_expected_revision(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = unit.block("U01-P0002")
    env["editing"].put_draft(
        wid, "卷一/章一", block.id,
        DraftPutRequest(text="Existing draft.", base_rev=0,
                        base_output_version=block.output_version), "tester")
    with pytest.raises(Conflict) as exc:
        env["editing"].borrow(
            wid, "卷一/章一",
            BorrowRequest(block_id=block.id, from_candidate="B", overwrite=True),
            "tester")
    assert exc.value.code == "DRAFT_REV_REQUIRED"


def test_guard_sentence_refuses_ambiguous_first_match(services_env):
    from server.domain.models import Block, Opinion

    env = services_env
    block = Block(id="P0001", seq=1, kind="body", cn="重复",
                  en="Fix this. Keep this.", en_sentences=["Fix this.", "Keep this."],
                  fingerprint="fp", output_version="ov")
    opinion = Opinion(id="P0001:S01:1", block_id="P0001", code="1.1.3",
                      severity="redline", before="this", after="that",
                      apply_result="guard_rejected")
    with pytest.raises(Unprocessable) as exc:
        env["editing"]._replace_guard_sentence(block.en, block, opinion)
    assert exc.value.code == "GUARD_SENTENCE_AMBIGUOUS"


def test_preflight_blocks_on_external_pipeline_lease(services_env):
    env = services_env
    unit = prepare_confirmations(None, env)
    wid = env["workspaces"].list_workspaces()[0].id
    gateway = env["workspaces"].gateway
    original = gateway.bridge

    def leased(op, payload, *, timeout=120):
        if op == "lease":
            return {"enabled": True, "active": True, "unit_id": "U01",
                    "lease": {"batch": "step1-A", "gen": 3, "expires": "2099-01-01T00:00:00+08:00"}}
        return original(op, payload, timeout=timeout)

    gateway.bridge = leased
    from server.domain.models import CommitRequest

    req = CommitRequest(unit_id="卷一/章一", basis="租约")
    report = env["preflight"].run(wid, req)
    check = next(c for c in report.checks if c.key == "pipeline_idle")
    assert check.ok is False
    assert "租约" in check.message


def test_commit_prevalidates_whole_volume_refresh_before_write(services_env):
    env = services_env
    unit = prepare_confirmations(None, env)
    manual = FakeManual(workspace=unit)
    service = make_job_service(env, manual)
    gateway = env["workspaces"].gateway
    original = gateway.bridge

    def broken_volume(op, payload, *, timeout=120):
        if op == "validate_refresh":
            return {"ok": False, "problems": ["章二 缺本批次 step4"]}
        return original(op, payload, timeout=timeout)

    gateway.bridge = broken_volume
    wid, req = _requested(env, unit, text="A refresh-triggering change.")
    step4 = Path(unit.step4_path)
    before = step4.read_bytes()
    job = service.submit_commit(wid, req, "tester")
    done = wait_job(service, job.id)
    assert done.status == "failed"
    assert "整卷刷新前校验失败" in done.error
    assert manual.calls == []
    assert step4.read_bytes() == before


def test_split_sentences_are_cached_per_text(services_env):
    env = services_env
    wid, unit = _unit(env)
    block = unit.blocks[3]
    env["editing"].put_draft(
        wid, "卷一/章一", block.id,
        DraftPutRequest(text="One sentence. Another sentence.", base_rev=0,
                        base_output_version=block.output_version), "tester")
    gateway = env["workspaces"].gateway
    original = gateway.bridge
    calls = 0

    def counting(op, payload, *, timeout=120):
        nonlocal calls
        if op == "text" and payload.get("action") == "split_en":
            calls += 1
        return original(op, payload, timeout=timeout)

    gateway.bridge = counting
    env["workspaces"].unit(wid, "卷一/章一", use_cache=False)
    env["workspaces"].unit(wid, "卷一/章一", use_cache=False)
    assert calls == 1