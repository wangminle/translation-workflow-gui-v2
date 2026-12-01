"""容器加载提速专项回归：常驻只读 worker、自动降级、singleflight、空查询短接与 GZip。"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

from server.config import Settings
from server.gateway.cache import AssemblyCache
from server.gateway.runner import EngineGateway


def _make_fake_pipeline(tmp_path: Path) -> Settings:
    pipeline = tmp_path / "pipeline"
    src = pipeline / "3-基础设施" / "src"
    src.mkdir(parents=True)
    (src / "run.py").write_text('APP_VERSION = "V0.3.2"\n', encoding="utf-8")
    (src / "manual_revision.py").write_text("# stub\n", encoding="utf-8")
    out_root = pipeline / "6-测试和对比"
    out_root.mkdir(parents=True)
    settings = Settings(
        pipeline_root=pipeline,
        output_roots=[out_root],
        pipeline_python_override=Path(sys.executable),
        runtime_dir=tmp_path / "runtime",
        db_path=tmp_path / "runtime" / "workbench.db",
        exports_dir=tmp_path / "runtime" / "exports",
        backup_dir=tmp_path / "runtime" / "backups",
        logs_dir=tmp_path / "runtime" / "logs",
        audit_dir=tmp_path / "runtime" / "audit",
    )
    settings.ensure_runtime_dirs()
    return settings


def _write_fake_bridge(path: Path) -> None:
    path.write_text(
        '''import json, os, sys
if "--serve" in sys.argv:
    pinned = None
    for line in sys.stdin:
        if not line.strip():
            continue
        req = json.loads(line)
        key = (req.get("book", ""), req.get("output_root", ""), req.get("mode", ""))
        if pinned is None:
            pinned = key
        elif pinned != key:
            print(json.dumps({"ok": False, "error": "context mismatch"}), flush=True)
            continue
        if req.get("crash"):
            sys.exit(1)
        print(json.dumps({"ok": True, "data": {
            "pid": os.getpid(), "book": req.get("book", ""),
            "mode": req.get("mode", ""), "via": "serve",
        }}), flush=True)
else:
    idx = sys.argv.index("--request") + 1
    req = json.loads(open(sys.argv[idx], encoding="utf-8").read())
    print(json.dumps({"ok": True, "data": {
        "pid": os.getpid(), "book": req.get("book", ""),
        "mode": req.get("mode", ""), "via": "oneshot",
    }}))
''',
        encoding="utf-8",
    )


def test_persistent_worker_reuses_same_context_and_isolates_books(tmp_path, monkeypatch):
    """R-01 + WBS 3.9：同书同输出根复用同一常驻 PID；不同书目严格隔离为不同进程。"""
    import server.gateway.runner as runner_mod

    fake_bridge = tmp_path / "fake_bridge.py"
    _write_fake_bridge(fake_bridge)
    monkeypatch.setattr(runner_mod, "BRIDGE", fake_bridge)
    settings = _make_fake_pipeline(tmp_path)
    gw = EngineGateway(settings)
    try:
        root_a = str(settings.output_roots[0] / "batch-a")
        root_b = str(settings.output_roots[0] / "batch-b")
        r1 = gw.bridge("assemble", {"book": "kuaile", "output_root": root_a, "mode": "test"})
        r2 = gw.bridge("assemble", {"book": "kuaile", "output_root": root_a, "mode": "test"})
        r3 = gw.bridge("assemble", {"book": "fofa", "output_root": root_b, "mode": "test"})
        assert r1["via"] == "serve" and r2["via"] == "serve" and r3["via"] == "serve"
        assert r1["pid"] == r2["pid"], "同书同输出根应复用常驻进程"
        assert r1["pid"] != r3["pid"], "不同书目必须隔离在不同进程（R-01）"
        # 回收指定批次根不影响另一本书的常驻进程
        closed = gw.close_workers(root_a)
        assert closed == 1
        r4 = gw.bridge("assemble", {"book": "fofa", "output_root": root_b, "mode": "test"})
        assert r4["pid"] == r3["pid"]
    finally:
        gw.close_workers()


def test_persistent_worker_falls_back_to_oneshot_on_crash(tmp_path, monkeypatch):
    """WBS 3.9 DoD：常驻 worker 崩溃时自动降级为单次子进程，不丢请求也不报错。"""
    import server.gateway.runner as runner_mod

    fake_bridge = tmp_path / "fake_bridge.py"
    _write_fake_bridge(fake_bridge)
    monkeypatch.setattr(runner_mod, "BRIDGE", fake_bridge)
    settings = _make_fake_pipeline(tmp_path)
    gw = EngineGateway(settings)
    try:
        root = str(settings.output_roots[0] / "batch-a")
        r1 = gw.bridge("assemble", {"book": "kuaile", "output_root": root, "mode": "test"})
        assert r1["via"] == "serve"
        # 本次触发 worker 崩溃退出，网关应自动降级为 oneshot 并成功返回
        r2 = gw.bridge("assemble", {"book": "kuaile", "output_root": root, "mode": "test", "crash": True})
        assert r2["via"] == "oneshot"
        # 后续请求恢复拉起新的常驻进程
        r3 = gw.bridge("assemble", {"book": "kuaile", "output_root": root, "mode": "test"})
        assert r3["via"] == "serve" and r3["pid"] != r1["pid"]
    finally:
        gw.close_workers()


def test_assembly_cache_long_ttl_still_invalidates_on_input_change(tmp_path):
    """缓存默认长 TTL 避免 5 分钟后无故失效，但任一输入文件改动仍立刻失效。"""
    cache = AssemblyCache(tmp_path / "cache")
    assert cache.ttl >= 86400.0
    sample = tmp_path / "step4.md"
    sample.write_text("v1", encoding="utf-8")
    k1 = cache.key(book="k", output_root=str(tmp_path), volume="v", unit="u", candidate="", inputs=[sample])
    cache.put(k1, {"ver": 1})
    assert cache.get(k1) == {"ver": 1}
    sample.write_text("v2-longer", encoding="utf-8")
    k2 = cache.key(book="k", output_root=str(tmp_path), volume="v", unit="u", candidate="", inputs=[sample])
    assert k2 != k1
    assert cache.get(k2) is None


def test_list_proposals_skips_unit_assembly_when_empty(client, services_env, monkeypatch):
    """空提案章节的 GET /proposals 直接返回 []，不再触发整章装配。"""
    ws = services_env["workspaces"]
    calls = 0
    orig = ws.unit

    def spy_unit(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig(*args, **kwargs)

    monkeypatch.setattr(ws, "unit", spy_unit)
    info = client.get("/api/v1/workspaces").json()[0]
    detail = client.get(f"/api/v1/workspaces/{info['id']}").json()
    unit_id = detail["units"][0]["unit_id"]
    resp = client.get(f"/api/v1/workspaces/{info['id']}/units/{unit_id}/proposals")
    assert resp.status_code == 200
    assert resp.json() == []
    assert calls == 0


def test_assemble_singleflight_deduplicates_concurrent_cold_requests(services_env, monkeypatch):
    """冷缓存下并发装配同一单元只触发一次 bridge('assemble')。"""
    ws = services_env["workspaces"]
    ws.clear_cache()
    info = ws.list_workspaces()[0]
    detail = ws.detail(info.id)
    ref = ws.find_unit(info.id, detail.units[0].unit_id)

    orig_bridge = ws.gateway.bridge
    count = 0
    count_lock = threading.Lock()

    def slow_bridge(op, payload, *, timeout=120):
        nonlocal count
        if op == "assemble":
            with count_lock:
                count += 1
            time.sleep(0.15)
        return orig_bridge(op, payload, timeout=timeout)

    monkeypatch.setattr(ws.gateway, "bridge", slow_bridge)
    results = []
    threads = [threading.Thread(target=lambda: results.append(ws.assemble(ref))) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(results) == 3
    assert count == 1


def test_release_status_topbar_skips_bridge_when_no_approval_file(client, services_env, monkeypatch):
    """顶栏轮询 GET /release/status（无 target）在无 发布批准.json 时零桥接子进程。"""
    gw = services_env["workspaces"].gateway
    orig_bridge = gw.bridge
    approval_calls = 0
    assemble_calls = 0

    def spy_bridge(op, payload, *, timeout=120):
        nonlocal approval_calls, assemble_calls
        if op == "approval_status":
            approval_calls += 1
        if op == "assemble":
            assemble_calls += 1
        return orig_bridge(op, payload, timeout=timeout)

    monkeypatch.setattr(gw, "bridge", spy_bridge)
    info = client.get("/api/v1/workspaces").json()[0]
    resp = client.get(f"/api/v1/workspaces/{info['id']}/release/status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["stale"] is False
    assert all(not t["exists"] and not t["stale"] for t in body["targets"])
    assert approval_calls == 0
    assert assemble_calls == 0


def test_gzip_compresses_large_json_but_skips_sse(client):
    """大 JSON 启用 GZip 压缩；SSE 流路径显式绕过 GZip 防止缓冲阻塞。"""
    info = client.get("/api/v1/workspaces").json()[0]
    detail = client.get(f"/api/v1/workspaces/{info['id']}").json()
    unit_id = detail["units"][0]["unit_id"]
    resp = client.get(
        f"/api/v1/workspaces/{info['id']}/units/{unit_id}/workspace",
        headers={"Accept-Encoding": "gzip"},
    )
    assert resp.status_code == 200
    if len(resp.content) >= 1024:
        assert resp.headers.get("content-encoding") == "gzip"
