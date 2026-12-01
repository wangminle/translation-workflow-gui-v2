#!/usr/bin/env python3
"""一条命令把工作台同步到 LWA 实例并重启（只读演示部署）。

做的事：
  1. 暂存干净源码（scripts/stage_lwa_source.py）；
  2. 首次导入或原地更新 LWA 实例（``--instance`` 未命中时先找回同源的派生实例）；
  3. 回填扫描器不会自动识别的 manifest 字段（SQLite data/ 挂载、资源档位、别名）；
  4. 写入 WORKBENCH_CONFIG，配置 hostBuild 与流水线只读挂载；
  5. 重启实例。

别名口径：新建时用 ``--alias``（缺省 translation-workbench）；更新时不传
``--alias`` 则沿用实例现值。显式换别名走 ``lwa alias set``（LWA 的别名接口），
由它同步 manifest 与 Caddy 片段——只改 manifest 的话，容器端口不变且旧片段
仍在，start/restart 都不会重写网关入口。

``--workspace`` 只解析一次；导入、配置、重启每条 lwa 子命令都显式带上这个工作区
（``lwa --workspace <目录> <子命令>``），与直接改写 app_dir 的目录是同一个。

用法：
  python3 scripts/deploy_lwa.py
  python3 scripts/deploy_lwa.py --pipeline /path/to/translation-workflow --no-restart
  # 生产只读实例照常，另起一个可写演示实例：
  python3 scripts/deploy_lwa.py --mode test-write --instance lwa-demo \
      --alias translation-workbench-demo --name "翻译工作台（M5 可写演示）"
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


def read_manifest(app_dir: Path) -> dict | None:
    path = app_dir / "local-web.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def manifest_alias(manifest: dict) -> str:
    """实例当前生效的路径别名（routeHost 优先，再退到 desiredAlias/pathAlias）。"""
    for section in ("container", "static"):
        config = manifest.get(section) or {}
        host = str(config.get("routeHost") or "").strip()
        if config.get("routeMode") == "name" and host:
            return host
    for key in ("desiredAlias", "pathAlias"):
        value = str(manifest.get(key) or "").strip()
        if value:
            return value
    return ""


def current_alias(app_dir: Path) -> str:
    manifest = read_manifest(app_dir)
    return manifest_alias(manifest) if manifest else ""


def patch_manifest(app_dir: Path, *, mount_mode: str, alias: str | None = None) -> None:
    """回填 manifest 持久字段；``alias=None`` 时保持实例现有别名不变。"""
    path = app_dir / "local-web.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["hasDatabase"] = True
    manifest["database"] = {
        "type": "sqlite", "connectionString": None,
        "dataDir": "runtime/data", "dbFilename": "workbench.db",
    }
    manifest["resourceProfile"] = "medium"
    manifest["buildBaseFromAlias"] = True
    container = manifest.setdefault("container", {})
    container["resourceLimits"] = {"memory": "1g", "cpus": "1.5"}
    if alias:
        manifest["desiredAlias"] = alias
        container["routeMode"] = "name"
        container["routeHost"] = alias
    container["extraVolumes"] = [f"{PIPELINE}:/pipeline:{mount_mode}"]
    manifest["hostBuild"] = HOST_BUILD
    # 首次导入时 hostBuild 是我们直接写进 manifest 的，lwa configure 会认为
    # 值未变化而不置 pending，随后 restart 就不会执行宿主构建（dist 缺失，
    # 首页 404）。这里按产物是否存在补上待处理标记。
    if not (app_dir / "current" / "src" / "web" / "dist").is_dir():
        manifest["hostBuildPending"] = True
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


def select_app_dir(app_dir: Path, workspace: Path, alias: str) -> Path | None:
    """``lwa import`` 会按显示名称推导实例 ID。

    指定的 ``--instance`` 在首次导入时未必被采用（例如名称里的 M5 被推导成
    ``m5``）。导入后若目标目录不存在，就按别名找回实际实例目录，避免后续
    manifest/env/configure 写到不存在的路径。
    """
    if app_dir.is_dir():
        return app_dir
    apps = workspace / "apps"
    if not apps.is_dir():
        return None
    for child in sorted(apps.iterdir()):
        manifest = read_manifest(child)
        if manifest and alias and manifest_alias(manifest) == alias:
            return child
    return None


def _same_source(manifest: dict, staging: Path) -> bool:
    source = str(manifest.get("sourceDirPath") or "").strip()
    if not source:
        return False
    try:
        return Path(source).expanduser().resolve() == staging.resolve()
    except OSError:
        return False


def _mounts_pipeline(manifest: dict, mount_mode: str) -> bool:
    volumes = (manifest.get("container") or {}).get("extraVolumes") or []
    return any(str(volume).endswith(f":/pipeline:{mount_mode}") for volume in volumes)


def find_existing_instance(workspace: Path, *, staging: Path, alias: str | None,
                           mount_mode: str) -> Path | None:
    """按 ``--instance`` 找不到目录时，找回同一暂存源、同一挂载模式的实例。

    ``lwa import`` 按显示名称推导 ID（lwa-demo → m5），重复部署同一别名时若不先
    认出这个派生实例，会再次尝试新建，而 LWA 在导入前就会拒绝已占用的别名。
    同源 + 同挂载模式保证不会把只读生产实例当成可写演示实例更新。

    ``alias`` 省略时不做别名匹配：只有唯一候选才复用，多个候选视为无法判定，
    避免把同名源下的另一个实例误当成目标。
    """
    apps = workspace / "apps"
    if not apps.is_dir():
        return None
    candidates: list[Path] = []
    for child in sorted(apps.iterdir()):
        manifest = read_manifest(child)
        if not manifest:
            continue
        if alias and manifest_alias(manifest) != alias:
            continue
        if not _same_source(manifest, staging):
            continue
        if not _mounts_pipeline(manifest, mount_mode):
            continue
        candidates.append(child)
    if not candidates:
        return None
    if alias:
        return candidates[0]
    return candidates[0] if len(candidates) == 1 else None


def main() -> int:
    global PIPELINE, INSTANCE_ID, DISPLAY_NAME
    parser = argparse.ArgumentParser()
    parser.add_argument("--pipeline", default=str(DEFAULT_PIPELINE))
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--no-restart", action="store_true")
    parser.add_argument("--mode", choices=sorted(CONFIG), default="readonly",
                        help="readonly=真实生产只读；test-write=仅测试目录可编辑")
    parser.add_argument("--instance", default=INSTANCE_ID,
                        help="LWA 实例 ID（默认 lwa-source；可写演示可另起 lwa-demo）")
    parser.add_argument("--alias", default=None,
                        help="路径别名（新建缺省 translation-workbench；更新时省略则沿用现值）")
    parser.add_argument("--name", default=DISPLAY_NAME,
                        help="首次导入时显示的实例名称")
    args = parser.parse_args()
    INSTANCE_ID, DISPLAY_NAME = args.instance, args.name
    requested_alias = (args.alias or "").strip()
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

    if not app_dir.is_dir():
        # lwa import 按显示名称推导 ID：重复部署同一别名时，先认出同源派生实例，
        # 否则会再次尝试新建并被「别名已占用」挡在导入之前。
        derived = find_existing_instance(
            workspace, staging=staging,
            alias=requested_alias or None, mount_mode=mount_mode,
        )
        if derived is not None:
            INSTANCE_ID, app_dir = derived.name, derived
            print(f"找回同源派生实例 {INSTANCE_ID}（别名 {current_alias(app_dir)}），按更新处理")

    previous_alias = ""
    if app_dir.is_dir():
        created = False
        previous_alias = current_alias(app_dir)
        run(lwa_argv(workspace, "import", "--from-dir", str(staging),
                     "--update", INSTANCE_ID, "--yes"))
        # 更新时不动别名：省略 --alias 沿用实例现值，显式变更交给 lwa alias set。
        patch_manifest(app_dir, mount_mode=mount_mode)
    else:
        created = True
        target_alias = requested_alias or ALIAS
        run(lwa_argv(workspace, "import", "--from-dir", str(staging),
                     "--name", DISPLAY_NAME, "--path-alias", target_alias, "--yes"))
        selected = select_app_dir(app_dir, workspace, target_alias)
        if selected is not None:
            INSTANCE_ID, app_dir = selected.name, selected
            print(f"实例 ID 由 lwa 推导为 {INSTANCE_ID}（别名 {target_alias}）")
        patch_manifest(app_dir, mount_mode=mount_mode, alias=target_alias)

    ensure_env_local(app_dir, CONFIG[args.mode])
    # 以 manifest 为准重新渲染构建参数（hostBuild/extraVolumes 是持久字段）。
    run(lwa_argv(workspace, "configure", INSTANCE_ID, "--host-build", HOST_BUILD))
    run(lwa_argv(workspace, "configure", INSTANCE_ID,
                 "--extra-volume", f"{PIPELINE}:/pipeline:{mount_mode}"))

    alias_changed = not created and bool(requested_alias) and requested_alias != previous_alias
    rebuilt = False
    if alias_changed:
        # 容器开启了 buildBaseFromAlias=True 且为 Python+Vite：若直接对运行中旧 dist 调
        # lwa alias set，LWA 的 SPA 守卫会因入口 HTML 仍引用 /旧别名/assets/ 硬拒绝；
        # 按 LWA 官方迁移序：先关跟随注入目标 VITE_BASE → rebuild → alias set → 恢复跟随。
        if not args.no_restart:
            run(lwa_argv(workspace, "configure", INSTANCE_ID,
                         "--no-follow-alias-base",
                         "--build-env", f"VITE_BASE=/{requested_alias}/"))
            run(lwa_argv(workspace, "rebuild", INSTANCE_ID))
            run(lwa_argv(workspace, "alias", "set", INSTANCE_ID, requested_alias))
            run(lwa_argv(workspace, "configure", INSTANCE_ID,
                         "--follow-alias-base", "--clear-build-env"))
            rebuilt = True
        else:
            run(lwa_argv(workspace, "alias", "set", INSTANCE_ID, requested_alias))
            print(f"提示：已指定 --no-restart，变更别名后须执行 lwa rebuild {INSTANCE_ID} 重建前端产物")
    target_alias = requested_alias or (ALIAS if created else previous_alias)

    if not args.no_restart and not rebuilt:
        dist = app_dir / "current" / "src" / "web" / "dist"
        if created and app_dir.is_dir() and not dist.is_dir():
            # 新建实例首次必须 rebuild：restart 不会执行 hostBuild，镜像里没有
            # 前端产物，别名首页会 404。
            run(lwa_argv(workspace, "rebuild", INSTANCE_ID))
        else:
            try:
                run(lwa_argv(workspace, "restart", INSTANCE_ID))
            except subprocess.CalledProcessError:
                run(lwa_argv(workspace, "start", INSTANCE_ID))

    print()
    print(f"工作区：{workspace}")
    print(f"实例：{INSTANCE_ID}")
    print(f"别名：{f'https://<LAN-IP>:8443/{target_alias}/' if target_alias else '未设置'}")
    if args.mode == "test-write":
        print("可写演示：流水线 rw，仅 6-测试和对比 可见；生产目录不在工作区列表。")
    else:
        print("只读模式：流水线 ro，allow_write=false；生产内容可浏览，不写回流水线。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())