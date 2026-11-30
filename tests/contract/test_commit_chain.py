import json
import time
from pathlib import Path

import pytest

from server.domain.errors import Unprocessable
from server.domain.models import CommitRequest
from server.gateway.runner import CommandResult
from server.services.jobs import JobService
from tests.conftest import _reset_singletons


def wait_job(job_service, job_id, timeout=30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = job_service.get(job_id)
        if job.status in {"succeeded", "failed", "interrupted"}:
            return job
        time.sleep(0.05)
    raise AssertionError("作业超时未结束")


class FakeManual:
    def __init__(self, *, fail_apply=False, fail_refresh=False, workspace=None):
        self.fail_apply = fail_apply
        self.fail_refresh = fail_refresh
        self.workspace = workspace
        self.calls = []

    def __call__(self, action, *, book_slug, volume, unit, candidate, output_root,
                 mode, manifest=None, volume_mode=True, timeout=900):
        self.calls.append(action)
        if action == "prepare":
            assert manifest is not None
            paragraphs = []
            for block in self.workspace.blocks:
                if block.kind == "title":
                    continue
                paragraphs.append({"source_id": block.source_id, "cn": block.cn,
                                   "step3": block.en_step3, "en": block.en,
                                   "confirmed": False})
            payload = {"schema": 1, "binding": {}, "title": "Chapter One",
                       "title_confirmed": False, "reviewer": "", "basis": "",
                       "paragraphs": paragraphs}
            manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                encoding="utf-8")
            return CommandResult(True, 0, [], stdout="prepare ok")
        if action == "apply":
            if self.fail_apply:
                return CommandResult(False, 1, [], stderr="apply simulated failure")
            data = json.loads(manifest.read_text(encoding="utf-8"))
            assert data["title_confirmed"] is True
            assert all(p["confirmed"] for p in data["paragraphs"])
            cert = Path(str(self.workspace.step4_path) + ".alignment.json")
            obj = json.loads(cert.read_text(encoding="utf-8"))
            import hashlib

            obj["file_sha256"] = hashlib.sha256(
                Path(self.workspace.step4_path).read_bytes()).hexdigest()
            obj["human_review"] = True
            obj["basis"] = data["basis"]
            cert.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
            return CommandResult(True, 0, [], stdout="apply ok")
        if action == "refresh":
            if self.fail_refresh:
                return CommandResult(False, 1, [], stderr="refresh simulated failure")
            out = Path(output_root) / volume / "卷一-英文译文-20261102.md"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("# refreshed\n", encoding="utf-8")
            return CommandResult(True, 0, [], stdout="refresh ok")
        return CommandResult(False, 2, [], stderr="unknown")


def prepare_confirmations(client, env):
    unit = env["workspaces"].unit(env["workspaces"].list_workspaces()[0].id, "卷一/章一")
    for block in unit.blocks:
        for op in block.opinions:
            if op.severity == "redline":
                env["editing"].put_decision(
                    env["workspaces"].list_workspaces()[0].id, "卷一/章一",
                    __import__("server.domain.models", fromlist=["DecisionRequest"]).DecisionRequest(
                        block_id=block.id, opinion_id=op.id, action="reject",
                        note="测试：保留原译"), "tester")
    from server.domain.models import ConfirmRequest

    result = env["editing"].confirm(
        env["workspaces"].list_workspaces()[0].id, "卷一/章一",
        ConfirmRequest(mode="range", block_ids=[b.id for b in unit.blocks],
                       seen_texts={b.id: b.en for b in unit.blocks}), "tester")
    assert not result.blocked, result.blocked
    return unit


def make_job_service(env, manual):
    gateway = env["workspaces"].gateway
    gateway.run_manual = manual
    service = JobService(repo=env["repo"], gateway=gateway,
                         workspaces=env["workspaces"], preflight=env["preflight"],
                         settings=env["settings"])
    service.recover_on_startup()
    return service


def test_preflight_blocks_confirmed_block_until_alignment_is_reviewed(services_env):
    from server.domain.models import AlignmentConfirmRequest, ConfirmRequest, DraftPutRequest
    from server.services.ai import AiService

    env = services_env
    unit = prepare_confirmations(None, env)
    wid, unit_id = unit.workspace_id, unit.unit_id
    block = unit.blocks[3]
    text = block.en + " This is another sentence."
    env["editing"].put_draft(
        wid, unit_id, block.id,
        DraftPutRequest(text=text, base_rev=0, base_output_version=block.output_version), "tester")
    assert not env["editing"].confirm(
        wid, unit_id, ConfirmRequest(mode="single", block_ids=[block.id],
                                    seen_texts={block.id: text}), "tester").blocked
    req = CommitRequest(unit_id=unit_id, basis="Alignment gate")
    preflight = env["preflight"]
    req.acknowledged_warnings = preflight.run(wid, req).warnings
    report = preflight.run(wid, req)
    coverage = next(check for check in report.checks if check.key == "coverage")
    assert not report.ok and not coverage.ok
    assert report.confirmed == report.total
    assert report.gaps == coverage.details["pending_alignment"] == [block.id]
    before = Path(unit.step4_path).read_bytes()
    manual = FakeManual(workspace=unit)
    with pytest.raises(Unprocessable):
        make_job_service(env, manual).submit_commit(wid, req, "tester")
    assert manual.calls == [] and Path(unit.step4_path).read_bytes() == before

    workspaces = env["workspaces"]
    AiService(workspaces=workspaces, repo=env["repo"], gateway=workspaces.gateway,
              settings=env["settings"]).confirm_alignment(
        wid, unit_id, AlignmentConfirmRequest(block_id=block.id, method="manual", groups=[{
            "cn_ids": list(range(1, len(block.cn_sentences) + 1)),
            "en_ids": list(range(1, len(workspaces._split_en(text)) + 1)),
        }]), "tester")
    assert preflight.run(wid, req).ok


def test_commit_success_writes_and_archives(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    from server.domain.models import ConfirmRequest, DraftPutRequest

    env["editing"].put_draft(
        wid, "卷一/章一", unit.blocks[3].id,
        DraftPutRequest(text="A changed closing sentence.", base_rev=0,
                        base_output_version=unit.blocks[3].output_version), "tester")
    env["editing"].confirm(wid, "卷一/章一",
                           ConfirmRequest(mode="single", block_ids=[unit.blocks[3].id],
                           seen_texts={unit.blocks[3].id: "A changed closing sentence."}),
                           "tester")
    before = Path(unit.step4_path).read_bytes()
    manual = FakeManual(workspace=unit)
    service = make_job_service(env, manual)

    req = CommitRequest(unit_id="卷一/章一", basis="测试落稿")
    report = env["preflight"].run(wid, req)
    req.acknowledged_warnings = report.warnings
    job = service.submit_commit(wid, req, "tester")
    done = wait_job(service, job.id)
    assert done.status == "succeeded", done.error
    assert manual.calls == ["prepare", "apply", "refresh"]
    assert all(step.status == "ok" for step in done.steps)
    assert Path(unit.step4_path).read_bytes() != before
    backup = Path(done.result["backup"])
    assert backup.exists() and backup.suffix != ".md"
    assert (env["scenario"]["batch"] / "卷一" / "卷一-英文译文-20261102.md").exists()


def test_commit_apply_failure_rolls_back(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    # 制造一处真实改动，确保备份回滚有意义
    from server.domain.models import ConfirmRequest

    draft = env["editing"].put_draft(
        wid, "卷一/章一", unit.blocks[3].id,
        __import__("server.domain.models", fromlist=["DraftPutRequest"]).DraftPutRequest(
            text="A changed closing sentence.", base_rev=0,
            base_output_version=unit.blocks[3].output_version), "tester")
    env["editing"].confirm(wid, "卷一/章一",
                           ConfirmRequest(mode="single", block_ids=[unit.blocks[3].id],
                           seen_texts={unit.blocks[3].id: "A changed closing sentence."}),
                           "tester")
    original = Path(unit.step4_path).read_bytes()
    manual = FakeManual(fail_apply=True, workspace=unit)
    service = make_job_service(env, manual)
    req = CommitRequest(unit_id="卷一/章一", basis="测试失败回滚")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    job = service.submit_commit(wid, req, "tester")
    done = wait_job(service, job.id)
    assert done.status == "failed"
    assert done.error and "apply" in done.error.lower()
    assert Path(unit.step4_path).read_bytes() == original
    cert = json.loads(Path(str(unit.step4_path) + ".alignment.json").read_text())
    assert not cert.get("human_review")


def test_refresh_failure_keeps_judgement_and_retry(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    from server.domain.models import ConfirmRequest, DraftPutRequest

    env["editing"].put_draft(
        wid, "卷一/章一", unit.blocks[3].id,
        DraftPutRequest(text="A refresh-triggering change.", base_rev=0,
                        base_output_version=unit.blocks[3].output_version), "tester")
    env["editing"].confirm(wid, "卷一/章一",
                           ConfirmRequest(mode="single", block_ids=[unit.blocks[3].id],
                           seen_texts={unit.blocks[3].id: "A refresh-triggering change."}),
                           "tester")
    manual = FakeManual(fail_refresh=True, workspace=unit)
    service = make_job_service(env, manual)
    req = CommitRequest(unit_id="卷一/章一", basis="测试刷新失败")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    job = service.submit_commit(wid, req, "tester")
    done = wait_job(service, job.id)
    assert done.status == "failed"
    assert done.result.get("needs_refresh") is True
    cert = json.loads(Path(str(unit.step4_path) + ".alignment.json").read_text())
    assert cert.get("human_review") is True

    manual.fail_refresh = False
    retry = service.retry_refresh(job.id, "tester")
    done2 = wait_job(service, retry.id)
    assert done2.status == "succeeded", done2.error


def test_refresh_retry_failure_remains_retryable(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    from server.domain.models import ConfirmRequest, DraftPutRequest

    env["editing"].put_draft(
        wid, "卷一/章一", unit.blocks[3].id,
        DraftPutRequest(text="A retry-chain change.", base_rev=0,
                        base_output_version=unit.blocks[3].output_version), "tester")
    env["editing"].confirm(wid, "卷一/章一",
                           ConfirmRequest(mode="single", block_ids=[unit.blocks[3].id],
                           seen_texts={unit.blocks[3].id: "A retry-chain change."}),
                           "tester")
    manual = FakeManual(fail_refresh=True, workspace=unit)
    gateway = env["workspaces"].gateway
    service = make_job_service(env, manual)
    req = CommitRequest(unit_id="卷一/章一", basis="测试重试刷新连续失败")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    job = service.submit_commit(wid, req, "tester")
    done = wait_job(service, job.id)
    assert done.status == "failed"
    assert done.result.get("needs_refresh") is True

    # 第一次重试仍以非零退出失败：必须继续保留 needs_refresh，才能再次重试。
    retry1 = service.retry_refresh(job.id, "tester")
    done1 = wait_job(service, retry1.id)
    assert done1.status == "failed"
    assert done1.result.get("needs_refresh") is True

    # 第二次重试抛异常：同样必须保持可重试状态。
    def crashing(*args, **kwargs):
        action = args[0] if args else kwargs.get("action")
        if action == "refresh":
            raise RuntimeError("simulated retry refresh crash")
        return manual(*args, **kwargs)

    gateway.run_manual = crashing
    retry2 = service.retry_refresh(retry1.id, "tester")
    done2 = wait_job(service, retry2.id)
    assert done2.status == "failed"
    assert done2.result.get("needs_refresh") is True

    gateway.run_manual = manual
    manual.fail_refresh = False
    retry3 = service.retry_refresh(retry2.id, "tester")
    done3 = wait_job(service, retry3.id)
    assert done3.status == "succeeded", done3.error


def test_unexpected_refresh_error_keeps_applied_judgement(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    from server.domain.models import ConfirmRequest, DraftPutRequest

    env["editing"].put_draft(
        wid, "卷一/章一", unit.blocks[3].id,
        DraftPutRequest(text="A changed closing sentence.", base_rev=0,
                        base_output_version=unit.blocks[3].output_version), "tester")
    env["editing"].confirm(wid, "卷一/章一",
                           ConfirmRequest(mode="single", block_ids=[unit.blocks[3].id],
                           seen_texts={unit.blocks[3].id: "A changed closing sentence."}),
                           "tester")
    original = Path(unit.step4_path).read_bytes()
    manual = FakeManual(workspace=unit)

    def refresh_crashes(*args, **kwargs):
        action = args[0] if args else kwargs.get("action")
        if action == "refresh":
            raise RuntimeError("simulated refresh crash")
        return manual(*args, **kwargs)

    service = make_job_service(env, refresh_crashes)
    req = CommitRequest(unit_id="卷一/章一", basis="测试刷新异常")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    job = service.submit_commit(wid, req, "tester")
    done = wait_job(service, job.id)
    assert done.status == "failed"
    assert done.result.get("rolled_back") is False
    assert done.result.get("needs_refresh") is True
    assert Path(unit.step4_path).read_bytes() != original
    cert = json.loads(Path(str(unit.step4_path) + ".alignment.json").read_text())
    assert cert.get("human_review") is True


def test_fill_manifest_rejects_truncated_paragraphs(services_env, tmp_path):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    workspace = prepare_confirmations(None, env)
    service = make_job_service(env, FakeManual(workspace=workspace))
    manifest = tmp_path / "truncated.json"
    manifest.write_text(json.dumps({"paragraphs": [], "title_confirmed": False}),
                        encoding="utf-8")
    with pytest.raises(Unprocessable) as exc:
        service._fill_manifest(wid, "卷一/章一", workspace, {}, manifest, "reviewer", "basis")
    assert exc.value.code == "MANIFEST_COUNT_MISMATCH"


def test_commit_snapshot_rejects_ledger_changed_after_submit(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    ledger_dir = env["scenario"]["batch"] / ".ledger"
    ledger_dir.mkdir(exist_ok=True)
    events = ledger_dir / "demo.events.jsonl"
    from server.util import sha256_file
    events.write_text("ledger-before-submit", encoding="utf-8")
    for data in env["scenario"]["workspaces"].values():
        data["unit"]["ledger_events_sha256"] = sha256_file(events)
    unit = prepare_confirmations(None, env)
    manual = FakeManual(workspace=unit)
    service = make_job_service(env, manual)
    req = CommitRequest(unit_id="卷一/章一", basis="台账快照测试")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    job = service.submit_commit(wid, req, "tester")
    assert service.get(job.id).params["ledger_events_sha256"] == sha256_file(events)
    events.write_text("ledger-changed-after-submit", encoding="utf-8")
    for data in env["scenario"]["workspaces"].values():
        data["unit"]["ledger_events_sha256"] = "ledger-changed-after-submit"
    done = wait_job(service, job.id)
    assert done.status == "failed"
    assert manual.calls == []
    assert "COMMIT_SNAPSHOT_CHANGED" in done.error or "台账" in done.error


def test_commit_disk_change_returns_409(services_env):
    import pytest as _pytest

    from server.domain.errors import DiskArtifactConflict

    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    path = Path(unit.step4_path)
    path.write_text(path.read_text(encoding="utf-8") + "\nExternal CLI change\n",
                    encoding="utf-8")
    service = make_job_service(env, FakeManual(workspace=unit))
    req = CommitRequest(unit_id="卷一/章一", basis="409 测试")
    with _pytest.raises(DiskArtifactConflict) as exc:
        service.submit_commit(wid, req, "tester")
    assert exc.value.status_code == 409
    assert "Step4" in exc.value.message and "变化" in exc.value.message


def test_job_sse_stream_emits_done(services_env):
    env = services_env
    job = env["repo"].create_job(wid="w", unit_id="u", kind="commit", params={},
                                 steps=[{"key": "preflight", "label": "预检", "status": "ok"}],
                                 actor="tester")
    env["repo"].update_job(job["id"], status="succeeded")
    service = JobService(repo=env["repo"], gateway=env["workspaces"].gateway,
                         workspaces=env["workspaces"], preflight=env["preflight"],
                         settings=env["settings"])
    chunks = list(service.stream(job["id"], timeout=2))
    joined = "".join(chunks)
    assert "event: job" in joined
    assert "event: done" in joined
    assert job["id"] in joined
