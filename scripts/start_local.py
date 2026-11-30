#!/usr/bin/env python3
"""本机生产式启动：自检引擎 → 启动 FastAPI → 打开浏览器。"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from server.config import get_settings  # noqa: E402
from server.gateway.runner import get_gateway  # noqa: E402
from server.db import get_database  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    settings.ensure_runtime_dirs()
    get_database().initialize()
    status = get_gateway().doctor(force=True)
    print(f"引擎：available={status.available} version={status.version} readonly={status.readonly}")
    if status.reason:
        print(f"说明：{status.reason}")
    dist = ROOT / "src" / "web" / "dist"
    if not dist.exists():
        print("前端尚未构建：cd src/web && npm install && npm run build", file=sys.stderr)
        return 2
    cmd = [sys.executable, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1",
           "--port", str(args.port), "--app-dir", str(ROOT / "src")]
    proc = subprocess.Popen(cmd)
    url = f"http://127.0.0.1:{args.port}/"
    healthy = False
    try:
        for _ in range(100):
            if proc.poll() is not None:
                break
            try:
                with urllib.request.urlopen(url + "api/v1/health", timeout=1) as resp:
                    if resp.status == 200:
                        healthy = True
                        break
            except Exception:  # noqa: BLE001
                time.sleep(0.1)
        if not healthy:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            print("工作台启动失败：健康检查未通过，请查看日志", file=sys.stderr)
            return 1
        print(f"工作台已启动：{url}")
        if not args.no_browser:
            threading.Timer(0.3, lambda: webbrowser.open(url)).start()
        proc.wait()
    except KeyboardInterrupt:
        proc.terminate()
    finally:
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
