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

import json
import os
import re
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


class EngineGateway:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        self._status: EngineStatus | None = None
        self._books: list[dict] = []
        self._books_at = 0.0
        self._locks: dict[tuple[str, str, str], threading.Lock] = {}
        self._locks_guard = threading.Lock()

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

    def bridge(self, op: str, payload: dict, *, timeout: float = 120) -> dict:
        """调用 bridge_worker；返回 data 字段，失败抛 WorkbenchError。"""
        if not self.settings.pipeline_available:
            raise WorkbenchError("流水线不可用", code="ENGINE_UNAVAILABLE", status_code=503)
        request = {"op": op, **payload, "pipeline_root": str(self.settings.pipeline_root)}
        path = self._temp_request(request)
        env = sanitize_env()
        env["PYTHONIOENCODING"] = "utf-8"
        if payload.get("mode") == "test" and payload.get("output_root"):
            env["TRANSLATION_LEDGER_DIR"] = str(Path(payload["output_root"]) / ".ledger")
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

    def books(self, *, refresh: bool = False) -> list[dict]:
        if self._books and not refresh and (time.time() - self._books_at) < 300:
            return self._books
        if not self.settings.pipeline_available:
            return []
        data = self.bridge("books", {}, timeout=120)
        self._books = list(data.get("books") or [])
        self._books_at = time.time()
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
    _gateway = None
