"""M4.4 真实流水线：发布门禁三项工具的真实输出必须被面板原样解析。

只在临时副本上执行：复制《快乐之源》卷三卷四批次与台账到临时测试容器，
分别经 ReleaseService 与直接命令行各跑一遍，断言退出码、阻断/警告条数一致，
且原生产批次与生产台账前后 SHA-256 零变化。
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests.real._support import (
    FOFA_BATCH, KUAILE_EQ_BATCH, KUAILE_LEDGER, KUAILE_SLUG, PRODUCTION_CONTAINER,
    copy_ledger, copy_real_batch, install_services, manifest_diff, sha256_manifest,
)

pytestmark = pytest.mark.real_pipeline

VOLUME = "卷三"


def test_gate_panel_matches_cli_on_real_batch(real_root, real_settings):
    from server.gateway.runner import EngineGateway
    from server.db import Repository, get_database
    from server.services.release import ReleaseService
    from server.services.workspaces import WorkspaceService
    from tests.conftest import _reset_singletons

    batch_source = real_root / KUAILE_EQ_BATCH
    ledger_source = real_root / KUAILE_LEDGER
    production_before = {
        "batch": sha256_manifest(batch_source),
        "ledger": sha256_manifest(ledger_source),
    }
    _reset_singletons(real_settings)
    real_settings.ensure_runtime_dirs()
    get_database().initialize()
    gateway = EngineGateway(real_settings)
    repo = Repository(get_database())
    workspaces = WorkspaceService(settings=real_settings, gateway=gateway, repo=repo)
    service = ReleaseService(workspaces=workspaces, repo=repo, gateway=gateway, settings=real_settings)
    container = real_settings.output_roots[0]
    copy_a = copy_real_batch(batch_source, container / "20261115-快乐之源-卷三卷四-gate", batch_source)
    copy_ledger(ledger_source, copy_a / ".ledger")
    try:
        infos = workspaces.list_workspaces()
        info = next(b for b in infos if Path(b.path).name == copy_a.name)
        targets = service.targets(info.id)
        assert VOLUME in [t.key for t in targets.targets]
        assert targets.track == "ledger", "快乐之源启用了台账，门禁应走台账轨"

        report = service.run_gate(info.id, VOLUME, "volume", actor="real-gate", use_cache=False)
        tools = {g.tool: g for g in report.groups}
        assert set(tools) == {"release_gate", "delivery_format_check", "md_structure_check", "approval"}, report.errors
        assert report.errors == [], report.errors
        for name in ("release_gate", "delivery_format_check"):
            group = tools[name]
            assert group.exit_code in (0, 1), (name, group.exit_code)
            assert group.duration_ms > 0
            # 与终端直跑同一命令：退出码一致，阻断/警告条数一致。
            args = {
                "release_gate": [f"--book={KUAILE_SLUG}", f"--volume={VOLUME}", "check"],
                "delivery_format_check": [f"--root={copy_a}", f"--book={KUAILE_SLUG}", f"--volume={VOLUME}"],
            }[name]
            direct = gateway.run_tool(name, args, book_slug=KUAILE_SLUG, output_root=copy_a, mode="test")
            assert direct.returncode == group.exit_code, name
            stdout = direct.stdout
            if name == "release_gate":
                assert sum(1 for ln in stdout.splitlines() if ln.strip().startswith("✗ ")) == \
                    sum(1 for i in group.items if i.level == "fail"), "FAIL 条数应与终端一致"
                assert sum(1 for ln in stdout.splitlines() if ln.strip().startswith("⚠ ")) == \
                    sum(1 for i in group.items if i.level == "warn"), "WARN 条数应与终端一致"
                assert group.summary and group.summary.startswith("===")
            if name == "delivery_format_check":
                fail_lines = sum(1 for ln in stdout.splitlines() if ln.strip().startswith("✗ "))
                item_fails = sum(1 for i in group.items if i.level == "fail"
                                 and not i.message.startswith("结论："))
                assert fail_lines == item_fails, "FAIL 条数应与终端一致"
                assert group.summary.startswith("结论：")
        structure = tools["md_structure_check"]
        refs = [u for u in workspaces.scanner.find(info.id).units if u.volume == VOLUME]
        direct = [gateway.run_tool("md_structure_check", [f"--root={u.step4_path}"],
                                   book_slug=KUAILE_SLUG, output_root=copy_a, mode="test")
                  for u in refs]
        assert structure.exit_code == max(res.returncode for res in direct)
        assert structure.duration_ms > 0
        item_lines = sum(1 for res in direct for ln in res.stdout.splitlines()
                         if ln.strip().startswith("- "))
        assert item_lines == sum(1 for i in structure.items if i.level != "pass")
        assert all("_work" not in str(u.step4_path) and u.volume == VOLUME for u in refs)
        # 临时副本没有批准记录：批准组为 FAIL，状态为未批准。
        assert report.approval is not None and report.approval.exists is False
        assert report.approval.valid is False and report.approval.problems
        assert report.ok is False
        status = service.status(info.id, VOLUME, "volume")
        assert status.stale is False and status.approval is not None and status.approval.exists is False
        print("快乐之源 / 卷三：", [
            i.message for i in report.all_items() if i.level == "fail" and i.blocks_approval
            and i.tool != "approval"][:8])
    finally:
        shutil.rmtree(container, ignore_errors=True)

    production_after = {
        "batch": sha256_manifest(batch_source),
        "ledger": sha256_manifest(ledger_source),
    }
    assert production_after["batch"] == production_before["batch"], \
        manifest_diff(production_before["batch"], production_after["batch"])
    assert production_after["ledger"] == production_before["ledger"], \
        manifest_diff(production_before["ledger"], production_after["ledger"])


@pytest.mark.parametrize(("source_path", "key", "kind"), [
    (FOFA_BATCH, "佛法生活", "volume"),
    (f"{PRODUCTION_CONTAINER}/20261112-用好你的富缘-正式审核", "卷一", "volume"),
])
def test_legacy_copies_report_real_gate_without_touching_production(real_root, real_settings,
                                                                  source_path, key, kind):
    from server.services.release import ReleaseService

    source = real_root / source_path
    before = sha256_manifest(source)
    copy = copy_real_batch(source, real_settings.output_roots[0] / source.name, source)
    env = install_services(real_settings)
    ws = env["workspaces"]
    release = ReleaseService(workspaces=ws, repo=env["repo"], gateway=env["gateway"], settings=real_settings)
    try:
        info = next(item for item in ws.list_workspaces() if Path(item.path) == copy)
        report = release.run_gate(info.id, key, kind, actor="real-gate", use_cache=False)
        assert report.errors == []
        form = next(group for group in report.groups if group.tool == "delivery_format_check")
        assert form.summary.startswith("结论：") and form.exit_code in (0, 1)
        blockers = [item.message for item in report.all_items() if item.tool != "approval"
                    and item.level == "fail" and item.blocks_approval]
        print(f"{source.name} / {key}: {form.summary}; blockers={blockers[:8]}")
        if source_path == FOFA_BATCH:
            from openpyxl import load_workbook

            from server.services.exchange import ExchangeService

            exchange = ExchangeService(workspaces=ws, repo=env["repo"], gateway=env["gateway"],
                                       editing=env["editing"], settings=real_settings)
            results = exchange.export_sheet(info.id, "佛法生活/如法修行", "real-exchange")
            sheet_path = Path(results["files"][0]["path"])
            workbook = load_workbook(sheet_path, read_only=True)
            try:
                assert "如法修行-单章" in sheet_path.name
                assert max(sheet.max_column for sheet in workbook.worksheets
                           if not sheet.title.strip().startswith("填表说明")) == 10
            finally:
                workbook.close()
    finally:
        after = sha256_manifest(source)
        assert after == before, manifest_diff(before, after)


def test_real_word_readback_rejects_even_partial_paragraph_loss(real_root, real_settings, gateway, tmp_path):
    from docx import Document

    source = real_root / KUAILE_EQ_BATCH
    original, = (source / VOLUME).glob(f"{VOLUME}-英文译文-*.md")
    batch = real_settings.output_roots[0] / "20261115-docx-readback"
    batch.mkdir()
    md = batch / "final.md"
    shutil.copyfile(original, md)
    docx = tmp_path / "converted.docx"
    result = gateway.run_tool("md2docx", [str(md), str(docx)], book_slug=KUAILE_SLUG,
                              output_root=batch, mode="test", writable=True)
    assert result.ok, (result.stdout, result.stderr)
    payload = {"md_path": str(md), "docx_path": str(docx)}
    verified = gateway.bridge("verify_docx", payload)
    assert verified["ok"], verified["problems"]
    document = Document(docx)
    paragraph = next(p for p in document.paragraphs if len(p.text) > 80)
    paragraph.text = paragraph.text[:-1]
    document.save(docx)
    mismatch = gateway.bridge("verify_docx", payload)
    assert not mismatch["ok"]
    assert any("Word 与源稿正文不一致" in problem for problem in mismatch["problems"])


def _confirm_pending_alignment(env, info, unit_id: str) -> None:
    from server.domain.models import AlignmentConfirmRequest
    from server.services.ai import AiService

    ws = env["workspaces"].unit(info.id, unit_id)
    ai = AiService(workspaces=env["workspaces"], editing=env["editing"],
                   repo=env["repo"], gateway=env["gateway"], settings=env["settings"])
    for block in ws.blocks:
        if block.align_status != "pending":
            continue
        draft = env["repo"].get_draft(info.id, unit_id, block.id)
        text = draft["text"] if draft else block.en
        en_count = len(env["workspaces"]._split_en(text))
        groups = [{
            "cn_ids": list(range(1, len(block.cn_sentences) + 1)),
            "en_ids": list(range(1, en_count + 1)),
        }]
        ai.confirm_alignment(info.id, unit_id, AlignmentConfirmRequest(
            block_id=block.id, groups=groups, method="manual"), "real-align-reviewer")


def _commit_unit(env, info, unit_id: str, new_text: str, reviewer: str):
    from server.domain.models import CommitRequest, ConfirmRequest, DecisionRequest, DraftPutRequest
    from tests.real._support import wait_job

    ws = env["workspaces"].unit(info.id, unit_id)
    for block in ws.blocks:
        for opinion in block.opinions:
            if opinion.severity == "redline":
                env["editing"].put_decision(
                    info.id, unit_id,
                    DecisionRequest(block_id=block.id, opinion_id=opinion.id,
                                    action="reject", note="真实验收：保留原译"), reviewer)
    target = ws.blocks[-1]
    env["editing"].put_draft(
        info.id, unit_id, target.id,
        DraftPutRequest(text=new_text, base_rev=0,
                        base_output_version=target.output_version), reviewer)
    _confirm_pending_alignment(env, info, unit_id)
    for block in ws.blocks:
        text = new_text if block.id == target.id else block.en
        result = env["editing"].confirm(
            info.id, unit_id,
            ConfirmRequest(mode="single", block_ids=[block.id],
                           seen_texts={block.id: text}), reviewer)
        assert not result.blocked, (block.id, result.blocked)
    req = CommitRequest(unit_id=unit_id, basis="真实验收核定", reviewer=reviewer)
    report = env["preflight"].run(info.id, req)
    req.acknowledged_warnings = report.warnings
    report = env["preflight"].run(info.id, req)
    assert report.ok, [(c.key, c.message) for c in report.checks if not c.ok]
    job = env["jobs"].submit_commit(info.id, req, reviewer)
    done = wait_job(env["jobs"], job.id)
    assert done.status == "succeeded", done.error
    return done


def test_yonghao_real_legacy_commit_and_redlines_remain_resolved(real_root, real_settings):
    from pathlib import Path

    from tests.real._support import (
        PRODUCTION_CONTAINER, copy_real_batch, install_services, sha256_manifest,
    )

    source = real_root / f"{PRODUCTION_CONTAINER}/20261112-用好你的富缘-正式审核"
    before = sha256_manifest(source)
    copy = copy_real_batch(source, real_settings.output_roots[0] / source.name, source)
    env = install_services(real_settings)
    info = next(item for item in env["workspaces"].list_workspaces() if Path(item.path) == copy)
    unit_id = "卷一/财富要从心头来"
    ws = env["workspaces"].unit(info.id, unit_id)
    target = ws.blocks[-1]
    reviewer = "yonghao-real-reviewer"
    done = _commit_unit(env, info, unit_id, target.en.rstrip() + " Real legacy probe.", reviewer)
    reopened = env["workspaces"].unit(info.id, unit_id, use_cache=False)
    assert reopened.stats.confirmed == reopened.stats.total
    assert all(op.decision is not None and op.decision.action == "reject"
               for block in reopened.blocks for op in block.opinions
               if op.severity == "redline")
    assert done.result.get("changed_blocks")
    assert sha256_manifest(source) == before


def test_real_incomplete_volume_cannot_be_approved_or_exported(real_root, real_settings):
    from pathlib import Path

    from server.domain.errors import Unprocessable
    from server.domain.models import (
        ApproveRequest, ReleaseExportRequest, WarnAcknowledgement,
    )
    from server.services.release import ReleaseService
    from tests.real._support import (
        KUAILE_EQ_BATCH, KUAILE_LEDGER, copy_ledger, copy_real_batch,
        install_services, sha256_manifest,
    )

    source = real_root / KUAILE_EQ_BATCH
    ledger_source = real_root / KUAILE_LEDGER
    before = {"batch": sha256_manifest(source), "ledger": sha256_manifest(ledger_source)}
    copy = copy_real_batch(source, real_settings.output_roots[0] / "20261115-批准导出验收", source)
    copy_ledger(ledger_source, copy / ".ledger")
    env = install_services(real_settings)
    info = next(item for item in env["workspaces"].list_workspaces() if Path(item.path) == copy)
    unit_id = "卷三/内心深处"
    ws = env["workspaces"].unit(info.id, unit_id)
    reviewer = "real-release-reviewer"
    _commit_unit(env, info, unit_id, ws.blocks[-1].en.rstrip() + " Release probe.", reviewer)
    release = ReleaseService(workspaces=env["workspaces"], repo=env["repo"],
                             gateway=env["gateway"], settings=env["settings"])
    report = release.run_gate(info.id, "卷三", "volume", actor=reviewer, use_cache=False)
    acknowledgements = [WarnAcknowledgement(id=item.id, reason="验收：已逐条知悉并评估")
                        for item in report.all_items() if item.level == "warn"]
    blockers = [(item.tool, item.message) for group in report.groups if group.tool != "approval"
                for item in group.items if item.level == "fail" and item.blocks_approval]
    assert blockers, "历史副本如已补齐，应改用正式出件验收，不再作为阻断样本"
    before_attempt = sha256_manifest(copy)
    # 与页面一致：批准带上这份报告的 WARN 指纹，签收理由才算对应审批人看到的告警。
    with pytest.raises(Unprocessable) as exc:
        release.approve(info.id, "卷三", "volume", ApproveRequest(
            approver=reviewer, basis="隔离副本门禁负例", acknowledgements=acknowledgements,
            warn_fingerprint=report.warn_fingerprint), reviewer)
    assert exc.value.code == "RELEASE_GATE_FAILED"
    assert not release.approval(info.id, "卷三", "volume", fresh=True).exists
    with pytest.raises(Unprocessable) as exc:
        release.export(info.id, "卷三", "volume", ReleaseExportRequest(), reviewer)
    assert exc.value.code == "APPROVAL_MISSING"
    assert sha256_manifest(copy) == before_attempt
    # A pre-existing approval file is not sufficient when the current ledger rejects delivery.
    import json

    approval_status = release.approval(info.id, "卷三", "volume", fresh=True)
    approval_path = Path(approval_status.approval_path)
    assert approval_path.is_relative_to(copy)
    approval_path.write_text(json.dumps({"approver": reviewer, "basis": "isolated negative case",
                                         "files": []}), encoding="utf-8")
    stale = release.approval(info.id, "卷三", "volume", fresh=True)
    assert stale.exists and not stale.valid
    assert any("交付" in problem for problem in stale.problems)
    with pytest.raises(Unprocessable) as exc:
        release.export(info.id, "卷三", "volume", ReleaseExportRequest(), reviewer)
    assert exc.value.code == "APPROVAL_INVALID"
    assert sha256_manifest(source) == before["batch"]
    assert sha256_manifest(ledger_source) == before["ledger"]


def test_fofa_source_drift_blocks_commit_without_writing(real_root, real_settings):
    from pathlib import Path

    from server.domain.models import CommitRequest
    from tests.real._support import FOFA_BATCH, copy_real_batch, install_services, sha256_manifest

    source = real_root / FOFA_BATCH
    before = sha256_manifest(source)
    copy = copy_real_batch(source, real_settings.output_roots[0] / source.name, source)
    env = install_services(real_settings)
    info = next(item for item in env["workspaces"].list_workspaces() if Path(item.path) == copy)
    report = env["preflight"].run(info.id, CommitRequest(unit_id="佛法生活/如法修行", basis="源漂移负例"))
    assert not report.ok
    base = next(c for c in report.checks if c.key == "base_fingerprint")
    assert not base.ok and "源漂移" in base.message
    assert sha256_manifest(source) == before
