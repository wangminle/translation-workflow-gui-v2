"""容器/LWA 入口：``uvicorn main:app``。

把仓库的 ``src`` 加入导入路径，避免依赖宿主/编排层是否注入 PYTHONPATH。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from server.app import app  # noqa: E402

__all__ = ["app"]