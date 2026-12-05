"""SV-1.2：台账事件流的多阶段只读回放——候选隔离、最新有效事件、按单元筛事件与台账定位。"""
import importlib.util
import json
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "src" / "server" / "gateway" / "bridge_worker.py"


@pytest.fixture(scope="module")
def bridge():
    spec = importlib.util.spec_from_file_location("bridge_worker_step_ledger", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _event(target, stage, en, *, candidate="", to="generated", ts="", **extra):
    return {"action": "stage", "target": target, "stage": stage, "to": to, "en": en,
            "candidate": candidate, "ts": ts or f"t-{stage}", **extra}


def test_fold_keeps_latest_event_per_candidate_and_stage(bridge):
    rows = [
        _event("U15-P0002", "step1", "first", ts="t1"),
        _event("U15-P0002", "step1", "second", ts="t2"),
        _event("U15-P0002", "step2", "second step2", ts="t3"),
    ]
    pool = bridge._fold_unit_stages(rows)["U15-P0002"][""]
    assert pool["step1"]["en"] == "second" and pool["step1"]["ts"] == "t2"
    assert pool["step2"]["en"] == "second step2"


def test_fold_isolates_candidates_and_never_mixes_them(bridge):
    """R-01：Step 2 显示候选 A、Step 4 显示候选 B 的串台绝不能发生。"""
    rows = [
        {"action": "select_candidate", "unit": "U15", "candidate": "B"},
        _event("U15-P0002", "step1", "single run", candidate=""),
        _event("U15-P0002", "step1", "candidate A", candidate="A"),
        _event("U15-P0002", "step2", "candidate B", candidate="B"),
        _event("U15-P0002", "step3", "unlabelled", candidate=None),
    ]
    pools = bridge._fold_unit_stages(rows)["U15-P0002"]
    assert pools[""]["step1"]["en"] == "single run"
    assert pools["A"]["step1"]["en"] == "candidate A"
    assert pools["B"]["step2"]["en"] == "candidate B"
    # 未标候选的事件并入该单元已选候选（上游 BUG-349 口径），不落进 A，也不落进空串池。
    assert pools["B"]["step3"]["en"] == "unlabelled"
    assert "step3" not in pools[""] and "step3" not in pools["A"]


def test_fold_unlabelled_event_uses_selected_then_single_real_candidate(bridge):
    rows = [
        _event("U15-P0002", "step1", "A text", candidate="A"),
        _event("U15-P0002", "step4", "unlabelled", candidate=None),
    ]
    # 只有一个真实候选时并入它；空串是真实键，不按 falsy 处理。
    assert bridge._fold_unit_stages(rows)["U15-P0002"]["A"]["step4"]["en"] == "unlabelled"
    rows += [_event("U15-P0002", "step1", "B text", candidate="B"),
             _event("U15-P0002", "step3", "still unlabelled", candidate=None)]
    assert bridge._fold_unit_stages(rows)["U15-P0002"][""]["step3"]["en"] == "still unlabelled"


def test_read_unit_events_keeps_only_this_unit_and_candidate_context(bridge, tmp_path):
    rows = [
        {"action": "select_candidate", "unit": "U15", "candidate": "B"},
        _event("U15-P0002", "step1", "mine", candidate="B"),
        _event("U115-P0002", "step1", "unit number merely shares digits", candidate="B"),
        _event("U16-P0002", "step1", "other unit", candidate="B"),
        {"action": "activation_commit", "plan": "p1"},
        {"action": "lease", "unit": "U15", "gen": 1},
        {"action": "issue_open", "issue": "i1", "scope": ["U15-P0002"]},
    ]
    path = tmp_path / "kuaile.events.jsonl"
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
                    encoding="utf-8")
    got = bridge._read_unit_events(path, "U15")
    assert [(row["action"], row.get("target") or row.get("unit") or row.get("plan"))
            for row in got] == [
        ("select_candidate", "U15"), ("stage", "U15-P0002"), ("activation_commit", "p1")]


def test_read_unit_events_tolerates_missing_file_and_broken_line(bridge, tmp_path):
    assert bridge._read_unit_events(tmp_path / "absent.events.jsonl", "U15") == []
    path = tmp_path / "kuaile.events.jsonl"
    path.write_text('{"action": "stage", "target": "U15-P0002"\n'
                    + json.dumps(_event("U15-P0002", "step1", "ok")) + "\n", encoding="utf-8")
    assert [row["en"] for row in bridge._read_unit_events(path, "U15")] == ["ok"]


def test_ledger_event_paths_prefers_batch_ledger_and_isolates(bridge, tmp_path):
    class Book:
        def events_path(self):
            return tmp_path / "book" / "kuaile.events.jsonl"

    book = Book()
    book.events_path().parent.mkdir()
    book.events_path().write_text("", encoding="utf-8")
    batch = tmp_path / "batch"
    # 没有批次内台账：只有台账启用时才读书目事件流。
    assert bridge._ledger_event_paths(book, batch, False, "kuaile") == []
    assert bridge._ledger_event_paths(book, batch, True, "kuaile") == [book.events_path()]
    # 批次自带 .ledger：只读批次内台账，不回读书目共用账（防测试/生产串账）。
    (batch / ".ledger").mkdir(parents=True)
    local = batch / ".ledger" / "kuaile.events.jsonl"
    local.write_text("", encoding="utf-8")
    assert bridge._ledger_event_paths(book, batch, True, "kuaile") == [local]
    assert bridge._ledger_event_paths(book, batch, False, "kuaile") == [local]
