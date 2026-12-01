"""第四轮评审修复回归（2026-12-01）：书目配置热重载、桥接超时/淘汰竞态、
装配缓存指纹与锁回收、gzip 协商与 ETag、LWA 派生实例与别名变更。

全部用例不依赖真实流水线、真实 LWA 与网络。
"""
from __future__ import annotations

import importlib.util
import json
import os
import select
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient

from server.config import Settings
from server.domain.errors import WorkbenchError
from server.gateway.runner import EngineGateway
from server.middleware import SafeGZipMiddleware, accepts_gzip
from server.services.workspaces import WorkspaceService, _AssemblyLock

ROOT = Path(__file__).resolve().parents[2]
BRIDGE = ROOT / "src" / "server" / "gateway" / "bridge_worker.py"
LARGE_TEXT = "压缩测试" * 400


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(f"{name}_test", ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


# ---------------- P2：Accept-Encoding 协商与 Range 资源不再压缩 ----------------


def test_accepts_gzip_honours_quality_and_wildcard():
    assert accepts_gzip(b"gzip") is True
    assert accepts_gzip(b"GZIP, deflate") is True
    assert accepts_gzip(b"gzip;q=0.5") is True
    assert accepts_gzip(b"gzip;q=0") is False
    assert accepts_gzip(b"gzip;q=0, identity;q=1") is False
    assert accepts_gzip(b"deflate, br") is False
    assert accepts_gzip(b"*") is True
    assert accepts_gzip(b"*;q=0") is False
    # 显式 gzip 条目优先于通配。
    assert accepts_gzip(b"gzip;q=0, *;q=1") is False
    assert accepts_gzip(b"") is False
    assert accepts_gzip(None) is False


def _gzip_client() -> TestClient:
    app = FastAPI()
    app.add_middleware(SafeGZipMiddleware, minimum_size=1024)

    @app.get("/json")
    def json_large():
        return JSONResponse({"text": LARGE_TEXT})

    @app.get("/asset")
    def asset():
        return Response(content=b"a" * 4096, media_type="application/javascript",
                        headers={"Accept-Ranges": "bytes", "ETag": '"abc123"'})

    return TestClient(app)


def test_client_rejecting_gzip_gets_identity_response():
    client = _gzip_client()
    resp = client.get("/json", headers={"Accept-Encoding": "gzip;q=0, identity;q=1"})
    assert resp.status_code == 200
    assert resp.headers.get("content-encoding") is None
    assert resp.json()["text"] == LARGE_TEXT


def test_wildcard_and_lower_quality_still_compress():
    client = _gzip_client()
    wildcard = client.get("/json", headers={"Accept-Encoding": "*"})
    assert wildcard.headers.get("content-encoding") == "gzip"
    low = client.get("/json", headers={"Accept-Encoding": "gzip;q=0.4"})
    assert low.headers.get("content-encoding") == "gzip"


def test_range_capable_assets_keep_the_original_validator():
    """同一 URL 的 206 直接透传原始字节：压缩表示不得沿用原始强 ETag。"""
    client = _gzip_client()
    resp = client.get("/asset", headers={"Accept-Encoding": "gzip"})
    assert resp.status_code == 200
    assert resp.headers.get("content-encoding") is None
    assert resp.headers.get("etag") == '"abc123"'
    assert resp.headers.get("accept-ranges") == "bytes"


# ---------------- P1：常驻桥接在书目 TOML 变化后重载配置 ----------------


_FAKE_BOOK_CONFIG = '''
from pathlib import Path

BOOKS_DIR = Path(__file__).resolve().parent.parent / "books"


class Book:
    def __init__(self, name: str):
        self.slug = "demo"
        self.name = name
        self.mode = "volume"
        self.source_md = Path("/nonexistent/source.md")
        self.has_preface = False
        self.preface_unit = ""
        self.default_volume = "卷一"
        self.volume_numbers = {}
        self.ledger = None

    def canonical_ledger_dir(self) -> Path:
        return Path("/nonexistent/ledger")

    def toml_path(self) -> Path:
        return BOOKS_DIR / "demo.toml"


def _load():
    name = BOOKS_DIR.joinpath("demo.toml").read_text(encoding="utf-8").split('"')[1]
    return {"demo": Book(name)}


BOOKS = _load()


def current():
    return next(iter(BOOKS.values()))


def reload():
    global BOOKS
    BOOKS = _load()
    return BOOKS
'''


class _LineReader:
    def __init__(self, stream):
        self.stream = stream
        self.fd = stream.fileno()
        self.buf = b""

    def read(self, timeout: float = 10.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            newline = self.buf.find(b"\n")
            if newline >= 0:
                line, self.buf = self.buf[:newline], self.buf[newline + 1:]
                return json.loads(line.decode("utf-8"))
            remaining = deadline - time.monotonic()
            assert remaining > 0, "等待桥接响应超时"
            ready, _, _ = select.select([self.fd], [], [], remaining)
            assert ready, "等待桥接响应超时"
            chunk = os.read(self.fd, 65536)
            assert chunk, "桥接进程已退出"
            self.buf += chunk


def test_persistent_bridge_reloads_book_config_on_toml_change(tmp_path):
    """常驻 --serve 进程在书目 TOML 改动后必须读到新配置（含 current()）。"""
    pipeline = tmp_path / "pipeline"
    src = pipeline / "3-基础设施" / "src"
    books = pipeline / "3-基础设施" / "books"
    src.mkdir(parents=True)
    books.mkdir(parents=True)
    (books / "demo.toml").write_text('name = "旧书名"\n', encoding="utf-8")
    (src / "book_config.py").write_text(_FAKE_BOOK_CONFIG, encoding="utf-8")
    for name in ("paragraph_alignment", "review_pipeline", "sentence_alignment",
                 "translate_pipeline"):
        (src / f"{name}.py").write_text("# 空模块\n", encoding="utf-8")

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, str(BRIDGE), "--serve"],
        cwd=str(pipeline / "3-基础设施"), env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
    )
    reader = _LineReader(proc.stdout)
    request = (json.dumps({"op": "books", "pipeline_root": str(pipeline)},
                          ensure_ascii=False) + "\n").encode("utf-8")
    try:
        proc.stdin.write(request)
        proc.stdin.flush()
        first = reader.read()
        assert first["ok"] is True
        assert first["data"]["books"][0]["name"] == "旧书名"
        assert first["data"]["books"][0]["config"].endswith("demo.toml")

        # 长度也变化，保证即使 mtime 精度不足也能被指纹识别。
        (books / "demo.toml").write_text('name = "新的书名v2"\n', encoding="utf-8")
        proc.stdin.write(request)
        proc.stdin.flush()
        second = reader.read()
        assert second["ok"] is True
        assert second["data"]["books"][0]["name"] == "新的书名v2"
    finally:
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        proc.wait(timeout=10)
        if proc.poll() is None:  # pragma: no cover - 防御性清理
            proc.kill()


def test_book_config_reload_failure_keeps_the_worker_serving(tmp_path, monkeypatch):
    """配置写坏时 book_config 用 SystemExit 报错：常驻进程必须保留旧配置继续服务。"""
    spec = importlib.util.spec_from_file_location("bridge_worker_round4", BRIDGE)
    bridge = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(bridge)

    books = tmp_path / "books"
    books.mkdir()
    (books / "demo.toml").write_text('name = "demo"\n', encoding="utf-8")
    calls: list[str] = []

    class _FakeBookConfig:
        BOOKS_DIR = books

        def reload(self):
            calls.append("reload")
            raise SystemExit("✗ 书目配置解析失败")

    monkeypatch.setitem(sys.modules, "book_config", _FakeBookConfig())
    bridge._refresh_book_config()  # 不抛异常
    assert calls == ["reload"]
    assert bridge._BOOK_CONFIG_SIGNATURE is None, "失败时不得把指纹记成已同步"
    bridge._refresh_book_config()  # 下次请求重试
    assert calls == ["reload", "reload"]


# ---------------- P2：装配缓存指纹包含书目 TOML ----------------


def test_cache_inputs_fingerprint_book_config(services_env, tmp_path, monkeypatch):
    ws: WorkspaceService = services_env["workspaces"]
    info = ws.list_workspaces()[0]
    detail = ws.detail(info.id)
    ref = ws.find_unit(info.id, detail.units[0].unit_id)

    toml = tmp_path / "demo.toml"
    toml.write_text('name = "demo"\n', encoding="utf-8")
    monkeypatch.setattr(ws.gateway, "book", lambda slug: {"config_files": [str(toml)]})

    def key() -> str:
        return ws.cache.key(
            book=ref.book_slug or ref.book_name, output_root=str(ref.batch_path),
            volume=ref.volume, unit=ref.unit, candidate=ref.candidate,
            inputs=ws._cache_inputs(ref),
        )

    first = key()
    assert toml in ws._cache_inputs(ref)
    # 正文与证书都不动，只改书目配置也必须换键（缓存默认 7 天且持久化）。
    toml.write_text('name = "demo-v2-longer"\n', encoding="utf-8")
    assert key() != first


# ---------------- P3：装配锁按借用计数回收 ----------------


class _SlowLock:
    """模拟「已借出、尚未真正 acquire」：locked() 报 False，旧口径会被误回收。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.acquiring = threading.Event()
        self.release = threading.Event()
        self._first = True

    def __enter__(self):
        if self._first:
            self._first = False
            self.acquiring.set()
            assert self.release.wait(5)
        self._lock.acquire()
        return self

    def __exit__(self, *exc):
        self._lock.release()
        return False

    def locked(self) -> bool:  # 旧实现只看这个
        return False


def test_assembly_entry_survives_reclamation_while_borrowed(services_env):
    ws: WorkspaceService = services_env["workspaces"]
    with ws._assemble_locks_guard:
        entry = ws._assemble_locks.setdefault("same", _AssemblyLock())
    slow = _SlowLock()
    entry.lock = slow  # type: ignore[assignment]

    holder = threading.Thread(target=lambda: _enter_and_wait(ws, "same", slow.release))
    holder.start()
    assert slow.acquiring.wait(5)
    try:
        # 超过旧阈值 512：清理不能把仍在借用中的条目当空闲删掉。
        for index in range(600):
            with ws._assembly_guard(f"noise-{index}"):
                pass
        assert ws._assemble_locks.get("same") is entry
        assert entry.users == 1
    finally:
        slow.release.set()
        holder.join(5)
    assert "same" not in ws._assemble_locks, "users 归零后条目应被回收"
    assert not [key for key in ws._assemble_locks if key.startswith("noise-")]


def _enter_and_wait(ws: WorkspaceService, key: str, release: threading.Event) -> None:
    with ws._assembly_guard(key):
        release.wait(5)


# ---------------- P2/P3：桥接排队计入预算、借出进程不被淘汰 ----------------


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


def _wait_any_busy(gateway: EngineGateway, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(worker.is_busy() for worker in list(gateway._workers.values())):
            return
        time.sleep(0.01)
    raise AssertionError("常驻桥接调用没有进入忙碌状态")


def test_queued_call_counts_wait_against_its_own_budget(tmp_path, monkeypatch):
    gw = _gateway(tmp_path, monkeypatch)
    try:
        payload = _payload(gw.settings, "a")
        result: dict = {}
        slow = threading.Thread(
            target=lambda: result.setdefault(
                "v", gw.bridge("assemble", {**payload, "sleep": 0.8}, timeout=10)),
        )
        slow.start()
        _wait_any_busy(gw)

        started = time.monotonic()
        with pytest.raises(WorkbenchError) as excinfo:
            gw.bridge("assemble", payload, timeout=0.2)
        elapsed = time.monotonic() - started
        assert excinfo.value.code == "ENGINE_TIMEOUT"
        assert elapsed < 0.6, f"排队等待没有计入超时预算：实际 {elapsed:.2f}s"

        slow.join(10)
        assert result["v"]["via"] == "serve", "排队超时不得打断或杀掉在途调用"
    finally:
        gw.close_workers()


def test_borrowed_worker_is_not_evicted_before_its_call_starts(tmp_path, monkeypatch):
    import server.gateway.runner as runner_mod

    monkeypatch.setattr(runner_mod, "MAX_PERSISTENT_WORKERS", 1)
    gw = _gateway(tmp_path, monkeypatch)
    try:
        first = gw._get_worker(_payload(gw.settings, "a"))
        assert first is not None
        # 已借出但还没进入 call()，且看起来很久没用：淘汰线程不得杀它。
        first.last_used = time.monotonic() - runner_mod.WORKER_IDLE_TTL - 1
        assert gw._get_worker(_payload(gw.settings, "b")) is None
        assert first.alive()
        gw._release_worker(first)
        assert first._borrowed == 0
    finally:
        gw.close_workers()


# ---------------- P2：LWA 派生实例与别名 ----------------


def _write_manifest(app_dir: Path, *, alias: str, source: Path, mount: str,
                    name: str = "翻译工作台（M5 可写演示）") -> None:
    app_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "id": app_dir.name, "name": name, "desiredAlias": alias,
        "sourceDirPath": str(source),
        "container": {"routeMode": "name", "routeHost": alias,
                      "extraVolumes": [f"/pipeline-root:/pipeline:{mount}"]},
    }
    (app_dir / "local-web.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8")


def _deploy_env(tmp_path, monkeypatch):
    module = _load_script("deploy_lwa")
    workspace = tmp_path / "ws"
    (workspace / "apps").mkdir(parents=True)
    pipeline = tmp_path / "pipeline"
    (pipeline / "3-基础设施" / "src").mkdir(parents=True)
    (pipeline / "3-基础设施" / "src" / "run.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    staging = tmp_path / "runtime" / "lwa-source"
    recorded: list[list[str]] = []

    def fake_run(argv, *, capture=False):
        recorded.append(list(argv))
        return types.SimpleNamespace(returncode=0)

    monkeypatch.setattr(module, "run", fake_run)
    monkeypatch.setattr(module, "ensure_env_local", lambda app_dir, config: None)
    monkeypatch.setattr(module, "workspace_root", lambda explicit: workspace)
    return module, workspace, pipeline, staging, recorded


def _lwa_commands(recorded: list[list[str]]) -> list[list[str]]:
    return [cmd for cmd in recorded if cmd and cmd[0] == "lwa"]


def test_deploy_reuses_derived_instance_instead_of_duplicate_import(tmp_path, monkeypatch):
    module, workspace, pipeline, staging, recorded = _deploy_env(tmp_path, monkeypatch)
    _write_manifest(workspace / "apps" / "m5", alias="translation-workbench-demo",
                    source=staging, mount="rw")
    monkeypatch.setattr("sys.argv", [
        "deploy_lwa.py", "--pipeline", str(pipeline), "--workspace", str(workspace),
        "--mode", "test-write", "--instance", "lwa-demo",
        "--alias", "translation-workbench-demo", "--no-restart",
    ])

    assert module.main() == 0
    commands = _lwa_commands(recorded)
    imports = [cmd for cmd in commands if "import" in cmd]
    assert len(imports) == 1
    assert "--update" in imports[0] and "m5" in imports[0], imports[0]
    assert all("lwa-demo" not in cmd for cmd in commands), "重复部署不应再按新导入处理"
    assert not [cmd for cmd in commands if "alias" in cmd], "别名未变化时不应调用别名接口"
    manifest = json.loads((workspace / "apps" / "m5" / "local-web.json").read_text(encoding="utf-8"))
    assert manifest["desiredAlias"] == "translation-workbench-demo"
    assert manifest["container"]["routeHost"] == "translation-workbench-demo"


def test_deploy_without_alias_reuses_sole_same_source_instance(tmp_path, monkeypatch):
    """重复部署省略 --alias 时也应认出唯一同源、同挂载模式的派生实例。"""
    module, workspace, pipeline, staging, recorded = _deploy_env(tmp_path, monkeypatch)
    _write_manifest(workspace / "apps" / "m5", alias="translation-workbench-demo",
                    source=staging, mount="rw")
    monkeypatch.setattr("sys.argv", [
        "deploy_lwa.py", "--pipeline", str(pipeline), "--workspace", str(workspace),
        "--mode", "test-write", "--instance", "lwa-demo", "--no-restart",
    ])

    assert module.main() == 0
    commands = _lwa_commands(recorded)
    imports = [cmd for cmd in commands if "import" in cmd]
    assert len(imports) == 1
    assert "--update" in imports[0] and "m5" in imports[0], imports[0]
    assert all("lwa-demo" not in cmd for cmd in commands)
    assert not [cmd for cmd in commands if "alias" in cmd]
    manifest = json.loads((workspace / "apps" / "m5" / "local-web.json").read_text(encoding="utf-8"))
    assert manifest["desiredAlias"] == "translation-workbench-demo"


def test_deploy_update_without_alias_keeps_instance_value(tmp_path, monkeypatch):
    module, workspace, pipeline, staging, recorded = _deploy_env(tmp_path, monkeypatch)
    _write_manifest(workspace / "apps" / "m5", alias="translation-workbench-demo",
                    source=staging, mount="rw")
    monkeypatch.setattr("sys.argv", [
        "deploy_lwa.py", "--pipeline", str(pipeline), "--workspace", str(workspace),
        "--mode", "test-write", "--instance", "m5", "--no-restart",
    ])

    assert module.main() == 0
    commands = _lwa_commands(recorded)
    assert "--update" in next(cmd for cmd in commands if "import" in cmd)
    assert not [cmd for cmd in commands if "alias" in cmd]
    manifest = json.loads((workspace / "apps" / "m5" / "local-web.json").read_text(encoding="utf-8"))
    assert manifest["desiredAlias"] == "translation-workbench-demo", "省略 --alias 不得改回默认值"
    assert manifest["container"]["routeHost"] == "translation-workbench-demo"


def test_deploy_explicit_alias_goes_through_lwa_alias_interface(tmp_path, monkeypatch):
    module, workspace, pipeline, staging, recorded = _deploy_env(tmp_path, monkeypatch)
    _write_manifest(workspace / "apps" / "m5", alias="translation-workbench-demo",
                    source=staging, mount="rw")
    monkeypatch.setattr("sys.argv", [
        "deploy_lwa.py", "--pipeline", str(pipeline), "--workspace", str(workspace),
        "--mode", "test-write", "--instance", "m5",
        "--alias", "translation-workbench-demo2", "--no-restart",
    ])

    assert module.main() == 0
    commands = _lwa_commands(recorded)
    alias_calls = [cmd for cmd in commands if "alias" in cmd]
    assert len(alias_calls) == 1, commands
    assert alias_calls[0][3:] == ["alias", "set", "m5", "translation-workbench-demo2"]
    # manifest 由 LWA 接口写，脚本本身不得先改成新值（否则接口会判为未变化）。
    manifest = json.loads((workspace / "apps" / "m5" / "local-web.json").read_text(encoding="utf-8"))
    assert manifest["container"]["routeHost"] == "translation-workbench-demo"


def test_find_existing_instance_requires_same_source_and_mount_mode(tmp_path):
    module = _load_script("deploy_lwa")
    workspace = tmp_path / "ws"
    staging = tmp_path / "staging"
    staging.mkdir()
    _write_manifest(workspace / "apps" / "prod", alias="translation-workbench",
                    source=staging, mount="ro")
    _write_manifest(workspace / "apps" / "m5", alias="translation-workbench-demo",
                    source=staging, mount="rw")
    other = tmp_path / "other-staging"
    other.mkdir()
    _write_manifest(workspace / "apps" / "foreign", alias="foreign-alias",
                    source=other, mount="rw")

    assert module.find_existing_instance(
        workspace, staging=staging, alias="translation-workbench-demo",
        mount_mode="rw") == workspace / "apps" / "m5"
    # 同别名但挂载模式不同（只读生产 vs 可写演示）不得互相顶替。
    assert module.find_existing_instance(
        workspace, staging=staging, alias="translation-workbench",
        mount_mode="rw") is None
    assert module.find_existing_instance(
        workspace, staging=staging, alias="foreign-alias",
        mount_mode="rw") is None


def test_find_existing_instance_alias_omitted_requires_single_candidate(tmp_path):
    module = _load_script("deploy_lwa")
    workspace = tmp_path / "ws"
    staging = tmp_path / "staging"
    staging.mkdir()
    _write_manifest(workspace / "apps" / "m5", alias="translation-workbench-demo",
                    source=staging, mount="rw")

    # 唯一候选：省略别名也能唯一确定，重复部署才会按更新处理。
    assert module.find_existing_instance(
        workspace, staging=staging, alias=None,
        mount_mode="rw") == workspace / "apps" / "m5"
    # 再加一个同源同挂载的实例后，省略别名无法判定，不得猜。
    _write_manifest(workspace / "apps" / "m6", alias="translation-workbench-demo2",
                    source=staging, mount="rw")
    assert module.find_existing_instance(
        workspace, staging=staging, alias=None, mount_mode="rw") is None
    # 显式别名仍然精确定位。
    assert module.find_existing_instance(
        workspace, staging=staging, alias="translation-workbench-demo",
        mount_mode="rw") == workspace / "apps" / "m5"


# ---------------- 复查补充回归（R-01/R-05、超时边界、多头协商、LWA 迁移序） ----------------


def test_accepts_gzip_edge_cases_and_multi_header_and_weak_etag():
    assert accepts_gzip("gzip;q=inf") is False
    assert accepts_gzip("gzip;q=1.5") is False
    assert accepts_gzip("x-gzip;q=1, x-gzip;q=0") is False
    assert accepts_gzip("x-gzip;q=0, gzip;q=0.5") is True

    app = FastAPI()
    app.add_middleware(SafeGZipMiddleware, minimum_size=1024)

    @app.get("/etag-json")
    def etag_json():
        return JSONResponse({"text": LARGE_TEXT}, headers={"ETag": '"v1"'})

    client = TestClient(app)
    # 非 Range 响应带强 ETag 压缩后必须降级为弱 ETag（RFC 9110 §8.8.3.3）。
    compressed = client.get("/etag-json", headers={"Accept-Encoding": "gzip"})
    assert compressed.headers.get("content-encoding") == "gzip"
    assert compressed.headers.get("etag") == 'W/"v1"'

    # 多条 Accept-Encoding 请求头必须按逗号合并，前一条 gzip;q=0 不得被后面的 * 覆盖。
    multi = client.get("/etag-json", headers=[("Accept-Encoding", "gzip;q=0"),
                                              ("Accept-Encoding", "*")])
    assert multi.headers.get("content-encoding") is None
    assert multi.headers.get("etag") == '"v1"'


def test_prewrite_ops_always_use_oneshot(tmp_path, monkeypatch):
    """WBS R-05：写前门禁检查（lease / validate_refresh）始终走一次性干净子进程。"""
    import server.gateway.runner as runner_mod

    assert "lease" not in runner_mod.PERSISTENT_BRIDGE_OPS
    assert "validate_refresh" not in runner_mod.PERSISTENT_BRIDGE_OPS
    gw = _gateway(tmp_path, monkeypatch)
    try:
        payload = _payload(gw.settings, "a")
        assert gw.bridge("lease", payload, timeout=5)["via"] == "oneshot"
        assert gw.bridge("validate_refresh", payload, timeout=5)["via"] == "oneshot"
        assert not gw._workers
    finally:
        gw.close_workers()


def test_persistent_bridge_blocks_cross_book_fallback_and_redirects_reload_stdout(tmp_path):
    """重载期间 print 不得污染 JSON 协议；绑定书目被删不得静默回落到默认书（R-01）。"""
    pipeline = tmp_path / "pipeline"
    src = pipeline / "3-基础设施" / "src"
    books = pipeline / "3-基础设施" / "books"
    src.mkdir(parents=True)
    books.mkdir(parents=True)
    (books / "kuaile.toml").write_text('name = "默认书"\n', encoding="utf-8")
    (books / "fofa.toml").write_text('name = "佛法生活"\n', encoding="utf-8")
    (src / "book_config.py").write_text(
        '''import os
from pathlib import Path
BOOKS_DIR = Path(__file__).resolve().parent.parent / "books"
BOOK_ENV = "TRANSLATION_BOOK"
class Book:
    def __init__(self, slug, name):
        self.slug, self.name, self.mode = slug, name, "volume"
        self.source_md = Path("/nonexistent/source.md")
        self.has_preface, self.preface_unit, self.default_volume = False, "", "卷一"
        self.volume_numbers, self.ledger = {}, None
    def canonical_ledger_dir(self): return Path("/nonexistent/ledger")
    def toml_path(self): return BOOKS_DIR / f"{self.slug}.toml"
def _load():
    out = {}
    for p in sorted(BOOKS_DIR.glob("*.toml")):
        out[p.stem] = Book(p.stem, p.read_text(encoding="utf-8").split('"')[1])
    return out
BOOKS = _load()
DEFAULT_BOOK = "kuaile"
def _lookup(v): return BOOKS.get(v)
def current(): return BOOKS[os.environ.get(BOOK_ENV, DEFAULT_BOOK)]
def reset_cache(): pass
def reload():
    global BOOKS
    print("noisy stdout during reload")
    BOOKS = _load()
    if os.environ.get(BOOK_ENV) not in BOOKS:
        os.environ[BOOK_ENV] = DEFAULT_BOOK
    return BOOKS
''',
        encoding="utf-8",
    )
    for name in ("paragraph_alignment", "review_pipeline", "sentence_alignment",
                 "translate_pipeline"):
        (src / f"{name}.py").write_text("# stub\n", encoding="utf-8")

    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, str(BRIDGE), "--serve"],
        cwd=str(pipeline / "3-基础设施"), env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
    )
    reader = _LineReader(proc.stdout)
    req = (json.dumps({"op": "books", "book": "fofa", "pipeline_root": str(pipeline)},
                      ensure_ascii=False) + "\n").encode("utf-8")
    try:
        proc.stdin.write(req)
        proc.stdin.flush()
        first = reader.read()
        assert first["ok"] is True

        # 修改配置（重载会 print 到 stdout）：协议不得损坏。
        (books / "fofa.toml").write_text('name = "佛法生活v2"\n', encoding="utf-8")
        proc.stdin.write(req)
        proc.stdin.flush()
        second = reader.read()
        assert second["ok"] is True
        assert any(b["name"] == "佛法生活v2" for b in second["data"]["books"])

        # 删除绑定书目：book_config.reload() 会试图回落到 kuaile，常驻进程必须报错阻断。
        (books / "fofa.toml").unlink()
        proc.stdin.write(req)
        proc.stdin.flush()
        third = reader.read()
        assert third["ok"] is False
        assert "fofa" in third["error"]
    finally:
        try:
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        proc.wait(timeout=10)
        if proc.poll() is None:
            proc.kill()


def test_bridge_deducts_get_worker_time_and_preserves_worker_on_zero_budget(tmp_path, monkeypatch):
    gw = _gateway(tmp_path, monkeypatch)
    try:
        payload = _payload(gw.settings, "a")
        first = gw.bridge("assemble", payload, timeout=5)
        assert first["via"] == "serve"
        worker = next(iter(gw._workers.values()))

        # 模拟 _get_worker 耗尽了全部预算：直接报超时且不得杀掉健康常驻进程。
        orig_get = gw._get_worker

        def slow_get(p):
            w = orig_get(p)
            time.sleep(0.08)
            return w

        monkeypatch.setattr(gw, "_get_worker", slow_get)
        with pytest.raises(WorkbenchError) as excinfo:
            gw.bridge("assemble", payload, timeout=0.05)
        assert excinfo.value.code == "ENGINE_TIMEOUT"
        assert worker.alive(), "预算在排队/取进程阶段耗尽时不得杀掉健康常驻进程"
    finally:
        gw.close_workers()


def test_call_after_lock_at_expired_deadline_is_busy_not_broken(tmp_path, monkeypatch):
    """预算在拿锁瞬间耗尽：未写入任何字节，须按排队超时处理且不得留下占用中的锁。"""
    import server.gateway.runner as runner_mod

    worker = object.__new__(runner_mod._PersistentBridgeWorker)
    worker.key = ("ctx",)
    worker._lock = threading.Lock()
    worker._busy = False
    worker._borrowed = 0
    worker.last_used = time.monotonic()
    worker._buf = bytearray()
    worker.proc = types.SimpleNamespace(poll=lambda: None, stdin=None, stdout=None)

    with pytest.raises(runner_mod._WorkerBusy):
        worker.call({"op": "assemble"}, timeout=0)
    assert not worker._lock.locked(), "排队超时不得把锁留在占用状态"
    assert worker.proc.poll() is None, "健康进程不应因排队超时被关闭"


def test_pipe_writes_never_exceed_pipe_buf(tmp_path, monkeypatch):
    """macOS/BSD 的 PIPE_BUF 只有 512 B：select 报可写后单次写不得更大，否则会阻塞。"""
    import server.gateway.runner as runner_mod

    read_fd, write_fd = os.pipe()
    try:
        worker = object.__new__(runner_mod._PersistentBridgeWorker)
        worker.proc = types.SimpleNamespace(
            stdin=types.SimpleNamespace(fileno=lambda: write_fd))
        sizes: list[int] = []
        real_write = os.write

        def spy(fd, data):
            sizes.append(len(data))
            return real_write(fd, data)

        monkeypatch.setattr(runner_mod.os, "write", spy)
        payload = b"x" * (runner_mod._PIPE_WRITE_CHUNK * 3 + 7)
        worker._write_all(payload, deadline=time.monotonic() + 2)
        assert sizes and max(sizes) <= runner_mod._PIPE_WRITE_CHUNK

        os.close(write_fd)
        write_fd = -1
        received = b""
        while True:
            chunk = os.read(read_fd, 65536)
            if not chunk:
                break
            received += chunk
        assert received == payload
    finally:
        for fd in (read_fd, write_fd):
            if fd >= 0:
                os.close(fd)


def test_get_worker_closes_evicted_workers_when_spawn_fails(tmp_path, monkeypatch):
    """新建进程抛错时，已从池里摘下的过期进程仍须在 finally 中关闭，避免孤儿进程。"""
    import server.gateway.runner as runner_mod

    gw = _gateway(tmp_path, monkeypatch)
    closed: list[bool] = []

    class _IdleDeadWorker:
        last_used = 0.0

        def is_evictable(self):
            return True

        def alive(self):
            return False

        def close(self):
            closed.append(True)

    gw._workers[("evicted",)] = _IdleDeadWorker()
    monkeypatch.setattr(
        runner_mod.subprocess, "Popen",
        lambda *a, **k: (_ for _ in ()).throw(OSError("spawn failed")),
    )
    with pytest.raises(OSError):
        gw._get_worker(_payload(gw.settings, "a"))
    assert closed == [True]
    gw.close_workers()


def test_cache_inputs_picks_up_new_override_toml_without_books_refresh(services_env, tmp_path, monkeypatch):
    ws: WorkspaceService = services_env["workspaces"]
    info = ws.list_workspaces()[0]
    detail = ws.detail(info.id)
    ref = ws.find_unit(info.id, detail.units[0].unit_id)

    books_dir = tmp_path / "books"
    books_dir.mkdir()
    main_toml = books_dir / "demo.toml"
    main_toml.write_text('name = "demo"\n', encoding="utf-8")
    # 模拟 gateway.book() 返回的是 300s 内的旧缓存（尚不含新覆盖文件）。
    monkeypatch.setattr(ws.gateway, "book", lambda slug: {"config_files": [str(main_toml)]})

    def key() -> str:
        return ws.cache.key(
            book=ref.book_slug or ref.book_name, output_root=str(ref.batch_path),
            volume=ref.volume, unit=ref.unit, candidate=ref.candidate,
            inputs=ws._cache_inputs(ref),
        )

    before = key()
    override_dir = books_dir / "demo"
    override_dir.mkdir()
    override = override_dir / "override.toml"
    override.write_text('[ledger]\nstructure_revision = 2\n', encoding="utf-8")
    assert override in ws._cache_inputs(ref)
    assert key() != before


def test_books_cache_refreshes_when_toml_fingerprint_changes(tmp_path, monkeypatch):
    """书目列表的 300s 缓存必须被 TOML 指纹变化立即击穿，避免 UI 滞后于配置。"""
    gw = _gateway(tmp_path, monkeypatch)
    try:
        books_dir = gw.settings.pipeline_root / "3-基础设施" / "books"
        books_dir.mkdir(parents=True, exist_ok=True)
        toml = books_dir / "demo.toml"
        toml.write_text('name = "旧书名"\n', encoding="utf-8")

        calls: list[str] = []

        def fake_bridge(op, payload, timeout=None):
            calls.append(op)
            return {"books": [{"slug": "demo", "name": "旧书名"}]}

        monkeypatch.setattr(gw, "bridge", fake_bridge)

        assert gw.books()[0]["name"] == "旧书名"
        assert gw.books()[0]["name"] == "旧书名"
        assert calls == ["books"], "指纹未变时应命中缓存"

        toml.write_text('name = "新的书名v2"\n', encoding="utf-8")
        gw.books()
        assert len(calls) == 2, "TOML 变化后应重新取书目"

        override_dir = books_dir / "demo"
        override_dir.mkdir()
        (override_dir / "override.toml").write_text(
            '[ledger]\nstructure_revision = 2\n', encoding="utf-8")
        gw.books()
        assert len(calls) == 3, "新增覆盖目录同样属于指纹变化"
    finally:
        gw.close_workers()


def test_deploy_explicit_alias_runs_lwa_four_step_migration(tmp_path, monkeypatch):
    """非 --no-restart 下变更别名必须先关跟随按新 VITE_BASE 重建，再调 alias set 并恢复跟随。"""
    module, workspace, pipeline, staging, recorded = _deploy_env(tmp_path, monkeypatch)
    _write_manifest(workspace / "apps" / "m5", alias="translation-workbench-demo",
                    source=staging, mount="rw")
    monkeypatch.setattr("sys.argv", [
        "deploy_lwa.py", "--pipeline", str(pipeline), "--workspace", str(workspace),
        "--mode", "test-write", "--instance", "m5",
        "--alias", "translation-workbench-demo2",
    ])

    assert module.main() == 0
    subcommands = [cmd[3:] for cmd in _lwa_commands(recorded)]
    assert ["configure", "m5", "--no-follow-alias-base",
            "--build-env", "VITE_BASE=/translation-workbench-demo2/"] in subcommands
    assert ["rebuild", "m5"] in subcommands
    assert ["alias", "set", "m5", "translation-workbench-demo2"] in subcommands
    assert ["configure", "m5", "--follow-alias-base", "--clear-build-env"] in subcommands
    # 顺序严格正确，且不再额外 restart。
    idx_disable = subcommands.index(["configure", "m5", "--no-follow-alias-base",
                                     "--build-env", "VITE_BASE=/translation-workbench-demo2/"])
    idx_rebuild = subcommands.index(["rebuild", "m5"])
    idx_alias = subcommands.index(["alias", "set", "m5", "translation-workbench-demo2"])
    idx_restore = subcommands.index(["configure", "m5", "--follow-alias-base", "--clear-build-env"])
    assert idx_disable < idx_rebuild < idx_alias < idx_restore
    assert ["restart", "m5"] not in subcommands
