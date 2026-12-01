"""Engine Gateway：唯一允许接触流水线的接缝。

职责：
  * 固定解释器与白名单命令（严禁 shell=True）；
  * 环境变量净化（ANTHROPIC_* 等密钥永不进入子进程）；
  * 输出根 / 测试容器 / 隔离台账 / 归档只读的路径守卫；
  * 流水线版本绑定与 doctor 降级；
  * 按 (book, output_root, unit) 的进程内互斥锁。

本模块不 import 任何流水线模块；只读数据经 bridge_worker 子进程获取。
"""
from __future__ import annotations

import atexit
import json
import os
import re
import select
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..config import (
    PRODUCTION_CONTAINER, TEST_CONTAINER, Settings, get_settings,
)
from ..domain.errors import EngineReadOnly, Forbidden, WorkbenchError

BRIDGE = Path(__file__).with_name("bridge_worker.py")
SENSITIVE_PREFIXES = (
    "ANTHROPIC_", "CLAUDE_", "OPENAI_", "DEEPSEEK_", "AWS_", "AZURE_",
    "FALLBACK_", "TEST_PRIMARY_", "TEST_FALLBACK_", "GEMINI_", "GOOGLE_",
    "KUAILE_",
)
BATCH_DATE_RE = re.compile(r"^(\d{8})")

MANUAL_ACTIONS = {"prepare", "apply", "refresh"}

# WBS 3.9：允许复用常驻只读桥接进程的 op；写/模型类、doctor 以及写前门禁检查
# （lease / validate_refresh，WBS R-05）始终走一次性干净子进程，避免任何模块缓存残留。
PERSISTENT_BRIDGE_OPS = frozenset({
    "assemble", "text", "glossary", "approval_status",
    "locate_issues", "books",
})
MAX_PERSISTENT_WORKERS = 4
WORKER_IDLE_TTL = 600.0
# books() 的兜底 TTL；配置变化由本地指纹立即失效，不靠等待这个时长。
BOOKS_CACHE_TTL = 300.0
# POSIX 最低保证的 PIPE_BUF（macOS/BSD 为 512 字节）：select 报可写后单次写不超过此上限才不会阻塞。
_PIPE_WRITE_CHUNK = 512

# M4：发布门禁与交付用到的流水线脚本（只允许这些，参数走 --flag=value 形式）。
TOOL_SCRIPTS: dict[str, str] = {
    "release_gate": "release_gate.py",
    "delivery_format_check": "delivery_format_check.py",
    "md_structure_check": "md_structure_check.py",
    "md2docx": "md2docx.py",
    "ledger_cli": "ledger_cli.py",
    "run": "run.py",
}
# release_gate approve 必需的两个自由文本参数：只随 approve 子命令放行，且只接受
# --flag=value 形式，批准人姓名与依据不可能被 argparse 当成别的选项。
APPROVE_ONLY_FLAGS = {"--approver", "--basis"}
TOOL_FLAGS: dict[str, set[str]] = {
    "release_gate": {"--book", "--volume", "--unit", "--strict"},
    "delivery_format_check": {"--root", "--volume", "--chapter", "--source-md", "--datestr",
                              "--max-column", "--book", "--expected-scope"},
    "md_structure_check": {"--root"},
    "md2docx": set(),
    "ledger_cli": {"--book", "--purpose", "--out", "--batch", "--volume", "--chapter", "--ids",
                   "--dir", "--product", "--filled", "--manifest", "--by"},
    # run.py 只开放单块重跑所需的最小集合；--test 由调用方强制带上。
    "run": {"--book", "--select", "--test", "--output-root", "--candidates", "--chapter",
            "--skip-ping", "--no-fallback", "--system-proxy", "--only-review", "--resume"},
}
TOOL_POSITIONALS: dict[str, set[str]] = {
    "release_gate": {"check", "approve"},
    "delivery_format_check": set(),
    "md_structure_check": set(),
    "md2docx": set(),   # 输入与输出路径：位置参数，由调用方给绝对路径
    "ledger_cli": {"artifacts", "batch", "review", "readback", "accept", "commit"},
    "run": set(),       # 位置参数是卷名（如 卷一 / 序），按字面校验
}
_VOLUME_RE = re.compile(r"^[\u4e00-\u9fffA-Za-z0-9]{1,12}$")


@dataclass
class EngineStatus:
    available: bool = False
    version: str = ""
    expected: str = ""
    readonly: bool = True
    reason: str = ""
    python: str = ""
    modules: dict[str, str] = field(default_factory=dict)
    checked_at: float = 0.0

    @property
    def ok(self) -> bool:
        return self.available and not self.readonly and self.version == self.expected

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "version": self.version,
            "expected": self.expected,
            "readonly": self.readonly,
            "reason": self.reason,
            "python": self.python,
            "modules": self.modules,
            "checked_at": self.checked_at,
        }


@dataclass
class CommandResult:
    ok: bool
    returncode: int
    argv: list[str]
    stdout: str = ""
    stderr: str = ""
    duration_ms: float = 0.0

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "returncode": self.returncode,
            "argv": self.argv,
            "stdout_tail": self.stdout[-4000:],
            "stderr_tail": self.stderr[-4000:],
            "duration_ms": round(self.duration_ms, 1),
        }


def sanitize_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """剥离密钥与全部 TRANSLATION_*；由调用方显式注入白名单变量。"""
    base = dict(os.environ if base is None else base)
    clean: dict[str, str] = {}
    for key, value in base.items():
        upper = key.upper()
        if upper.startswith(SENSITIVE_PREFIXES):
            continue
        if upper == "PYTHONPATH" or upper.endswith(("_API_KEY", "_TOKEN", "_SECRET", "_SECRET_KEY")):
            continue
        if upper.startswith("TRANSLATION_") or upper.startswith("WORKBENCH_"):
            continue
        clean[key] = value
    return clean


def _file_signature(path: Path) -> tuple:
    try:
        stat = path.stat()
    except OSError:
        return (str(path), "missing")
    return (str(path), stat.st_mtime_ns, stat.st_size)


def books_config_signature(pipeline_root: str | Path | None) -> tuple:
    """书目配置的轻量指纹（只 stat，不发桥接调用）。

    books() 的 300 秒缓存如果只按时间失效，运行期改书目 TOML（启用台账、
    切换活动结构、调整书名/源段解析）后，UI 书目列表最久会滞后 5 分钟。
    这里每类调用都先做一次本地指纹比对，配置一变立即重新取。
    """
    if not pipeline_root:
        return ()
    books_dir = Path(str(pipeline_root)) / "3-基础设施" / "books"
    try:
        tomls = sorted(books_dir.glob("*.toml"))
    except OSError:
        return ()
    signature: list[tuple] = []
    for path in tomls:
        signature.append(_file_signature(path))
        extra_dir = books_dir / path.stem
        if extra_dir.is_dir():
            signature.extend(_file_signature(p) for p in sorted(extra_dir.glob("*.toml")))
    return tuple(signature)


class _WorkerBroken(RuntimeError):
    """常驻只读桥接进程异常（崩溃/管道断开/超时），调用方应销毁并降级为单次子进程。"""


class _WorkerBusy(RuntimeError):
    """排队等待同一常驻进程超出本次预算：进程本身没坏，不能回收（会打断在途调用）。"""


class _PersistentBridgeWorker:
    """单上下文（一书一输出根一模式）常驻只读桥接子进程（stdio JSON 行协议）。"""

    def __init__(self, key: tuple[str, ...], argv: list[str], cwd: str, env: dict[str, str]):
        self.key = key
        self._lock = threading.Lock()
        self._busy = False
        # 已借出但尚未进入 call() 的次数（网关在池锁内维护）：借出与淘汰必须原子的
        # 判据，只认 _busy 会让「刚拿到进程、还没开始装配」的调用被淘汰线程杀掉。
        self._borrowed = 0
        self.last_used = time.monotonic()
        self._buf = bytearray()
        self.proc = subprocess.Popen(
            argv, cwd=cwd, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            bufsize=0,
        )

    def alive(self) -> bool:
        return self.proc.poll() is None

    def is_busy(self) -> bool:
        """是否有调用正在执行；空闲回收与按上限淘汰都必须跳过忙碌进程。"""
        return self._busy

    def is_evictable(self) -> bool:
        """既没在执行、也没被借出（含排队）才可回收/淘汰。"""
        return not self._busy and self._borrowed == 0

    def _write_all(self, data: bytes, *, deadline: float | None = None) -> None:
        """把整行写完：管道写入可能部分成功，必须循环到写完才发应答等待。

        有 deadline 时，写管道也计入同一个超时预算（子进程不读时管道会写满，
        阻塞写会让调用等过自己的预算）；每段不超过 PIPE_BUF，select 报可写后
        一次小写不会阻塞。无 fileno 的测试替身走原 write() 循环。
        """
        stdin = self.proc.stdin
        if stdin is None:
            raise _WorkerBroken("常驻桥接进程输入通道不可用")
        try:
            fd = stdin.fileno()
        except (AttributeError, OSError, ValueError):
            fd = None
        view = memoryview(data)
        if fd is None:
            while view:
                written = stdin.write(view)
                if written is None:
                    raise BrokenPipeError("常驻桥接写入未推进")
                if written <= 0:
                    raise BrokenPipeError("常驻桥接写入停滞")
                view = view[written:]
            stdin.flush()
            return
        while view:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise _WorkerBroken("常驻桥接写入超时")
                _, writable, _ = select.select([], [fd], [], remaining)
                if not writable:
                    raise _WorkerBroken("常驻桥接写入超时")
            written = os.write(fd, view[:_PIPE_WRITE_CHUNK])
            if written <= 0:
                raise BrokenPipeError("常驻桥接写入停滞")
            view = view[written:]

    def _read_line(self, deadline: float) -> str:
        assert self.proc.stdout is not None
        fd = self.proc.stdout.fileno()
        while True:
            nl = self._buf.find(b"\n")
            if nl >= 0:
                line = bytes(self._buf[:nl])
                del self._buf[:nl + 1]
                return line.decode("utf-8", errors="replace").strip()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise _WorkerBroken("常驻桥接响应超时")
            ready, _, _ = select.select([fd], [], [], remaining)
            if not ready:
                raise _WorkerBroken("常驻桥接响应超时")
            chunk = os.read(fd, 65536)
            if not chunk:
                raise _WorkerBroken("常驻桥接进程已退出")
            self._buf.extend(chunk)

    def call(self, request: dict, *, timeout: float) -> dict:
        # 排队、写入、读取共用一个截止时间：后来的短请求不能等过自己的预算，
        # 更不能在超时后才返回成功。
        deadline = time.monotonic() + timeout
        if not self._lock.acquire(timeout=max(0.0, timeout)):
            raise _WorkerBusy(f"常驻桥接排队超时（{timeout:g}s）")
        # 刚好在预算耗尽瞬间拿到锁时，尚未写入任何字节：按排队超时返回，不得误杀健康进程。
        if time.monotonic() >= deadline:
            self._lock.release()
            raise _WorkerBusy(f"常驻桥接排队超时（{timeout:g}s）")
        self._busy = True
        try:
            return self._call_locked(request, deadline=deadline)
        finally:
            self._busy = False
            self.last_used = time.monotonic()
            self._lock.release()

    def _call_locked(self, request: dict, *, deadline: float) -> dict:
        if not self.alive() or self.proc.stdin is None or self.proc.stdout is None:
            raise _WorkerBroken("常驻桥接进程不可用")
        line = (json.dumps(request, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self._write_all(line, deadline=deadline)
            raw = self._read_line(deadline)
        except (OSError, ValueError, _WorkerBroken) as exc:
            # ValueError：另一线程（显式回收/写盘后清理）已关闭管道。
            self.close()
            raise _WorkerBroken(str(exc)) from exc
        try:
            return json.loads(raw)
        except ValueError as exc:
            self.close()
            raise _WorkerBroken(f"常驻桥接返回非 JSON：{raw[:200]}") from exc

    def close(self) -> None:
        proc = self.proc
        try:
            if proc.stdin:
                proc.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            if proc.stdout:
                proc.stdout.close()
        except (OSError, ValueError):
            pass
        if proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    pass


class EngineGateway:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._status: EngineStatus | None = None
        self._books: list[dict] = []
        self._books_at = 0.0
        self._books_signature: tuple | None = None
        self._locks: dict[tuple[str, str, str], threading.Lock] = {}
        self._locks_guard = threading.Lock()
        self._workers: dict[tuple[str, ...], _PersistentBridgeWorker] = {}
        self._workers_guard = threading.Lock()
        self.persistent_bridge = True
        atexit.register(self.close_workers)

    # ---------------- 状态 ----------------
    @property
    def python(self) -> str:
        return str(self.settings.pipeline_python or "")

    def doctor(self, *, force: bool = False, ttl: float = 60.0) -> EngineStatus:
        if self._status and not force and (time.time() - self._status.checked_at) < ttl:
            return self._status
        status = EngineStatus(expected=self.settings.pipeline_version, checked_at=time.time())
        if not self.settings.pipeline_available:
            status.reason = "流水线仓库不可用：请配置 pipeline_root 或检查 3-基础设施/src"
            self._status = status
            return status
        status.python = self.python
        try:
            result = self.bridge("doctor", {}, timeout=60)
            data = result or {}
            status.available = True
            status.version = str(data.get("version") or "")
            status.modules = dict(data.get("modules") or {})
            errors = list(data.get("errors") or [])
            if errors:
                status.reason = "; ".join(str(e) for e in errors[:3])
            required = {"book_config", "review_pipeline", "paragraph_alignment",
                        "sentence_alignment", "translate_pipeline", "manual_revision"}
            broken = [name for name in sorted(required)
                      if not str(status.modules.get(name) or "").startswith("ok")]
            if status.version != status.expected:
                status.readonly = True
                status.reason = (
                    f"流水线版本 {status.version or '未知'} 与绑定版本 {status.expected} 不一致，已降级只读"
                )
            elif errors:
                status.readonly = True
            elif broken:
                status.readonly = True
                status.reason = "关键流水线模块导入失败：" + "、".join(broken)
            elif self.settings.pipeline_python_is_fallback:
                status.readonly = True
                status.reason = "未找到受管流水线虚拟环境，当前宿主 Python 仅允许只读"
            elif not self.settings.allow_write:
                status.readonly = True
                status.reason = "配置 allow_write=false，全局只读"
            else:
                status.readonly = False
        except (OSError, subprocess.TimeoutExpired, WorkbenchError, ValueError) as exc:
            status.available = False
            status.reason = f"doctor 失败：{exc}"
        self._status = status
        return status

    def ensure_write(self) -> EngineStatus:
        status = self.doctor()
        if not status.available:
            raise EngineReadOnly(status.reason or "引擎不可用")
        if status.readonly:
            raise EngineReadOnly(status.reason or "引擎处于只读状态")
        return status

    # ---------------- 子进程 ----------------
    def _temp_request(self, payload: dict) -> Path:
        tmp_dir = self.settings.runtime_dir / "tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix="bridge-", suffix=".json", dir=str(tmp_dir))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False)
        return Path(name)

    def _bridge_env(self, payload: dict) -> dict[str, str]:
        env = sanitize_env()
        env["PYTHONIOENCODING"] = "utf-8"
        if payload.get("mode") == "test" and payload.get("output_root"):
            env["TRANSLATION_LEDGER_DIR"] = str(Path(payload["output_root"]) / ".ledger")
        return env

    def _worker_key(self, payload: dict) -> tuple[str, ...]:
        """R-01 隔离键：按 (python, 流水线根, 书目, 输出根, 模式, 批次日期) 分进程，零串书。"""
        return (
            self.python,
            str(self.settings.pipeline_root or ""),
            str(payload.get("book") or ""),
            str(payload.get("output_root") or ""),
            str(payload.get("mode") or ""),
            str(payload.get("batch_date") or ""),
        )

    def _get_worker(self, payload: dict) -> _PersistentBridgeWorker | None:
        """取（必要时创建）对应上下文的常驻进程，并在同一把池锁内登记借用。

        借用计数覆盖「已返回给调用方、尚未进入 call()」的窗口：淘汰与空闲回收
        都只挑 ``is_evictable()`` 的进程，不会杀掉刚被借出、正要装配的调用。
        调用方必须在用完后调用 ``_release_worker``。
        """
        key = self._worker_key(payload)
        now_m = time.monotonic()
        stale: list[_PersistentBridgeWorker] = []
        try:
            with self._workers_guard:
                for k in list(self._workers):
                    w = self._workers[k]
                    # 正在执行或已被借出的进程不参与空闲回收：长装配/长审核期间被别的
                    # 请求回收会让这次调用白跑一遍。
                    if not w.is_evictable():
                        continue
                    if not w.alive() or (now_m - w.last_used) > WORKER_IDLE_TTL:
                        stale.append(self._workers.pop(k))
                worker = self._workers.get(key)
                if worker is None:
                    if len(self._workers) >= MAX_PERSISTENT_WORKERS:
                        idle = [k for k in self._workers if self._workers[k].is_evictable()]
                        if idle:
                            oldest_key = min(idle, key=lambda k: self._workers[k].last_used)
                            stale.append(self._workers.pop(oldest_key))
                    if len(self._workers) < MAX_PERSISTENT_WORKERS:
                        argv = [self.python, str(BRIDGE), "--serve"]
                        worker = _PersistentBridgeWorker(
                            key, argv, cwd=str(self.settings.infra_dir), env=self._bridge_env(payload),
                        )
                        self._workers[key] = worker
                    # 达到上限且全部在忙：worker 为 None，调用方降级为一次性子进程。
                if worker is not None:
                    worker._borrowed += 1
        finally:
            for item in stale:
                item.close()
        return worker

    def _release_worker(self, worker: _PersistentBridgeWorker) -> None:
        with self._workers_guard:
            if worker._borrowed > 0:
                worker._borrowed -= 1

    def _drop_worker(self, key: tuple[str, ...], worker: _PersistentBridgeWorker) -> None:
        with self._workers_guard:
            if self._workers.get(key) is worker:
                self._workers.pop(key, None)
        worker.close()

    def close_workers(self, output_root: str | Path | None = None) -> int:
        """回收常驻只读桥接进程；传入 output_root 时仅清理命中该批次根的进程。"""
        target = str(Path(output_root).resolve()) if output_root else ""
        victims: list[_PersistentBridgeWorker] = []
        with self._workers_guard:
            for key in list(self._workers):
                worker_root = key[3]
                if not target or not worker_root:
                    victims.append(self._workers.pop(key))
                    continue
                try:
                    if Path(worker_root).resolve() == Path(target):
                        victims.append(self._workers.pop(key))
                except OSError:
                    victims.append(self._workers.pop(key))
        for worker in victims:
            worker.close()
        return len(victims)

    @staticmethod
    def _unwrap_bridge(parsed: dict, elapsed: float) -> dict:
        if not parsed.get("ok"):
            # 桥接可以带业务码（如 OLD_NOT_UNIQUE）与少量附加上下文，服务层据此分流处理。
            details: dict[str, Any] = {"trace": parsed.get("trace", "")[-1000:]}
            for key in ("code", "old", "raw"):
                if key in parsed and parsed.get(key) is not None:
                    details[key] = parsed[key]
            raise WorkbenchError(
                str(parsed.get("error") or "桥接失败"),
                code=str(parsed.get("code") or "ENGINE_BRIDGE_FAILED"), status_code=502,
                details=details,
            )
        data = parsed.get("data") or {}
        if isinstance(data, dict):
            data.setdefault("_elapsed_ms", round(elapsed, 1))
        return data

    def _bridge_oneshot(self, op: str, request: dict, payload: dict, *, timeout: float) -> dict:
        path = self._temp_request(request)
        env = self._bridge_env(payload)
        argv = [self.python, str(BRIDGE), "--request", str(path)]
        started = time.time()
        try:
            proc = subprocess.run(
                argv, cwd=str(self.settings.infra_dir), env=env,
                capture_output=True, text=True, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise WorkbenchError(
                f"桥接超时（{op}，{timeout:g}s）", code="ENGINE_TIMEOUT", status_code=504
            ) from exc
        except OSError as exc:
            raise WorkbenchError(
                f"无法启动桥接进程：{exc}", code="ENGINE_UNAVAILABLE", status_code=503
            ) from exc
        finally:
            path.unlink(missing_ok=True)
        elapsed = (time.time() - started) * 1000
        if proc.returncode != 0:
            detail = (proc.stdout or "")[-1500:] + (proc.stderr or "")[-1500:]
            raise WorkbenchError(
                f"桥接失败（{op}, exit={proc.returncode}）：{detail.strip()[:800]}",
                code="ENGINE_BRIDGE_FAILED", status_code=502,
            )
        line = ""
        for raw in reversed((proc.stdout or "").splitlines()):
            if raw.strip():
                line = raw.strip()
                break
        try:
            parsed = json.loads(line)
        except ValueError as exc:
            raise WorkbenchError(
                f"桥接返回非 JSON：{line[:200]}", code="ENGINE_BAD_OUTPUT", status_code=502
            ) from exc
        return self._unwrap_bridge(parsed, elapsed)

    def bridge(self, op: str, payload: dict, *, timeout: float = 120) -> dict:
        """调用 bridge_worker；只读高频 op 优先复用按上下文隔离的常驻进程，异常自动降级单次子进程。

        常驻调用失败后的降级与首次尝试共享同一个超时预算：不能用完整超时再来一遍，
        否则一次 assemble 超时最坏要等两倍时长才报 504。
        """
        if not self.settings.pipeline_available:
            raise WorkbenchError("流水线不可用", code="ENGINE_UNAVAILABLE", status_code=503)
        request = {"op": op, **payload, "pipeline_root": str(self.settings.pipeline_root)}
        started = time.monotonic()
        if self.persistent_bridge and op in PERSISTENT_BRIDGE_OPS:
            worker: _PersistentBridgeWorker | None = None
            queued_out = False
            try:
                worker = self._get_worker(payload)
                if worker is not None:
                    try:
                        # 获取/淘汰常驻进程消耗的时间也计入同一个超时预算。
                        call_remaining = timeout - (time.monotonic() - started)
                        if call_remaining <= 0:
                            queued_out = True
                        else:
                            parsed = worker.call(request, timeout=call_remaining)
                            return self._unwrap_bridge(parsed, (time.monotonic() - started) * 1000)
                    finally:
                        self._release_worker(worker)
            except _WorkerBusy:
                # 排队已耗尽预算：进程本身健康、可能正为别的调用服务，不得回收。
                queued_out = True
            except (_WorkerBroken, OSError, ValueError):
                if worker is not None:
                    self._drop_worker(worker.key, worker)
            if queued_out:
                raise WorkbenchError(
                    f"桥接超时（{op}，{timeout:g}s）", code="ENGINE_TIMEOUT", status_code=504
                )
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            raise WorkbenchError(
                f"桥接超时（{op}，{timeout:g}s）", code="ENGINE_TIMEOUT", status_code=504
            )
        return self._bridge_oneshot(op, request, payload, timeout=remaining)

    def books(self, *, refresh: bool = False) -> list[dict]:
        signature = books_config_signature(self.settings.pipeline_root)
        if (self._books and not refresh
                and signature == self._books_signature
                and (time.time() - self._books_at) < BOOKS_CACHE_TTL):
            return self._books
        if not self.settings.pipeline_available:
            return []
        data = self.bridge("books", {}, timeout=120)
        self._books = list(data.get("books") or [])
        self._books_at = time.time()
        # 记录发起请求时的指纹：若配置在请求期间又变，下次调用会继续刷新。
        self._books_signature = signature
        return self._books

    def book(self, slug: str) -> dict | None:
        return next((b for b in self.books() if b.get("slug") == slug), None)

    # ---------------- 路径守卫 ----------------
    @staticmethod
    def _reject_dots(path: Path) -> None:
        if ".." in path.parts:
            raise Forbidden("路径包含 .. 穿透", details={"path": str(path)})

    def validate_output_root(self, path: str | Path, *, mode: str | None = None,
                             allow_archive: bool = False) -> tuple[Path, str]:
        """返回 (解析后的批次根, test|production)。越界/容器错配/归档只读直接拒绝。"""
        root = Path(path)
        self._reject_dots(root)
        root = root.resolve()
        if not root.exists() or not root.is_dir():
            raise WorkbenchError(f"批次目录不存在：{root}", code="BATCH_NOT_FOUND", status_code=404)
        if not self.settings.is_within_output_roots(root):
            raise Forbidden("批次目录不在已配置的输出容器内", details={"path": str(root)})
        if any(root == configured.resolve() for configured in self.settings.output_roots):
            raise Forbidden("必须选择输出容器内的具体批次目录，不能使用容器根目录",
                            code="BATCH_ROOT_REQUIRED")
        container = self.settings.container_for(root)
        actual_mode = "test" if container == TEST_CONTAINER else "production"
        if container not in (TEST_CONTAINER, PRODUCTION_CONTAINER):
            raise Forbidden(f"非法输出容器：{container}")
        if mode and mode != actual_mode:
            raise Forbidden(
                f"端点容器错配：{mode} 任务不得写入 {container}",
                code="OUTPUT_MODE_MISMATCH",
            )
        archive = "_archive" in root.parts or (root / "SHA256SUMS.txt").exists()
        if archive and not allow_archive:
            raise Forbidden("归档批次（_archive / SHA256SUMS.txt）默认只读", code="ARCHIVE_READONLY")
        return root, actual_mode

    def is_archive(self, root: Path) -> bool:
        return "_archive" in root.parts or (root / "SHA256SUMS.txt").exists()

    @staticmethod
    def batch_date(root: Path) -> str:
        match = BATCH_DATE_RE.match(root.name)
        return match.group(1) if match else ""

    def build_env(self, *, book_slug: str, output_root: Path, mode: str,
                  batch_date: str = "") -> dict[str, str]:
        env = sanitize_env()
        batch_date = batch_date or self.batch_date(Path(output_root))
        env["TRANSLATION_BOOK"] = book_slug
        env["TRANSLATION_OUTPUT_ROOT_CLI"] = str(output_root)
        env["PYTHONIOENCODING"] = "utf-8"
        if mode == "test":
            env["TRANSLATION_LEDGER_DIR"] = str(output_root / ".ledger")
        if batch_date:
            env["KUAILE_BATCH_DATE"] = batch_date
        return env

    # ---------------- 落稿命令 ----------------
    def manual_argv(self, action: str, *, volume: str, unit: str, candidate: str,
                    output_root: Path, manifest: Path | None = None,
                    volume_mode: bool = True) -> list[str]:
        if action not in MANUAL_ACTIONS:
            raise ValueError(f"白名单外动作：{action}")
        for value, label in ((volume, "volume"), (unit, "unit"), (candidate, "candidate")):
            if value.startswith("-"):
                raise Forbidden(f"{label} 不得以 - 开头", details={"value": value})
        argv = [self.python, "src/manual_revision.py", action]
        if action == "refresh":
            # refresh 处理整卷或独立单元，不接受 --chapter
            argv += ["--volume", volume] if (volume_mode and volume) else ["--unit", unit]
        elif volume_mode and volume:
            argv += ["--volume", volume, "--chapter", unit]
        else:
            argv += ["--unit", unit]
        argv += ["--output-root", str(output_root)]
        if candidate:
            argv += ["--candidate", candidate]
        if action in {"prepare", "apply"} and manifest is not None:
            argv += ["--manifest", str(manifest)]
        return argv

    def run_manual(self, action: str, *, book_slug: str, volume: str, unit: str,
                   candidate: str, output_root: Path, mode: str,
                   manifest: Path | None = None, volume_mode: bool = True,
                   timeout: float = 900) -> CommandResult:
        output_root, mode = self.validate_output_root(output_root, mode=mode)
        if self.is_archive(output_root):
            raise Forbidden("归档批次只读", code="ARCHIVE_READONLY")
        argv = self.manual_argv(
            action, volume=volume, unit=unit, candidate=candidate,
            output_root=output_root, manifest=manifest, volume_mode=volume_mode,
        )
        env = self.build_env(book_slug=book_slug, output_root=output_root, mode=mode,
                             batch_date=self.batch_date(output_root))
        started = time.time()
        try:
            proc = subprocess.run(
                argv, cwd=str(self.settings.infra_dir), env=env,
                capture_output=True, text=True, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise WorkbenchError(
                f"流水线命令超时（{action}，{timeout:g}s）",
                code="ENGINE_TIMEOUT", status_code=504,
            ) from exc
        except OSError as exc:
            raise WorkbenchError(
                f"无法启动流水线命令：{exc}", code="ENGINE_UNAVAILABLE", status_code=503
            ) from exc
        self.close_workers(output_root)
        return CommandResult(
            ok=proc.returncode == 0, returncode=proc.returncode, argv=argv,
            stdout=proc.stdout or "", stderr=proc.stderr or "",
            duration_ms=(time.time() - started) * 1000,
        )

    # ---------------- 白名单工具（M4 发布门禁与交付） ----------------
    @staticmethod
    def tool_argv(tool: str, args: list[str]) -> list[str]:
        """固定脚本 + 调用方拼好的参数。

        值一律用 --flag=value 形式；不在白名单里的旗标、子命令或空参数直接拒绝，
        这样批准人姓名、依据等自由文本不可能被 argparse 当成别的选项。
        """
        script = TOOL_SCRIPTS.get(tool)
        if not script:
            raise ValueError(f"白名单外工具：{tool}")
        for value in args:
            if not value or "\x00" in value:
                raise Forbidden(f"工具 {tool} 收到空参数或非法字符")
            if value.startswith("-"):
                flag = value.split("=", 1)[0]
                allowed = TOOL_FLAGS.get(tool, set())
                if tool == "release_gate" and "approve" in args:
                    allowed = allowed | APPROVE_ONLY_FLAGS
                if flag not in allowed or tool == "md2docx":
                    raise Forbidden(f"工具 {tool} 不接受参数：{value[:40]}",
                                    details={"tool": tool})
            elif tool == "run":
                if not _VOLUME_RE.match(value):
                    raise Forbidden(f"run.py 位置参数只接受卷名：{value[:40]}")
                if "--test" not in args:
                    raise Forbidden("工作台只允许以 --test 触发 run.py（测试端点 + 隔离台账）")
            elif tool != "md2docx" and value not in TOOL_POSITIONALS.get(tool, set()):
                raise Forbidden(f"工具 {tool} 不接受位置参数：{value[:40]}",
                                details={"tool": tool})
        return ["src/" + script, *args]

    def run_tool(self, tool: str, args: list[str], *, book_slug: str, output_root: Path,
                 mode: str, timeout: float = 600, writable: bool = False) -> CommandResult:
        """在流水线解释器里运行白名单脚本。

        只读检查允许指向归档批次；会写盘的工具（approve、md2docx、台账交付批次）必须
        显式 writable=True，此时沿用归档保护。
        """
        output_root, mode = self.validate_output_root(output_root, mode=mode,
                                                      allow_archive=not writable)
        tail = self.tool_argv(tool, args)
        if tool == "md2docx" and len(tail) != 3:
            raise Forbidden("md2docx 只接受输入与输出两个路径")
        argv = [self.python, *tail]
        env = self.build_env(book_slug=book_slug, output_root=output_root, mode=mode,
                             batch_date=self.batch_date(output_root))
        started = time.time()
        try:
            proc = subprocess.run(
                argv, cwd=str(self.settings.infra_dir), env=env,
                capture_output=True, text=True, timeout=timeout, check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise WorkbenchError(
                f"工具 {tool} 超时（{timeout:g}s）", code="ENGINE_TIMEOUT", status_code=504,
            ) from exc
        except OSError as exc:
            raise WorkbenchError(
                f"无法启动工具 {tool}：{exc}", code="ENGINE_UNAVAILABLE", status_code=503,
            ) from exc
        if writable:
            self.close_workers(output_root)
        return CommandResult(
            ok=proc.returncode == 0, returncode=proc.returncode, argv=argv,
            stdout=proc.stdout or "", stderr=proc.stderr or "",
            duration_ms=(time.time() - started) * 1000,
        )

    # ---------------- 互斥 ----------------
    def lock_for(self, book_slug: str, output_root: str | Path, unit: str) -> threading.Lock:
        key = (book_slug, str(Path(output_root).resolve()), unit)
        with self._locks_guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock


_gateway: EngineGateway | None = None


def get_gateway() -> EngineGateway:
    global _gateway
    if _gateway is None:
        _gateway = EngineGateway()
    return _gateway


def reset_gateway() -> None:
    global _gateway
    if _gateway is not None:
        _gateway.close_workers()
    _gateway = None
