"""SV-1.5：真实批次上的 Step 1～4 快照——台账轨与上游逐字符一致、三候选不串台、缺步旧轨零报错。

全部只读：真实台账与批次目录只被读取，不复制也不写入。
"""
from __future__ import annotations

import re

import pytest

from tests.fixtures.step_helpers import StripUStub, load_bridge
from tests.real._support import (
    FOFA_BATCH, KUAILE_LEDGER, KUAILE_SLUG, LEDGER_EVENTS_NAME, assemble,
    fold_ledger_records, sha256_file,
)

pytestmark = pytest.mark.real_pipeline

M5_BATCH = "6-测试和对比/20261130-M5完整形态演示"


def _strip_u(text: str) -> str:
    return re.sub(r"</?u>", "", text or "")


def _upstream_stages(real_root, events, unit_id: str) -> dict:
    """用流水线自己的 ledger_status.fold_events 折叠真实台账：{块, 候选, 阶段} → 阶段记录。"""
    src = real_root / "3-基础设施" / "src"
    python = real_root / "3-基础设施" / ".venv" / "bin" / "python"
    out = {}
    for block_id, block in fold_ledger_records(python, src, events, unit_id)["blocks"].items():
        for candidate, pool in (block.get("candidates") or {}).items():
            for stage, info in (pool or {}).items():
                out[(block_id, candidate, stage)] = info
    return out


def _m5_unit(gateway, real_root) -> dict:
    return assemble(gateway, book=KUAILE_SLUG, output_root=real_root / M5_BATCH, volume="卷二",
                    unit="生命无常", mode="test", batch_date="20261120")


def test_ledger_track_steps_match_upstream_ledger_char_by_char(gateway, real_root):
    data = _m5_unit(gateway, real_root)
    assert data["track"] == "ledger" and len(data["blocks"]) == 15
    assert data["unit"]["available_steps"] == ["step1", "step2", "step3", "step4"]
    assert data["unit"]["step_sources"] == {"step1": "jsonl", "step2": "jsonl", "step3": "jsonl",
                                            "step4": "markdown"}
    events = real_root / M5_BATCH / ".ledger" / LEDGER_EVENTS_NAME
    upstream = _upstream_stages(real_root, events, data["unit"]["unit_id"])
    for block in data["blocks"]:
        assert set(block["steps"]) == {"step1", "step2", "step3", "step4"}, block["id"]
        for step in ("step1", "step2", "step3"):
            info = upstream[(block["id"], "", step)]
            assert info["status"] != "rejected"
            # 台账事件里的英文带 <u> 变动标记；展示用的是去掉标记后的清洗文本。
            assert block["steps"][step]["en"] == _strip_u(info["en"]), (block["id"], step)
            assert block["steps"][step]["source"] == "jsonl"
            assert block["steps"][step]["output_version"] == info["output_version"]
        # Step 4 永远等于当前磁盘清洗文本，而不是台账里的历史版本。
        assert block["steps"]["step4"]["en"] == block["en"]
        assert block["steps"]["step4"]["source"] == "markdown"
    assert not [warning for warning in data["warnings"] if "步骤快照" in warning]


def test_ledger_track_notes_follow_block_ids_and_issues_follow_check(gateway, real_root):
    data = _m5_unit(gateway, real_root)
    steps = {block["id"]: block["steps"] for block in data["blocks"]}
    assert set(data["unit"]["step_notes"]) == {"step2", "step3"}
    assert "逐块说明主要调整" in data["unit"]["step_notes"]["step3"]
    # step3_comments 用 `U15-P0002`：… 的形式点名：该条说明必须挂在这一块上。
    named = steps["U15-P0002"]["step3"]["notes"]
    assert named and all("U15-P0002" in note for note in named), named
    # step2_review 在行文里只写了块编号（P0002、P0005 …），同样要挂到对应的块。
    assert steps["U15-P0002"]["step2"]["notes"]
    assert steps["U15-P0001"]["step3"]["notes"] == [] and steps["U15-P0001"]["step2"]["notes"] == []
    issues = [issue for step in steps.values() for snapshot in step.values() for issue in snapshot["issues"]]
    assert issues and all(issue["id"].startswith("V-") and issue["detail"] for issue in issues)


def test_three_candidates_never_mix_on_real_ledger_events(real_root):
    """R-01：书目共用台账里 U01 的 A/B/C 三候选事件是真实数据，逐候选对照上游折叠结果。"""
    bridge = load_bridge()
    events = real_root / KUAILE_LEDGER / LEDGER_EVENTS_NAME
    before = sha256_file(events)
    rows = bridge._read_unit_events(events, "U01")
    upstream = _upstream_stages(real_root, events, "U01")
    blocks = [{"id": "U01-P0001", "en": "", "en_step3": ""},
              {"id": "U01-P0002", "en": "", "en_step3": ""}]
    seen = {}
    for candidate in ("A", "B", "C"):
        pack, _notes, _sources = bridge._collect_step_snapshots(
            blocks, rp=StripUStub, event_rows=rows, step_json={},
            cand_label=candidate, id_prefix="U01-")
        seen[candidate] = pack
        for block in blocks:
            for step in ("step1", "step2", "step3"):
                snapshot = pack[block["id"]][step]
                assert snapshot["en"] == _strip_u(upstream[(block["id"], candidate, step)]["en"])
                assert snapshot["source"] == "jsonl"
    # 候选之间文本确实不同，而每个候选读到的都只是自己的那一份。
    assert seen["A"]["U01-P0001"]["step2"]["en"] == "Chapter Title Page"
    assert seen["B"]["U01-P0001"]["step2"]["en"] == "Chapter Frontispiece"
    assert seen["C"]["U01-P0001"]["step2"]["en"] == "Chapter Title Page"
    assert sha256_file(events) == before


def test_legacy_batch_has_only_step3_and_step4_without_errors(gateway, real_root):
    data = assemble(gateway, book="fofa", output_root=real_root / FOFA_BATCH, volume="佛法生活",
                    unit="如法修行", mode="production", batch_date="20261113")
    assert data["track"] == "legacy"
    assert data["unit"]["available_steps"] == ["step3", "step4"]
    assert data["unit"]["step_notes"] == {} and len(data["blocks"]) == 49
    for block in data["blocks"]:
        assert set(block["steps"]) == {"step3", "step4"}, block["id"]
        assert block["steps"]["step3"]["notes"] == [] and block["steps"]["step3"]["related"] == []
        assert block["steps"]["step3"]["en"] == block["en_step3"]
        assert block["steps"]["step3"]["source"] == block["steps"]["step4"]["source"] == "markdown"
        assert block["steps"]["step4"]["en"] == block["en"]
    assert not [warning for warning in data["warnings"] if "步骤快照" in warning]
