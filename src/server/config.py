"""运行配置：流水线根、输出根、数据库与写开关。

配置顺序（后者覆盖前者）：
  1. 默认值
  2. runtime/workbench.toml（或 WORKBENCH_CONFIG 指定的 TOML）
  3. 环境变量 WORKBENCH_*

流水线根不存在或版本不符时，服务仍可启动，但引擎进入只读降级状态。
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = REPO_ROOT / "runtime" / "workbench.toml"
EXAMPLE_CONFIG = REPO_ROOT / "config" / "workbench.example.toml"
DEFAULT_PIPELINE_VERSION = "V0.3.2"
TEST_CONTAINER = "6-测试和对比"
PRODUCTION_CONTAINER = "7-成果输出"


class ConfigError(ValueError):
    """配置不可用（路径缺失、越界或类型错误）。"""


def _as_bool(value: str | bool | None, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _expand(value: str) -> Path:
    return Path(os.path.expandvars(os.path.expanduser(str(value)))).resolve()


@dataclass(slots=True)
class Settings:
    repo_root: Path = REPO_ROOT
    config_path: Path | None = None
    pipeline_root: Path | None = None
    output_roots: list[Path] = field(default_factory=list)
    pipeline_version: str = DEFAULT_PIPELINE_VERSION
    pipeline_python_override: Path | None = None
    allow_write: bool = True
    # WBS 3.8：生产写入闸门。默认关闭；即便管理员打开，仍须在界面手输确认短语、
    # 填写理由并领取有时限的解锁，才允许改动 7-成果输出/ 下的批次。
    allow_production_write: bool = False
    db_path: Path = REPO_ROOT / "runtime" / "workbench.db"
    exports_dir: Path = REPO_ROOT / "runtime" / "exports"
    backup_dir: Path = REPO_ROOT / "runtime" / "backups"
    logs_dir: Path = REPO_ROOT / "runtime" / "logs"
    # WBS 3.13：审计 JSONL 镜像目录；与 SQLite 哈希链互为独立副本。
    audit_dir: Path = REPO_ROOT / "runtime" / "audit"
    backup_keep: int = 30
    max_upload_mb: int = 20
    # M4 管理员开关：即便打开，切到正式端点仍需手输确认短语并填写理由（WBS 4.2）。
    ai_production_endpoint: bool = False
    # M5 注意力埋点（WBS 3.11 / 5.5）：默认开启，只写本机；关闭后零事件产生、零外传。
    metrics_enabled: bool = True
    # 工作台自己的运行数据根（作业快照、装配缓存、AI 缓存、上传件、临时目录）。
    # 一次性测试实例 / 别名部署可以指到别处，避免与日常实例互相污染。
    runtime_dir: Path = REPO_ROOT / "runtime"

    # ---- 派生路径 ----
    @property
    def infra_dir(self) -> Path | None:
        if not self.pipeline_root:
            return None
        return self.pipeline_root / "3-基础设施"

    @property
    def infra_src(self) -> Path | None:
        d = self.infra_dir
        return d / "src" if d else None

    @property
    def books_dir(self) -> Path | None:
        d = self.infra_dir
        return d / "books" if d else None

    @property
    def pipeline_python(self) -> Path | None:
        """流水线虚拟环境解释器；不存在时退回当前解释器（仅用于只读探测）。"""
        if self.pipeline_python_override:
            return self.pipeline_python_override
        d = self.infra_dir
        if not d:
            return None
        candidate = d / ".venv" / "bin" / "python"
        if candidate.exists():
            return candidate
        windows = d / ".venv" / "Scripts" / "python.exe"
        if windows.exists():
            return windows
        return Path(os.sys.executable)

    @property
    def pipeline_python_is_fallback(self) -> bool:
        if self.pipeline_python_override:
            return not self.pipeline_python_override.is_file()
        d = self.infra_dir
        if not d:
            return True
        return not ((d / ".venv" / "bin" / "python").exists()
                    or (d / ".venv" / "Scripts" / "python.exe").exists())

    @property
    def pipeline_available(self) -> bool:
        return bool(
            self.pipeline_root
            and self.infra_src
            and (self.infra_src / "run.py").exists()
            and (self.infra_src / "manual_revision.py").exists()
        )

    def ensure_runtime_dirs(self) -> None:
        for d in (self.db_path.parent, self.exports_dir, self.backup_dir, self.logs_dir,
                  self.audit_dir):
            d.mkdir(parents=True, exist_ok=True)

    def is_within_output_roots(self, path: Path) -> bool:
        """写入目标必须落在已配置的输出容器内（解析符号链接后比较）。"""
        try:
            target = Path(path).resolve()
        except OSError:
            return False
        for root in self.output_roots:
            try:
                target.relative_to(root.resolve())
                return True
            except ValueError:
                continue
        return False

    def container_for(self, path: Path) -> str | None:
        target = Path(path).resolve()
        for root in self.output_roots:
            if target == root.resolve() or root.resolve() in target.parents:
                return root.name
        return None

    def is_test_path(self, path: Path) -> bool:
        return self.container_for(path) == TEST_CONTAINER


def _load_toml(path: Path) -> dict:
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"无法读取配置文件 {path}: {exc}") from exc


def load_settings(config_path: str | Path | None = None) -> Settings:
    """读取配置；缺失时返回可用默认（无流水线则自然进入只读降级）。"""
    raw_path = config_path or os.environ.get("WORKBENCH_CONFIG") or DEFAULT_CONFIG
    path = Path(raw_path)
    if not path.is_absolute():
        path = (REPO_ROOT / path).resolve()
    data = _load_toml(path)
    settings = Settings(config_path=path if path.exists() else None)

    pipeline = os.environ.get("WORKBENCH_PIPELINE_ROOT") or data.get("pipeline_root")
    if pipeline:
        settings.pipeline_root = _expand(str(pipeline))

    roots = os.environ.get("WORKBENCH_OUTPUT_ROOTS")
    if roots:
        raw_roots = [p for p in roots.split(os.pathsep) if p.strip()]
    else:
        raw_roots = list(data.get("output_roots") or [PRODUCTION_CONTAINER, TEST_CONTAINER])
    resolved_roots: list[Path] = []
    for item in raw_roots:
        p = Path(os.path.expanduser(str(item)))
        if not p.is_absolute() and settings.pipeline_root:
            p = settings.pipeline_root / p
        resolved_roots.append(p.resolve())
    settings.output_roots = resolved_roots

    settings.pipeline_version = str(
        os.environ.get("WORKBENCH_PIPELINE_VERSION")
        or data.get("pipeline_version")
        or DEFAULT_PIPELINE_VERSION
    )
    python_override = (os.environ.get("WORKBENCH_PIPELINE_PYTHON")
                       or data.get("pipeline_python"))
    if python_override:
        p = Path(os.path.expanduser(os.path.expandvars(str(python_override))))
        settings.pipeline_python_override = (p if p.is_absolute()
                                             else (REPO_ROOT / p)).resolve()
    settings.allow_write = _as_bool(
        os.environ.get("WORKBENCH_ALLOW_WRITE", data.get("allow_write")), True
    )
    settings.allow_production_write = _as_bool(
        os.environ.get("WORKBENCH_ALLOW_PRODUCTION_WRITE", data.get("allow_production_write")),
        False,
    )

    runtime = os.environ.get("WORKBENCH_RUNTIME_DIR") or data.get("runtime_dir")
    if runtime:
        # 运行数据根整体外移；下面显式写出的 db/exports/backup/logs 仍然优先。
        settings.runtime_dir = _expand(str(runtime))
        settings.db_path = settings.runtime_dir / "workbench.db"
        settings.exports_dir = settings.runtime_dir / "exports"
        settings.backup_dir = settings.runtime_dir / "backups"
        settings.logs_dir = settings.runtime_dir / "logs"
        settings.audit_dir = settings.runtime_dir / "audit"

    db = os.environ.get("WORKBENCH_DB") or data.get("db_path")
    if db:
        expanded = Path(os.path.expanduser(os.path.expandvars(str(db))))
        settings.db_path = (_expand(str(expanded)) if expanded.is_absolute()
                            else (REPO_ROOT / expanded).resolve())

    exports = data.get("exports_dir")
    if exports:
        settings.exports_dir = (REPO_ROOT / str(exports)).resolve()
    backups = data.get("backup_dir")
    if backups:
        settings.backup_dir = (REPO_ROOT / str(backups)).resolve()
    logs = data.get("logs_dir")
    if logs:
        settings.logs_dir = (REPO_ROOT / str(logs)).resolve()
    audit = os.environ.get("WORKBENCH_AUDIT_DIR") or data.get("audit_dir")
    if audit:
        settings.audit_dir = (REPO_ROOT / str(audit)).resolve()
    settings.backup_keep = int(data.get("backup_keep") or settings.backup_keep)
    settings.max_upload_mb = int(data.get("max_upload_mb") or settings.max_upload_mb)
    settings.ai_production_endpoint = _as_bool(
        os.environ.get("WORKBENCH_AI_PRODUCTION_ENDPOINT", data.get("ai_production_endpoint")), False)
    settings.metrics_enabled = _as_bool(
        os.environ.get("WORKBENCH_METRICS_ENABLED", data.get("metrics_enabled")), True)
    return settings


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = load_settings()
    return _settings


def reset_settings() -> None:
    """测试用：清空配置缓存。"""
    global _settings
    _settings = None
