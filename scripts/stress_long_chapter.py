#!/usr/bin/env python3
"""1,000 块长章压测（WBS 5.4）：合成一章 N 段 → 一次性实例 → 无头浏览器量首屏、切段、滚动帧率与内存曲线。

合成章用与契约测试同形的脱敏夹具（tests/fixtures/scenario.py，body_count=N），装配走假引擎——
装配结果的形状与真实桥接一致，压的是工作台自身：接口体积、首屏、虚拟滚动、切段与内存。
全部落在临时目录，结束即清理；不触碰任何真实批次。

用法：python3 scripts/stress_long_chapter.py [--blocks 1000] [--keep] [--headed]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

APP_MODULE = '''"""压测专用入口：装上假引擎后导出正式 app（只在临时实例进程内生效）。"""
import os
import sys
from pathlib import Path

ROOT = Path(os.environ["WB_REPO_ROOT"])
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from _pytest.monkeypatch import MonkeyPatch  # noqa: E402

from tests.conftest import _reset_singletons, install_fake_engine, make_settings  # noqa: E402
from tests.fixtures import build_scenario  # noqa: E402

scenario = build_scenario(Path(os.environ["WB_STRESS_ROOT"]), body_count=int(os.environ["WB_STRESS_BLOCKS"]))
settings = make_settings(Path(os.environ["WB_STRESS_ROOT"]), scenario)
settings.runtime_dir = Path(os.environ["WB_STRESS_ROOT"]) / "runtime"
_reset_singletons(settings)
install_fake_engine(MonkeyPatch(), scenario, settings)

from server.app import app  # noqa: E402,F401
'''


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_health(base: str, proc: subprocess.Popen, timeout: float = 60.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise AssertionError("压测实例提前退出")
        try:
            with urllib.request.urlopen(base + "/api/v1/health", timeout=1) as resp:
                if resp.status == 200:
                    return
        except Exception:  # noqa: BLE001
            time.sleep(0.2)
    raise AssertionError("健康检查超时")


def run(args: argparse.Namespace) -> int:
    dist = ROOT / "src" / "web" / "dist"
    if not dist.exists():
        print("缺少前端构建：cd src/web && npm run build", file=sys.stderr)
        return 2
    tmp = Path(tempfile.mkdtemp(prefix="wb-stress-"))
    failures: list[str] = []
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src") + os.pathsep + str(ROOT),
           "PYTHONDONTWRITEBYTECODE": "1", "WB_REPO_ROOT": str(ROOT),
           "WB_STRESS_ROOT": str(tmp), "WB_STRESS_BLOCKS": str(args.blocks)}
    (tmp / "stress_app.py").write_text(APP_MODULE, encoding="utf-8")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "stress_app:app", "--host", "127.0.0.1", "--port", str(port),
         "--app-dir", str(tmp)], env=env, cwd=str(tmp),
        stdout=open(tmp / "server.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT)
    try:
        _wait_health(base, proc)
        wid = json.loads(urllib.request.urlopen(base + "/api/v1/workspaces", timeout=30).read())[0]["id"]
        unit_path = "/api/v1/workspaces/" + wid + "/units/" + "%E5%8D%B7%E4%B8%80/%E7%AB%A0%E4%B8%80"
        # 接口侧：冷装配（走假引擎）与缓存二次打开的耗时、载荷体积。
        timings = {}
        for label in ("cold", "cached"):
            started = time.perf_counter()
            with urllib.request.urlopen(base + unit_path + "/workspace", timeout=300) as resp:
                body = resp.read()
            timings[label] = {"ms": round((time.perf_counter() - started) * 1000, 1), "kb": round(len(body) / 1024, 1)}
        payload = json.loads(body)
        timings["blocks"] = len(payload["blocks"])
        print(f"[stress] 块数 {timings['blocks']}；/workspace 冷装配 {timings['cold']['ms']} ms，"
              f"缓存 {timings['cached']['ms']} ms，载荷 {timings['cached']['kb']} KB")

        result_path = tmp / "stress-result.json"
        node = subprocess.run(
            ["node", "scripts/stress.mjs"], cwd=str(ROOT / "src" / "web"), timeout=900,
            env={**os.environ, "WB_URL": base, "WB_WID": wid, "WB_UNIT": "卷一/章一",
                 "WB_BLOCKS": str(args.blocks), "WB_RESULT": str(result_path),
                 "WB_HEADED": "1" if args.headed else "0"},
            capture_output=True, text=True)
        sys.stdout.write(node.stdout)
        if node.returncode != 0:
            failures.append(f"浏览器测量失败（exit={node.returncode}）：{node.stderr[-1200:]}")
        report = {"api": timings, "browser": json.loads(result_path.read_text()) if result_path.exists() else None}
        (tmp / "stress-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        browser = report["browser"] or {}
        # 阈值（本机无头 Chrome，1440×900）：首屏 ≤ 3s（千块，无缓存）；切段 ≤ 300ms；
        # 滚动期间 >50ms 的帧 ≤ 5%；三轮滚动后 JS 堆增长 ≤ 64MB、DOM 节点不持续增长。
        checks = [
            ("首屏可编辑 ≤ 3000ms", browser.get("firstScreenMs", 10 ** 9) <= 3000, browser.get("firstScreenMs")),
            ("切段 ≤ 300ms", browser.get("switchMsP95", 10 ** 9) <= 300, browser.get("switchMsP95")),
            ("滚动掉帧（>50ms）≤ 5%", browser.get("slowFrameRatio", 1) <= 0.05, browser.get("slowFrameRatio")),
            ("三轮滚动后堆增长 ≤ 64MB", browser.get("heapGrowthMb", 10 ** 9) <= 64, browser.get("heapGrowthMb")),
            ("DOM 节点不持续增长", browser.get("nodeGrowth", 10 ** 9) <= 2000, browser.get("nodeGrowth")),
            ("虚拟列表生效（DOM 行数 ≪ 块数）", browser.get("domRows", 10 ** 9) <= max(60, args.blocks // 10),
             browser.get("domRows")),
        ]
        for name, ok, value in checks:
            print(f"  {'✓' if ok else '✗'} {name}：{value}")
            if not ok:
                failures.append(name)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    if failures:
        print(f"[stress] 未达标：{failures}；现场保留在 {tmp}")
        return 1
    if args.keep:
        print(f"[stress] 通过；现场保留在 {tmp}")
    else:
        shutil.rmtree(tmp, ignore_errors=True)
        print("[stress] 通过，临时目录已清理")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--blocks", type=int, default=1000)
    parser.add_argument("--keep", action="store_true")
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
