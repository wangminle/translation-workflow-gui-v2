#!/usr/bin/env python3
"""一条命令把工作台同步到 LWA 实例并重启（只读演示部署）。

做的事：
  1. 暂存干净源码（scripts/stage_lwa_source.py）；
  2. 首次导入或原地更新 LWA 实例；
  3. 回填扫描器不会自动识别的 manifest 字段（SQLite data/ 挂载、资源档位、别名）；
  4. 写入 WORKBENCH_CONFIG，配置 hostBuild 与流水线只读挂载；
  5. 重启实例。

``--workspace`` 只解析一次；导入、配置、重启每条 lwa 子命令都显式带上这个工作区
（``lwa --workspace <目录> <子命令>``），与直接改写 app_dir 的目录是同一个。

用法：
  python3 scripts/deploy_lwa.py
  python3 scripts/deploy_lwa.py --pipeline /path/to/translation-workflow --no-restart
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INSTANCE_ID = "lwa-source"
ALIAS = "translation-workbench"
DISPLAY_NAME = "翻译工作台（只读演示）"
DEFAULT_PIPELINE = Path(
    "/Users/fenix-macmini/Documents/VSCode/4-Paperwork/1-批量文字编辑和翻译/"
    "20260623-英文翻译第1—4卷/translation-workflow-20260623"
)
HOST_BUILD = "cd src/web && npm ci --no-audit --no-fund && npm run build && rm -rf node_modules"
CONFIG = {
    "readonly": "/app/config/workbench.lwa.toml",
    "test-write": "/app/config/workbench.lwa.demo.toml",
}
MOUNT_MODE = {"readonly": "ro", "test-write": "rw"}
ENV_LINE = "WORKBENCH_CONFIG={config}\n"


def run(argv: list[str], *, capture: bool = False) -> subprocess.CompletedProcess:
    print("+", " ".join(argv), flush=True)
    return subprocess.run(argv, check=True, text=True,
                          capture_output=capture, cwd=str(ROOT))


def lwa_argv(workspace: Path, *args: str) -> list[str]:
    """所有 lwa 子命令都带同一个显式工作区，与直接改写 app_dir 的那个工作区同源。

    lwa 定位工作区的顺序是：显式 --workspace → 当前目录向上找 local-web.yml →
    LWA_WORKSPACE → 默认工作区。只设环境变量不够（本脚本在仓库根运行，向上查找可能
    先命中别的目录），所以统一用全局选项 ``lwa --workspace <目录> <子命令>``，
    导入、配置、重启才不会落到默认工作区、而配置却写进了另一个目录。
    """
    return ["lwa", "--workspace", str(workspace), *args]


def workspace_root(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env = os.environ.get("LWA_WORKSPACE")
    if env:
        return Path(env).expanduser().resolve()
    marker = Path.home() / ".config" / "lwa" / "default-workspace"
    if not marker.is_file():
        raise SystemExit("找不到 LWA 默认工作区；请传 --workspace 或设置 LWA_WORKSPACE")
    return Path(marker.read_text(encoding="utf-8").strip()).expanduser().resolve()


def patch_manifest(app_dir: Path, *, mount_mode: str) -> None:
    path = app_dir / "local-web.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["hasDatabase"] = True
    manifest["database"] = {
        "type": "sqlite", "connectionString": None,
        "dataDir": "runtime/data", "dbFilename": "workbench.db",
    }
    manifest["resourceProfile"] = "medium"
    manifest["buildBaseFromAlias"] = True
    manifest["desiredAlias"] = ALIAS
    container = manifest.setdefault("container", {})
    container["resourceLimits"] = {"memory": "1g", "cpus": "1.5"}
    container["routeMode"] = "name"
    container["routeHost"] = ALIAS
    container["extraVolumes"] = [f"{PIPELINE}:/pipeline:{mount_mode}"]
    manifest["hostBuild"] = HOST_BUILD
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")


def ensure_env_local(app_dir: Path, config_path: str) -> None:
    path = app_dir / "docker" / ".env.local"
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    kept = [line for line in existing.splitlines()
            if not line.startswith("WORKBENCH_CONFIG=")]
    kept.append(ENV_LINE.format(config=config_path).rstrip("\n"))
    path.write_text("\n".join(kept) + "\n", encoding="utf-8")


def container_running() -> bool:
    try:
        result = subprocess.run(
            ["docker", "inspect", "-f", "{{.State.Running}}", f"lwa-{INSTANCE_ID}"],
            check=False, text=True, capture_output=True,
        )
    except OSError:
        return False
    return result.returncode == 0 and result.stdout.strip() == "true"


def main() -> int:
    global PIPELINE
    parser = argparse.ArgumentParser()
    parser.add_argument("--pipeline", default=str(DEFAULT_PIPELINE))
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--no-restart", action="store_true")
    parser.add_argument("--mode", choices=sorted(CONFIG), default="readonly",
                        help="readonly=真实生产只读；test-write=仅测试目录可编辑")
    args = parser.parse_args()
    PIPELINE = Path(args.pipeline).expanduser().resolve()
    mount_mode = MOUNT_MODE[args.mode]
    if not (PIPELINE / "3-基础设施" / "src" / "run.py").is_file():
        raise SystemExit(f"流水线根不可用：{PIPELINE}")

    run([sys.executable, str(ROOT / "scripts" / "stage_lwa_source.py")])
    staging = ROOT / "runtime" / "lwa-source"
    # 工作区只解析一次：下面的每条 lwa 子命令与 app_dir 的直接改写都用它。
    workspace = workspace_root(args.workspace)
    if not workspace.is_dir():
        raise SystemExit(f"LWA 工作区不存在：{workspace}")
    app_dir = workspace / "apps" / INSTANCE_ID

    if app_dir.is_dir():
        run(lwa_argv(workspace, "import", "--from-dir", str(staging),
                     "--update", INSTANCE_ID, "--yes"))
    else:
        run(lwa_argv(workspace, "import", "--from-dir", str(staging),
                     "--name", DISPLAY_NAME, "--path-alias", ALIAS, "--yes"))

    patch_manifest(app_dir, mount_mode=mount_mode)
    ensure_env_local(app_dir, CONFIG[args.mode])
    # 以 manifest 为准重新渲染构建参数（hostBuild/extraVolumes 是持久字段）。
    run(lwa_argv(workspace, "configure", INSTANCE_ID, "--host-build", HOST_BUILD))
    run(lwa_argv(workspace, "configure", INSTANCE_ID,
                 "--extra-volume", f"{PIPELINE}:/pipeline:{mount_mode}"))

    if not args.no_restart:
        try:
            run(lwa_argv(workspace, "restart", INSTANCE_ID))
        except subprocess.CalledProcessError:
            run(lwa_argv(workspace, "start", INSTANCE_ID))

    print()
    print(f"工作区：{workspace}")
    print(f"实例：{INSTANCE_ID}")
    print(f"别名：https://<LAN-IP>:8443/{ALIAS}/")
    if args.mode == "test-write":
        print("可写演示：流水线 rw，仅 6-测试和对比 可见；生产目录不在工作区列表。")
    else:
        print("只读模式：流水线 ro，allow_write=false；生产内容可浏览，不写回流水线。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())