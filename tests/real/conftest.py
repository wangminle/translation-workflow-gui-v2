"""真实流水线集成测试的基座：默认跳过，WORKBENCH_REAL_PIPELINE=1 才运行。

不注入假 bridge：真实测试直接使用流水线 3-基础设施/.venv 与 bridge_worker.py。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.real._support import (
    DEFAULT_PIPELINE_ROOT, PIPELINE_VERSION, REAL_ENV, TEST_CONTAINER,
)


def pytest_collection_modifyitems(config, items):
    if os.environ.get(REAL_ENV) == "1":
        return
    skip = pytest.mark.skip(
        reason=f"需要本机真实流水线仓库；设置 {REAL_ENV}=1 后运行"
    )
    for item in items:
        if "real_pipeline" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(scope="session")
def real_root() -> Path:
    if os.environ.get(REAL_ENV) != "1":
        pytest.skip(f"未设置 {REAL_ENV}=1")
    root = Path(os.environ.get("WORKBENCH_PIPELINE_ROOT") or DEFAULT_PIPELINE_ROOT)
    if not root.is_dir():
        pytest.fail(f"真实流水线仓库不存在：{root}")
    src = root / "3-基础设施" / "src"
    python = root / "3-基础设施" / ".venv" / "bin" / "python"
    for required in (src / "run.py", src / "manual_revision.py", python):
        if not required.exists():
            pytest.fail(f"真实流水线缺少必需文件：{required}")
    return root


@pytest.fixture
def real_settings(tmp_path: Path, real_root: Path):
    """临时 Settings：真实流水线根 + 仅为临时目录的输出容器（不碰生产输出）。"""
    from server.config import Settings

    container = (tmp_path / TEST_CONTAINER).resolve()
    container.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        repo_root=tmp_path,
        pipeline_root=real_root,
        output_roots=[container],
        pipeline_version=PIPELINE_VERSION,
        allow_write=True,
        db_path=tmp_path / "runtime" / "workbench.db",
        exports_dir=tmp_path / "runtime" / "exports",
        backup_dir=tmp_path / "runtime" / "backups",
        logs_dir=tmp_path / "runtime" / "logs",
        audit_dir=tmp_path / "runtime" / "audit",
        runtime_dir=tmp_path / "runtime",
    )
    settings.ensure_runtime_dirs()
    return settings


@pytest.fixture
def gateway(real_settings):
    from server.gateway.runner import EngineGateway

    return EngineGateway(real_settings)
