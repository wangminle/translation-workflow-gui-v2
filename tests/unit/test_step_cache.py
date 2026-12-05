"""SV-1.4：装配缓存指纹与格式版本；以及快照到领域模型的映射（含无快照的旧装配）。"""
import json

import server.gateway.cache as cache_mod
from server.gateway.cache import AssemblyCache
from server.services.workspaces import WorkspaceService


def test_assembly_cache_format_bump_leaves_old_entries_unreachable(tmp_path, monkeypatch):
    assert cache_mod.CACHE_FORMAT == 2
    sample = tmp_path / "input.json"
    sample.write_text("{}", encoding="utf-8")
    cache = AssemblyCache(tmp_path / "cache")
    scope = dict(book="kuaile", output_root="/o", volume="卷二", unit="生命无常", candidate="",
                 inputs=[sample])
    new_key = cache.key(**scope)
    monkeypatch.setattr(cache_mod, "CACHE_FORMAT", 1)
    old_key = cache.key(**scope)
    monkeypatch.undo()
    assert old_key != new_key
    cache.put(old_key, {"blocks": [{"id": "U15-P0001"}]})   # 升级前写出的旧结构缓存
    assert cache.get(old_key) is not None                   # 文件还在（等 TTL 清理）
    assert cache.get(new_key) is None                       # 但新版本按新键够不着它


def _unit_ref(ws: WorkspaceService):
    info = ws.list_workspaces()[0]
    detail = ws.detail(info.id)
    return ws.find_unit(info.id, detail.units[0].unit_id), info.id, detail.units[0].unit_id


def test_cache_inputs_cover_step_json_and_change_the_key(services_env):
    ws: WorkspaceService = services_env["workspaces"]
    ref, _wid, _unit_id = _unit_ref(ws)

    def key() -> str:
        return ws.cache.key(
            book=ref.book_slug or ref.book_name, output_root=str(ref.batch_path),
            volume=ref.volume, unit=ref.unit, candidate=ref.candidate,
            inputs=ws._cache_inputs(ref),
        )

    before = key()
    step_json = ref.step4_path.parent / f"{ref.unit}-第2步-复核-20261101.md.step.json"
    step_json.write_text(json.dumps({"blocks": [], "notes": {"step2_review": "说明"}}), encoding="utf-8")
    assert step_json in ws._cache_inputs(ref)
    assert key() != before
    # 正文不动、只改章节说明原文也必须换键：快照挂载的 notes 随之变化。
    changed = key()
    step_json.write_text(json.dumps({"blocks": [], "notes": {"step2_review": "改写后的说明"}}),
                         encoding="utf-8")
    assert key() != changed


def test_batch_ledger_counts_for_production_batches_too(writable_prod_scenario, tmp_path, monkeypatch):
    """步骤快照对任何批次都读批次内 .ledger，指纹不能只在测试批次时才计入。"""
    from server.db import database
    from server.services.workspaces import get_workspace_service
    from tests.conftest import _reset_singletons, install_fake_engine, make_settings

    settings = make_settings(tmp_path, writable_prod_scenario)
    _reset_singletons(settings)
    install_fake_engine(monkeypatch, writable_prod_scenario, settings)
    settings.ensure_runtime_dirs()
    database.get_database().initialize()
    ws = get_workspace_service()
    ref, _wid, _unit_id = _unit_ref(ws)
    assert ref.batch_kind == "production"
    ledger = ref.batch_path / ".ledger"
    ledger.mkdir()
    events = ledger / "demo.events.jsonl"
    events.write_text("{}\n", encoding="utf-8")
    assert events in ws._cache_inputs(ref)


def test_unit_model_carries_step_snapshots_and_unit_step_meta(services_env, scenario):
    ws: WorkspaceService = services_env["workspaces"]
    ref, wid, unit_id = _unit_ref(ws)
    raw = scenario["workspaces"][ref.candidate]
    raw["blocks"][1]["steps"] = {"step1": {
        "step": "step1", "en": "First draft.", "available": True, "source": "jsonl",
        "output_version": "ov1", "model": "m", "ts": "2026-11-20T16:53:11+08:00",
        "notes": ["P0002：初译。"], "issues": [{"id": "V-C1", "level": "warn", "detail": "长度比 6.75 超出"}],
        "related": ["“samsara”改为 “the cycle of rebirth”。"],
    }}
    raw["unit"].update(available_steps=["step1", "step3", "step4"], step_notes={"step2": "复核说明"},
                       step_sources={"step1": "jsonl", "step3": "markdown", "step4": "markdown"})
    unit = ws.unit(wid, unit_id)
    snapshot = unit.blocks[1].steps["step1"]
    assert (snapshot.step, snapshot.en, snapshot.source, snapshot.available) == (
        "step1", "First draft.", "jsonl", True)
    assert snapshot.output_version == "ov1" and snapshot.model == "m"
    assert snapshot.issues[0].id == "V-C1" and snapshot.issues[0].detail == "长度比 6.75 超出"
    assert snapshot.notes == ["P0002：初译。"] and len(snapshot.related) == 1
    assert unit.blocks[0].steps == {}
    assert unit.available_steps == ["step1", "step3", "step4"]
    assert unit.step_notes == {"step2": "复核说明"}
    assert unit.step_sources == {"step1": "jsonl", "step3": "markdown", "step4": "markdown"}


def test_unit_model_tolerates_assemblies_without_step_snapshots(services_env):
    ws: WorkspaceService = services_env["workspaces"]
    _ref, wid, unit_id = _unit_ref(ws)
    unit = ws.unit(wid, unit_id)
    assert all(block.steps == {} for block in unit.blocks)
    assert unit.available_steps == [] and unit.step_notes == {} and unit.step_sources == {}
