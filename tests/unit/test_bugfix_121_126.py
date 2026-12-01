"""BUG-121～126 回归：压缩类型豁免、缓存版本与淘汰、桥接进程与超时预算。"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.testclient import TestClient

from server.config import Settings
from server.domain.errors import WorkbenchError
from server.gateway.cache import AssemblyCache
from server.gateway.runner import EngineGateway, _PersistentBridgeWorker
from server.middleware import SafeGZipMiddleware


# ---------------- BUG-121 / BUG-122：压缩只作用于文本类完整响应 ----------------

LARGE_TEXT = "压缩测试" * 400  # UTF-8 下远超 1KB 阈值


def _gzip_app() -> TestClient:
    app = FastAPI()
    app.add_middleware(SafeGZipMiddleware, minimum_size=1024)

    @app.get("/json-large")
    def json_large():
        return JSONResponse({"text": LARGE_TEXT})

    @app.get("/json-small")
    def json_small():
        return JSONResponse({"ok": True})

    @app.get("/pdf")
    def pdf():
        return Response(content=b"%PDF-1.7\n" + b"x" * 4096,
                        media_type="application/pdf")

    @app.get("/range")
    def ranged():
        return Response(content=b"x" * 4096, status_code=206,
                        media_type="application/pdf",
                        headers={"Content-Range": "bytes 0-4095/9000",
                                 "Accept-Ranges": "bytes"})

    @app.get("/feed")
    def feed():
        def chunks():
            for _ in range(4):
                yield b"y" * 512
        return StreamingResponse(chunks(), media_type="application/json")

    @app.get("/events/stream")
    def sse():
        def chunks():
            for _ in range(4):
                yield b"data: ping\n\n"
        return StreamingResponse(chunks(), media_type="text/event-stream")

    return TestClient(app)


def test_gzip_compresses_large_json():
    client = _gzip_app()
    resp = client.get("/json-large", headers={"Accept-Encoding": "gzip"})
    assert resp.status_code == 200
    assert resp.headers.get("content-encoding") == "gzip"
    assert resp.json()["text"] == LARGE_TEXT  # httpx 已自动解压


def test_gzip_skips_small_uncompressed_and_binary_payloads():
    client = _gzip_app()
    headers = {"Accept-Encoding": "gzip"}

    small = client.get("/json-small", headers=headers)
    assert small.headers.get("content-encoding") is None

    pdf = client.get("/pdf", headers=headers)
    assert pdf.headers.get("content-encoding") is None
    assert pdf.headers["content-length"] == str(len(pdf.content))

    ranged = client.get("/range", headers=headers)
    assert ranged.status_code == 206
    assert ranged.headers.get("content-encoding") is None
    assert ranged.headers["content-range"] == "bytes 0-4095/9000"


def test_gzip_streams_chunked_text_but_not_sse():
    client = _gzip_app()
    headers = {"Accept-Encoding": "gzip"}

    chunked = client.get("/feed", headers=headers)
    assert chunked.headers.get("content-encoding") == "gzip"
    assert chunked.content == b"y" * 2048

    sse = client.get("/events/stream", headers=headers)
    assert sse.headers.get("content-encoding") is None
    assert sse.text == "data: ping\n\n" * 4

    sse_by_accept = client.get("/json-large", headers={**headers, "Accept": "text/event-stream"})
    assert sse_by_accept.headers.get("content-encoding") is None


def test_gzip_absent_without_client_support():
    client = _gzip_app()
    resp = client.get("/json-large", headers={"Accept-Encoding": "identity"})
    assert resp.headers.get("content-encoding") is None


# ---------------- BUG-123：缓存键绑定代码版本 + 过期淘汰 ----------------


def _cache_key(cache: AssemblyCache, sample: Path) -> str:
    return cache.key(book="k", output_root=str(sample.parent), volume="v",
                     unit="u", candidate="", inputs=[sample])


def test_cache_key_changes_with_code_version(tmp_path):
    sample = tmp_path / "step4.md"
    sample.write_text("v1", encoding="utf-8")
    old = AssemblyCache(tmp_path / "cache", version="0.1.24|V0.3.2")
    new = AssemblyCache(tmp_path / "cache", version="0.1.25|V0.3.2")
    pipeline = AssemblyCache(tmp_path / "cache", version="0.1.24|V0.3.3")
    assert _cache_key(old, sample) != _cache_key(new, sample)
    assert _cache_key(old, sample) != _cache_key(pipeline, sample)


def test_cache_get_deletes_expired_entry(tmp_path):
    cache = AssemblyCache(tmp_path / "cache", ttl=10.0)
    key = "a" * 64
    cache.put(key, {"ver": 1})
    path = tmp_path / "cache" / f"{key}.json"
    old = time.time() - 60
    os.utime(path, (old, old))
    assert cache.get(key) is None
    assert not path.exists()


def test_cache_purge_removes_only_expired_files(tmp_path):
    cache = AssemblyCache(tmp_path / "cache", ttl=10.0)
    fresh, old_key = "b" * 64, "c" * 64
    cache.put(fresh, {"ver": 1})
    cache.put(old_key, {"ver": 1})
    old_path = tmp_path / "cache" / f"{old_key}.json"
    old = time.time() - 60
    os.utime(old_path, (old, old))
    assert cache.purge() == 1
    assert not old_path.exists()
    assert (tmp_path / "cache" / f"{fresh}.json").exists()


# ---------------- BUG-124～126：常驻桥接进程 ----------------


def _make_settings(tmp_path: Path) -> Settings:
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
        '''import json, os, sys, time
if "--serve" in sys.argv:
    for line in sys.stdin:
        if not line.strip():
            continue
        req = json.loads(line)
        if req.get("sleep"):
            time.sleep(float(req["sleep"]))
        print(json.dumps({"ok": True, "data": {"pid": os.getpid(), "via": "serve"}}), flush=True)
else:
    idx = sys.argv.index("--request") + 1
    req = json.loads(open(sys.argv[idx], encoding="utf-8").read())
    marker = req.get("marker")
    if marker:
        open(marker, "w", encoding="utf-8").write("oneshot")
    print(json.dumps({"ok": True, "data": {"pid": os.getpid(), "via": "oneshot"}}))
''',
        encoding="utf-8",
    )


def _gateway(tmp_path, monkeypatch) -> EngineGateway:
    import server.gateway.runner as runner_mod

    fake = tmp_path / "fake_bridge.py"
    _write_fake_bridge(fake)
    monkeypatch.setattr(runner_mod, "BRIDGE", fake)
    return EngineGateway(_make_settings(tmp_path))


def _payload(settings: Settings, book: str, **extra) -> dict:
    return {"book": book, "output_root": str(settings.output_roots[0] / f"batch-{book}"),
            "mode": "test", **extra}


def _wait_busy(worker: _PersistentBridgeWorker, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not worker.is_busy() and time.monotonic() < deadline:
        time.sleep(0.01)
    assert worker.is_busy(), "常驻桥接调用没有进入忙碌状态"


def test_busy_worker_is_not_reclaimed_as_idle(tmp_path, monkeypatch):
    import server.gateway.runner as runner_mod

    gw = _gateway(tmp_path, monkeypatch)
    try:
        payload = _payload(gw.settings, "a")
        worker = gw._get_worker(payload)
        assert worker is not None
        pid = worker.proc.pid
        result: dict = {}
        thread = threading.Thread(
            target=lambda: result.setdefault(
                "v", gw.bridge("assemble", {**payload, "sleep": 1.0}, timeout=10)),
        )
        thread.start()
        _wait_busy(worker)
        # 模拟一次执行已久的长调用：只看 last_used 会误判为过期。
        worker.last_used = time.monotonic() - runner_mod.WORKER_IDLE_TTL - 1
        other = gw._get_worker(_payload(gw.settings, "b"))
        assert other is not None and other is not worker
        assert worker.alive(), "正在执行的常驻进程不得被空闲回收关掉"
        thread.join(timeout=10)
        assert result["v"]["via"] == "serve"
        assert result["v"]["pid"] == pid
    finally:
        gw.close_workers()


def test_worker_cap_falls_back_instead_of_killing_busy_worker(tmp_path, monkeypatch):
    import server.gateway.runner as runner_mod

    monkeypatch.setattr(runner_mod, "MAX_PERSISTENT_WORKERS", 1)
    gw = _gateway(tmp_path, monkeypatch)
    try:
        payload = _payload(gw.settings, "a")
        worker = gw._get_worker(payload)
        assert worker is not None
        result: dict = {}
        thread = threading.Thread(
            target=lambda: result.setdefault(
                "v", gw.bridge("assemble", {**payload, "sleep": 1.0}, timeout=10)),
        )
        thread.start()
        _wait_busy(worker)
        assert gw._get_worker(_payload(gw.settings, "b")) is None
        assert worker.alive(), "达到进程上限时应降级为一次性子进程，而不是杀掉忙碌进程"
        thread.join(timeout=10)
        assert result["v"]["via"] == "serve"
    finally:
        gw.close_workers()


def test_fallback_shares_the_same_timeout_budget(tmp_path, monkeypatch):
    gw = _gateway(tmp_path, monkeypatch)
    marker = tmp_path / "oneshot.marker"
    try:
        payload = _payload(gw.settings, "a", sleep=1.0, marker=str(marker))
        started = time.monotonic()
        with pytest.raises(WorkbenchError) as excinfo:
            gw.bridge("assemble", payload, timeout=0.2)
        elapsed = time.monotonic() - started
        assert excinfo.value.code == "ENGINE_TIMEOUT"
        assert not marker.exists(), "首次尝试已耗尽超时预算时不得再用完整超时重跑"
        assert elapsed < 1.0
    finally:
        gw.close_workers()


class _PartialPipe:
    """每次只写 3 字节的管道：验证写入循环会写完整行。"""

    def __init__(self) -> None:
        self.data = b""

    def write(self, view) -> int:
        chunk = bytes(view[:3])
        self.data += chunk
        return len(chunk)

    def flush(self) -> None:
        return None


class _StalledPipe:
    def write(self, view) -> int:
        return 0

    def flush(self) -> None:
        return None


class _ClosedPipe:
    def write(self, view) -> int:
        raise ValueError("I/O operation on closed file")

    def flush(self) -> None:
        raise ValueError("I/O operation on closed file")

    def close(self) -> None:
        raise ValueError("I/O operation on closed file")


def _bare_worker(stdin) -> _PersistentBridgeWorker:
    from types import SimpleNamespace

    worker = object.__new__(_PersistentBridgeWorker)
    worker.proc = SimpleNamespace(stdin=stdin)  # type: ignore[assignment]
    return worker


def test_write_all_finishes_partial_writes():
    pipe = _PartialPipe()
    worker = _bare_worker(pipe)
    worker._write_all(b'{"op": "assemble"}\n')
    assert pipe.data == b'{"op": "assemble"}\n'


def test_write_all_rejects_stalled_pipe():
    worker = _bare_worker(_StalledPipe())
    with pytest.raises(BrokenPipeError):
        worker._write_all(b"{}\n")


def test_call_turns_closed_pipe_into_worker_broken(tmp_path, monkeypatch):
    gw = _gateway(tmp_path, monkeypatch)
    try:
        payload = _payload(gw.settings, "a")
        worker = gw._get_worker(payload)
        assert worker is not None
        worker.proc.stdin = _ClosedPipe()  # 模拟另一线程已关闭管道
        from server.gateway.runner import _WorkerBroken

        with pytest.raises(_WorkerBroken):
            worker.call({"op": "assemble"}, timeout=1)
    finally:
        gw.close_workers()