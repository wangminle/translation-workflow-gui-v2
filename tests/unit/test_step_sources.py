"""SV-1.2 / SV-1.3：step.json 选取、文本来源优先级、候选隔离与质检告警挂载。"""
import hashlib
import json
from pathlib import Path

import pytest

from tests.fixtures.step_helpers import StripUStub, load_bridge, stage_event

BLOCKS = [
    {"id": "U09-P0001", "en": "Title now", "en_step3": "Title step3"},
    {"id": "U09-P0002", "en": "Body step4", "en_step3": "Body step3"},
]


@pytest.fixture(scope="module")
def bridge():
    return load_bridge()


def _write_step_json(folder, name, *, candidate="", blocks=None, upstream=None):
    data = {"schema": "step-output/1", "candidate": candidate, "model": {"name": "model-x"},
            "blocks": blocks or [], "notes": {}, "summary": {}}
    if upstream:
        data["upstream"] = upstream
    path = folder / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_pick_step_json_files_prefers_latest_date_and_matching_candidate(bridge, tmp_path):
    _write_step_json(tmp_path, "章一-第3步-易读性-20261101.md.step.json")
    newest = _write_step_json(tmp_path, "章一-第3步-易读性-20261120.md.step.json")
    cand = _write_step_json(tmp_path, "章一-第3步-易读性-A-20261120.md.step.json", candidate="A")
    assert bridge._pick_step_json_files(tmp_path, "章一", "", _sha) == {3: newest}
    assert bridge._pick_step_json_files(tmp_path, "章一", "A", _sha) == {3: cand}
    assert bridge._pick_step_json_files(tmp_path, "章一", "C", _sha) == {}


def test_pick_step_json_files_follows_upstream_chain_within_chapter(bridge, tmp_path):
    older1 = _write_step_json(tmp_path, "章一-第1步-翻译-20261101.md.step.json")
    older2 = _write_step_json(tmp_path, "章一-第2步-复核-20261101.md.step.json",
                              upstream={"path": "/gone/" + older1.name, "sha256": _sha(older1)})
    step3 = _write_step_json(tmp_path, "章一-第3步-易读性-20261101.md.step.json",
                             upstream={"path": "/gone/" + older2.name, "sha256": _sha(older2)})
    newest2 = _write_step_json(tmp_path, "章一-第2步-复核-20261120.md.step.json")
    # 第 3 步是 11-01 那一轮的：沿 upstream 回溯到同轮的第 2、1 步，而不是日期最新的。
    assert bridge._pick_step_json_files(tmp_path, "章一", "", _sha) == {3: step3, 2: older2, 1: older1}
    # 链路对不上（指纹不符）就只认日期最新的那一步，不硬凑。
    broken = _write_step_json(tmp_path, "章一-第3步-易读性-20261125.md.step.json",
                              upstream={"path": "/gone/" + older2.name, "sha256": "0" * 64})
    assert bridge._pick_step_json_files(tmp_path, "章一", "", _sha) == {3: broken, 2: newest2, 1: older1}


def test_pick_step_json_files_anchors_step3_on_the_one_step4_adopted(bridge, tmp_path):
    adopted_md = "章一-第3步-易读性-20261101.md"
    adopted = _write_step_json(tmp_path, adopted_md + ".step.json")
    # 日期更新、却没有被 Step 4 采纳的试跑稿。
    trial = _write_step_json(tmp_path, "章一-第3步-易读性-20261120.md.step.json")
    assert bridge._pick_step_json_files(tmp_path, "章一", "", _sha, tmp_path / adopted_md) == {3: adopted}
    # 没给采纳路径：退回目录里日期最新的一份。
    assert bridge._pick_step_json_files(tmp_path, "章一", "", _sha) == {3: trial}
    assert bridge._pick_step_json_files(tmp_path, "章一", "", _sha, None) == {3: trial}
    # 采纳的是别的单元 / 别的候选，或对应的 step.json 不存在：同样退回日期最新，不硬认。
    assert bridge._pick_step_json_files(tmp_path, "章一", "", _sha, Path("章二-第3步-易读性-20261101.md")) == {3: trial}
    assert bridge._pick_step_json_files(tmp_path, "章一", "B", _sha, Path(adopted_md)) == {}
    assert bridge._pick_step_json_files(tmp_path, "章一", "", _sha, tmp_path / "章一-第3步-易读性-20261102.md") == {3: trial}
    # 多候选：采纳的是 A 的 Step 3，就只认 A 的 step.json。
    cand_a = _write_step_json(tmp_path, "章一-第3步-易读性-A-20261101.md.step.json", candidate="A")
    assert bridge._pick_step_json_files(tmp_path, "章一", "A", _sha, tmp_path / "章一-第3步-易读性-A-20261101.md") == {3: cand_a}


def test_step_json_candidates_do_not_treat_chapter_names_as_glob_patterns(bridge, tmp_path):
    unit = "第1章 [试读]"
    path = _write_step_json(tmp_path, f"{unit}-第2步-复核-20261101.md.step.json")
    assert [item["path"] for item in bridge._step_json_candidates(tmp_path, unit, 2)] == [path]
    assert bridge._pick_step_json_files(tmp_path, unit, "", _sha) == {2: path}
    assert bridge._pick_step_json_files(tmp_path, unit, "", _sha, tmp_path / f"{unit}-第3步-易读性-20261101.md") == {2: path}


def test_collect_prefers_ledger_then_step_json_then_markdown(bridge):
    events = [stage_event("U09-P0001", "step1", "Title first", ts="t1")]
    step_json = {"step2": {"blocks": [{"id": "U09-P0001", "en": "Title <u>second</u>",
                                       "output_version": "ov2", "model_name": "m2"}]}}
    pack, _notes, sources = bridge._collect_step_snapshots(
        BLOCKS, rp=StripUStub, event_rows=events, step_json=step_json, cand_label="", id_prefix="U09-")
    title = pack["U09-P0001"]
    assert (title["step1"]["source"], title["step1"]["ts"]) == ("jsonl", "t1")
    assert (title["step2"]["source"], title["step2"]["en"]) == ("step_json", "Title second")
    assert (title["step3"]["source"], title["step3"]["en"]) == ("markdown", "Title step3")
    assert (title["step4"]["source"], title["step4"]["en"]) == ("markdown", "Title now")
    assert title["step2"]["model"] == "m2" and title["step2"]["output_version"] == "ov2"
    # 正文块没有任何 Step 1 / 2 来源：不出现对应键，而不是给一个空壳。
    assert set(pack["U09-P0002"]) == {"step3", "step4"}
    assert sources == {"step1": "jsonl", "step2": "step_json", "step3": "markdown", "step4": "markdown"}


def test_rejected_or_empty_ledger_event_falls_back_and_step4_is_disk_text(bridge):
    events = [
        stage_event("U09-P0002", "step1", "rejected text", to="rejected"),
        stage_event("U09-P0002", "step2", "", to="accepted"),
        stage_event("U09-P0002", "step4", "ledger copy of step4", to="accepted"),
    ]
    step_json = {"step1": {"blocks": [{"id": "U09-P0002", "en": "json text"}]}}
    pack, _notes, _sources = bridge._collect_step_snapshots(
        BLOCKS, rp=StripUStub, event_rows=events, step_json=step_json, cand_label="", id_prefix="U09-")
    body = pack["U09-P0002"]
    assert (body["step1"]["source"], body["step1"]["en"]) == ("step_json", "json text")
    assert "step2" not in body
    # Step 4 永远是当前磁盘清洗文本（草稿乐观锁的基线），不被台账里的版本顶替。
    assert body["step4"]["en"] == "Body step4"


def test_candidate_label_selects_only_its_own_history(bridge):
    events = [stage_event("U09-P0002", "step2", "from A", candidate="A"),
              stage_event("U09-P0002", "step2", "from B", candidate="B")]
    pack, _notes, _sources = bridge._collect_step_snapshots(
        BLOCKS, rp=StripUStub, event_rows=events, step_json={}, cand_label="B", id_prefix="U09-")
    assert pack["U09-P0002"]["step2"]["en"] == "from B"


def test_check_issues_attach_only_to_their_own_block(bridge):
    step_json = {"step1": {"model": {"name": "m1"}, "blocks": [
        {"id": "U09-P0002", "en": "x", "output_version": "ov", "check": {"level": "warn", "issues": [
            {"id": "V-C1", "level": "warn", "target": "U09-P0002", "detail": "长度比 6.75 超出"},
            {"id": "V-C4", "level": "warn", "target": "U09-P0003", "detail": "相邻块英文重复"},
            {"id": "V-A1", "level": "fail", "detail": "空输出"}]}}]}}
    pack, _notes, _sources = bridge._collect_step_snapshots(
        BLOCKS, rp=StripUStub, event_rows=[], step_json=step_json, cand_label="", id_prefix="U09-")
    snapshot = pack["U09-P0002"]["step1"]
    assert [issue["id"] for issue in snapshot["issues"]] == ["V-C1", "V-A1"]
    assert snapshot["model"] == "m1" and snapshot["output_version"] == "ov"


def test_step_json_maps_by_id_and_by_position_only_when_nothing_matches(bridge):
    legacy = [{"id": "P0001", "en": "Title", "en_step3": "Title"},
              {"id": "P0002", "en": "Body", "en_step3": "Body"}]
    positional = {"step1": {"blocks": [{"id": "U09-P0001", "en": "Ledger title"},
                                        {"id": "U09-P0002", "en": "Ledger body"}]}}
    pack, _notes, _sources = bridge._collect_step_snapshots(
        legacy, rp=StripUStub, event_rows=[], step_json=positional, cand_label="", id_prefix="")
    assert pack["P0002"]["step1"]["en"] == "Ledger body"
    mismatched = {"step1": {"blocks": [{"id": "U77-P0009", "en": "Unrelated"}]}}
    pack, _notes, _sources = bridge._collect_step_snapshots(
        legacy, rp=StripUStub, event_rows=[], step_json=mismatched, cand_label="", id_prefix="")
    assert "step1" not in pack["P0001"] and "step1" not in pack["P0002"]
