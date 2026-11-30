"""M3.6 等价性：网页落稿链与手工 CLI 在真实批次上必须字节等价。

流程（两份隔离副本，同一个单元 卷三/内心深处）：
  * 副本 A 走网页链路：EditingService 逐块红线驳回 + 逐块确认 → PreflightService
    七项全绿 → JobService.submit_commit 真实 prepare→回填→apply→refresh；
  * 副本 B 走手工 CLI：Step4Writer 写入同一处正文改动 → gateway.run_manual
    prepare → 按 _fill_manifest 规则回填 → apply → refresh；
  * 比较 Step4 字节、证书实质字段、卷三合订 md、.ledger 追加事件与 fold 记录；
  * 断言生产批次与生产台账的 SHA-256 清单在测试前后完全不变。

关于「同一处正文改动」的入口：副本 A 的改动只能经 EditingService 草稿进入，
因为 PreflightService 的 base_fingerprint 硬门禁会拒绝「Step4 在装配后被外部
改动」（这是工作台刻意保留的不变量）；真正落盘仍由作业里的 Step4Writer 完成。
副本 B 没有网页链路，直接调用同一个 Step4Writer 写盘。两条路径都必须产出
逐字节相同的 Step4 —— 由下面的断言兜住。
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

from server.domain.models import (
    AlignmentConfirmRequest, CommitRequest, ConfirmRequest, DecisionRequest, DraftPutRequest,
)
from server.services.ai import AiService
from server.services.step4_writer import Step4Writer
from tests.real._support import (
    KUAILE_EQ_BATCH, KUAILE_LEDGER, KUAILE_SLUG, TEST_CONTAINER,
    copy_ledger, copy_real_batch, count_lines, fold_ledger_records,
    install_services, ledger_events_path, manifest_diff, normalize_paths,
    normalize_records, sha256_file, sha256_manifest, wait_job,
)

pytestmark = pytest.mark.real_pipeline

VOLUME = "卷三"
UNIT = "内心深处"
UNIT_ID = f"{VOLUME}/{UNIT}"
# 只改一处正文：在末段收尾加一句短句，便于逐字节比对与肉眼识别。
PROBE = " This closing line is the workbench equivalence probe."
REVIEWER = "real-equiv-reviewer"
BLOCK_ID_RE = re.compile(r"^U\d+-P\d{4}(?:\.\d+)*$")
REQUIRED_CONTRACT = ("cert_source", "cert_file", "cert_ids", "counts")


def _final_volume_md(root: Path) -> Path:
    found = [p for p in (root / VOLUME).glob(f"{VOLUME}-英文译文-*.md")
             if p.suffix == ".md" and ".bak" not in p.name]
    assert len(found) == 1, [p.name for p in found]
    return found[0]


def test_web_commit_is_byte_equivalent_to_manual_cli(real_root, real_settings, tmp_path):
    batch_source = real_root / KUAILE_EQ_BATCH
    ledger_source = real_root / KUAILE_LEDGER
    production_before = {
        "batch": sha256_manifest(batch_source),
        "ledger": sha256_manifest(ledger_source),
    }

    env = install_services(real_settings)
    gateway, workspaces = env["gateway"], env["workspaces"]
    editing, preflight, jobs = env["editing"], env["preflight"], env["jobs"]

    container = real_settings.output_roots[0]
    copy_a = copy_real_batch(batch_source, container / "20261115-快乐之源-卷三卷四-等价A",
                             batch_source)
    copy_b = copy_real_batch(batch_source, container / "20261115-快乐之源-卷三卷四-等价B",
                             batch_source)
    copy_ledger(ledger_source, copy_a / ".ledger")
    copy_ledger(ledger_source, copy_b / ".ledger")

    try:
        infos = {Path(b.path).name: b for b in workspaces.list_workspaces()}
        info_a, info_b = infos[copy_a.name], infos[copy_b.name]
        assert info_a.batch_kind == info_b.batch_kind == "test"

        ws_a = workspaces.unit(info_a.id, UNIT_ID)
        ws_b = workspaces.unit(info_b.id, UNIT_ID)
        assert ws_a.track == ws_b.track == "ledger"
        assert [b.id for b in ws_a.blocks] == [b.id for b in ws_b.blocks]
        assert all(BLOCK_ID_RE.match(b.id) for b in ws_a.blocks), [
            b.id for b in ws_a.blocks
        ]
        contract = {check.key: check.ok for check in ws_a.contract}
        assert all(contract[key] for key in REQUIRED_CONTRACT), ws_a.contract

        target_id = ws_a.blocks[-1].id
        new_text = ws_a.blocks[-1].en.rstrip() + PROBE
        assert new_text != ws_a.blocks[-1].en

        # ---- 副本 A：网页链路 ------------------------------------------------
        redlines = [(b.id, op.id) for b in ws_a.blocks for op in b.opinions
                    if op.severity == "redline"]
        assert redlines, "真实单元应含红线意见（含被拦补丁）"
        for block_id, opinion_id in redlines:
            editing.put_decision(
                info_a.id, UNIT_ID,
                DecisionRequest(block_id=block_id, opinion_id=opinion_id,
                                action="reject", note="真实等价性测试：保留原译，不改正文"),
                REVIEWER,
            )
        editing.put_draft(
            info_a.id, UNIT_ID, target_id,
            DraftPutRequest(text=new_text, base_rev=0,
                            base_output_version=ws_a.blocks[-1].output_version),
            REVIEWER,
        )
        for block in ws_a.blocks:
            confirmed = editing.confirm(
                info_a.id, UNIT_ID,
                ConfirmRequest(mode="single", block_ids=[block.id],
                                seen_texts={block.id: new_text if block.id == target_id else block.en}),
                REVIEWER,
            )
            assert not confirmed.blocked, (block.id, confirmed.blocked)

        request = CommitRequest(unit_id=UNIT_ID, basis="", reviewer=REVIEWER)
        probe_report = preflight.run(info_a.id, request)   # 先取知悉清单
        coverage = next(check for check in probe_report.checks if check.key == "coverage")
        pending = coverage.details["pending_alignment"]
        assert target_id in pending and not coverage.ok
        ai = AiService(workspaces=workspaces, repo=env["repo"], gateway=gateway,
                       settings=real_settings)
        for block in workspaces.unit(info_a.id, UNIT_ID).blocks:
            if block.id not in pending:
                continue
            en_count = len(workspaces._split_en(new_text)) if block.id == target_id else len(block.en_sentences)
            # 测试人工确认通道，用整段句组覆盖两侧；这不是对生产稿的审校签收。
            ai.confirm_alignment(info_a.id, UNIT_ID, AlignmentConfirmRequest(
                block_id=block.id, method="manual", groups=[{
                    "cn_ids": list(range(1, len(block.cn_sentences) + 1)),
                    "en_ids": list(range(1, en_count + 1)),
                }]), REVIEWER)
        request.acknowledged_warnings = probe_report.warnings
        report = preflight.run(info_a.id, request)
        failed = [(c.key, c.message) for c in report.checks if not c.ok]
        assert report.ok, failed
        assert report.confirmed == report.total == len(ws_a.blocks)

        # apply 之前证书仍是复制来的原始证书：记下它的指纹，供核对 human_review.binding。
        cert_path_a = Path(str(ws_a.step4_path) + ".alignment.json")
        cert_before_a = sha256_file(cert_path_a)
        events_before_a = count_lines(ledger_events_path(copy_a))
        job = jobs.submit_commit(info_a.id, request, REVIEWER)
        done = wait_job(jobs, job.id)
        steps = {step.key: step.status for step in done.steps}
        assert done.status == "succeeded", (
            done.error,
            [(s.key, s.status, s.detail[-300:]) for s in done.steps if s.status != "ok"],
        )
        assert all(status == "ok" for status in steps.values()), steps
        assert done.result.get("rolled_back") is not True

        reopened = workspaces.unit(info_a.id, UNIT_ID, use_cache=False)
        for block in reopened.blocks:
            for opinion in block.opinions:
                if opinion.severity == "redline":
                    assert opinion.decision is not None, (block.id, opinion.id)
                    assert opinion.decision.action == "reject", (block.id, opinion.id)
        assert reopened.stats.confirmed == reopened.stats.total, (
            reopened.stats.confirmed, reopened.stats.total)

        # ---- 副本 B：手工 CLI ------------------------------------------------
        texts = {block.id: block.en for block in ws_b.blocks}
        texts[target_id] = new_text
        writer = Step4Writer(gateway)
        plan = writer.plan(ws_b, texts)
        assert target_id in plan.changed
        assert set(plan.changed) == set(done.result["changed_blocks"]), (
            plan.changed, done.result["changed_blocks"])
        writer.write(plan)

        manifest = tmp_path / "manifest-by-hand.json"
        prepared = gateway.run_manual(
            "prepare", book_slug=KUAILE_SLUG, volume=VOLUME, unit=UNIT, candidate="",
            output_root=copy_b, mode="test", manifest=manifest, volume_mode=True,
        )
        assert prepared.ok, (prepared.stdout[-1500:], prepared.stderr[-1500:])
        data = json.loads(manifest.read_text(encoding="utf-8"))
        body_blocks = [b for b in ws_b.blocks if b.kind != "title"]
        assert data["title_confirmed"] is False
        assert data["reviewer"] == "" and data["basis"] == ""
        assert len(data["paragraphs"]) == len(body_blocks)
        for block, paragraph in zip(body_blocks, data["paragraphs"]):
            # 与 _fill_manifest 完全一致：正文指纹逐段对齐后才允许置 confirmed。
            assert paragraph["en"] == texts[block.id], block.id
            assert paragraph["source_id"] and paragraph["cn"]
            paragraph["confirmed"] = True
        data["title_confirmed"] = True
        data["reviewer"] = REVIEWER
        data["basis"] = (
            f"网页工作台核定：{len(body_blocks)}/{len(body_blocks)} 段由人显式确认，"
            f"正文指纹逐段匹配。"
        )
        manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8")

        cert_path_b = Path(str(ws_b.step4_path) + ".alignment.json")
        cert_before_b = sha256_file(cert_path_b)
        events_before_b = count_lines(ledger_events_path(copy_b))
        applied = gateway.run_manual(
            "apply", book_slug=KUAILE_SLUG, volume=VOLUME, unit=UNIT, candidate="",
            output_root=copy_b, mode="test", manifest=manifest, volume_mode=True,
        )
        assert applied.ok, (applied.stdout[-1500:], applied.stderr[-1500:])
        refreshed = gateway.run_manual(
            "refresh", book_slug=KUAILE_SLUG, volume=VOLUME, unit=UNIT, candidate="",
            output_root=copy_b, mode="test", volume_mode=True,
        )
        assert refreshed.ok, (refreshed.stdout[-1500:], refreshed.stderr[-1500:])

        # ---- 1) Step4 正文逐字节一致 ----------------------------------------
        step4_a = Path(ws_a.step4_path)
        step4_b = Path(ws_b.step4_path)
        assert step4_a.name == step4_b.name
        bytes_a = step4_a.read_bytes()
        assert bytes_a == step4_b.read_bytes()
        text_a = bytes_a.decode("utf-8")
        assert PROBE.strip() in text_a
        assert "<u>" in text_a and text_a.count("<u>") == text_a.count("</u>")

        # ---- 2) 证书除 at/certified_at/upstream 与路径外一致 ----------------
        cert_a = json.loads(Path(str(step4_a) + ".alignment.json").read_text(encoding="utf-8"))
        cert_b = json.loads(Path(str(step4_b) + ".alignment.json").read_text(encoding="utf-8"))
        assert cert_a["file_sha256"] == cert_b["file_sha256"] == sha256_file(step4_a)
        for key in ("schema", "kind", "source_sha256", "source_ids", "upstream_sha256",
                    "basis"):
            assert cert_a[key] == cert_b[key], key
        assert cert_a["basis"] == (
            f"网页工作台核定：{len(body_blocks)}/{len(body_blocks)} 段由人显式确认，"
            f"正文指纹逐段匹配。"
        )
        # 证书里的绝对路径必须指向各自副本（复制批次时已整体改写）。
        assert cert_a["certified_at"] == str(step4_a.resolve())
        assert cert_b["certified_at"] == str(step4_b.resolve())
        assert cert_a["upstream"] == str(Path(ws_a.step3_path).resolve())
        assert cert_b["upstream"] == str(Path(ws_b.step3_path).resolve())
        assert cert_a["upstream"] != cert_b["upstream"]

        def review_plan(cert: dict, root: Path, cert_digest: str) -> dict:
            """核对 human_review 与各自 prepare 时的证书指纹绑定后归一化比较。

            binding.certificate_sha256 是「prepare 时证书文件」的 SHA-256；两份副本的
            证书只差副本根字符串，因此指纹天然不同 —— 它是路径差异的派生值，单独核对。
            """
            plan = normalize_paths(cert["human_review"], root)
            assert plan["binding"]["certificate_sha256"] == cert_digest
            plan["binding"].pop("certificate_sha256")
            return plan

        plan_a = review_plan(cert_a, copy_a, cert_before_a)
        plan_b = review_plan(cert_b, copy_b, cert_before_b)
        assert plan_a == plan_b
        assert normalize_paths(cert_a["previous_certificate"], copy_a) == \
            normalize_paths(cert_b["previous_certificate"], copy_b)
        ignored = {"at", "certified_at", "upstream"}
        rest_a = {k: normalize_paths(v, copy_a) for k, v in cert_a.items()
                  if k not in ignored}
        rest_b = {k: normalize_paths(v, copy_b) for k, v in cert_b.items()
                  if k not in ignored}
        rest_a["human_review"], rest_b["human_review"] = plan_a, plan_b
        assert rest_a == rest_b

        # ---- 3) 卷三合订 md 归一化副本根后一致 ------------------------------
        md_a, md_b = _final_volume_md(copy_a), _final_volume_md(copy_b)
        assert md_a.name == md_b.name
        volume_a = md_a.read_text(encoding="utf-8").replace(str(copy_a.resolve()), "<COPY>")
        volume_b = md_b.read_text(encoding="utf-8").replace(str(copy_b.resolve()), "<COPY>")
        assert volume_a == volume_b
        assert PROBE.strip() in volume_a

        # ---- 4) .ledger 追加事件与 fold 记录一致 ----------------------------
        def appended(root: Path, baseline: int) -> list[dict]:
            lines = ledger_events_path(root).read_text(encoding="utf-8").splitlines()
            assert len(lines) > baseline, (root, baseline, len(lines))
            return [json.loads(line) for line in lines[baseline:]]

        events_a = appended(copy_a, events_before_a)
        events_b = appended(copy_b, events_before_b)
        stages = {event.get("stage") for event in events_a}
        assert {"step4", "human_review"} <= stages, stages
        assert len(events_a) == len(events_b), (len(events_a), len(events_b))
        assert normalize_records(events_a, copy_a) == normalize_records(events_b, copy_b)

        python = real_settings.pipeline_python
        src_dir = real_settings.infra_src
        folded_a = fold_ledger_records(python, src_dir, ledger_events_path(copy_a),
                                       "U37-", revision=2)
        folded_b = fold_ledger_records(python, src_dir, ledger_events_path(copy_b),
                                       "U37-", revision=2)
        assert folded_a["blocks"], "fold 后应能读到 U37 的块记录"
        assert folded_a["blocks"].keys() == folded_b["blocks"].keys()
        assert normalize_records(folded_a, copy_a) == normalize_records(folded_b, copy_b)
        changed_block = folded_a["blocks"][target_id]
        assert len(changed_block["candidates"]) == 1
        stages_of_block = next(iter(changed_block["candidates"].values()))
        review = stages_of_block["human_review"]
        assert review["origin"] == "human" and review["status"] == "accepted"
        assert review["en"].endswith(PROBE.strip())
        assert stages_of_block["step4"]["status"] == "accepted"

        # ---- 5) 生产批次与生产台账完全未变 ----------------------------------
        production_after = {
            "batch": sha256_manifest(batch_source),
            "ledger": sha256_manifest(ledger_source),
        }
        assert production_after["batch"] == production_before["batch"], \
            manifest_diff(production_before["batch"], production_after["batch"])
        assert production_after["ledger"] == production_before["ledger"], \
            manifest_diff(production_before["ledger"], production_after["ledger"])
    finally:
        shutil.rmtree(container, ignore_errors=True)
        shutil.rmtree(tmp_path / "runtime", ignore_errors=True)


def test_isolation_container_is_the_only_output_root(real_settings):
    """防呆：真实 Settings 只允许写临时测试容器，绝不含生产输出根。"""
    assert [Path(root).resolve() for root in real_settings.output_roots] == [
        (Path(real_settings.repo_root) / TEST_CONTAINER).resolve()
    ]
    assert real_settings.is_test_path(real_settings.output_roots[0])
    assert all(Path(root).name != "7-成果输出" for root in real_settings.output_roots)
