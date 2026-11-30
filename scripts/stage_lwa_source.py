#!/usr/bin/env python3
"""暂存一份可直接交给 ``lwa import --from-dir`` 的干净源码。

LWA 生成的 .dockerignore 只排除 .git/.venv/node_modules 等，不排除
``runtime/``、``tests/``；直接导入工作目录会把本地 SQLite（含草稿）与
作业快照打进镜像。这里只复制运行所需的文件，并排除本地产物。

安全顺序：先校验源文件齐全，再动目标目录；目标目录若已存在且非空，必须是本脚本
自己暂存出来的（带标记，或就是默认的 runtime/lwa-source），否则一律拒绝——
``--dest`` 误指向 src/web、config 或有数据的 runtime 时，不能先递归删除再报错。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IGNORE = shutil.ignore_patterns(
    "__pycache__", "*.py[cod]", ".pytest_cache", ".mypy_cache", ".ruff_cache",
    "node_modules", "dist", ".vite", "*.tsbuildinfo", ".DS_Store",
)
FILES = ["main.py", "requirements.txt", "pyproject.toml"]
DIRS = ["src/server", "src/web"]
MANAGED_NAME = "lwa-source"
MARKER_TOOL = "stage_lwa_source.py"


def managed_dest(root: Path) -> Path:
    return (root / "runtime" / MANAGED_NAME).resolve()


def marker_path(dest: Path) -> Path:
    """归属标记放在目标目录旁边：不进镜像，也不随目录一起被替换掉。"""
    return dest.with_name(dest.name + ".staged.json")


def belongs_to_this_tool(dest: Path, root: Path) -> bool:
    if dest == managed_dest(root):
        return True
    try:
        record = json.loads(marker_path(dest).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(record, dict) and record.get("tool") == MARKER_TOOL


def guard_dest(dest: Path, root: Path) -> None:
    """目标目录必须是「可以安全整体替换」的位置，否则拒绝。"""
    if dest.parent == dest:
        raise SystemExit(f"目标目录非法：{dest}")
    if dest == root or dest in root.parents:
        raise SystemExit(f"拒绝覆盖项目根目录或其上级目录：{dest}")
    if root in dest.parents and dest != managed_dest(root):
        raise SystemExit(f"目标目录位于项目内且不是受管暂存目录，拒绝替换：{dest}")
    if dest.exists() and not dest.is_dir():
        raise SystemExit(f"目标路径已存在且不是目录，拒绝替换：{dest}")
    if dest.exists() and any(dest.iterdir()) and not belongs_to_this_tool(dest, root):
        raise SystemExit(
            f"目标目录非空且不是本脚本暂存出来的，拒绝替换：{dest}\n"
            "如确需使用该目录，请先手动清空或换一个 --dest。")


def check_sources(root: Path) -> None:
    """替换受管暂存目录之前先确认源文件齐全；缺文件时不动任何已有目录。"""
    missing = [root / name for name in FILES if not (root / name).is_file()]
    missing += [root / name for name in DIRS if not (root / name).is_dir()]
    if not (root / "config").is_dir():
        missing.append(root / "config")
    if missing:
        raise SystemExit("缺少部署文件，未改动任何目录：" + "、".join(str(p) for p in missing))


def copy_sources(root: Path, dest: Path) -> None:
    """把运行所需文件从 root 复制到 dest（dest 已存在且为空）。"""
    for name in FILES:
        shutil.copy2(root / name, dest / name)
    shutil.copytree(root / "config", dest / "config",
                    ignore=shutil.ignore_patterns("*.local.toml", "workbench.toml"))
    for name in DIRS:
        shutil.copytree(root / name, dest / name, ignore=IGNORE)
    web_dist = dest / "src" / "web" / "dist"
    if web_dist.exists():
        shutil.rmtree(web_dist)


def stage(dest: Path, root: Path | None = None) -> int:
    root = (root or ROOT).resolve()
    dest = Path(dest).expanduser().resolve()
    guard_dest(dest, root)
    check_sources(root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    # 先在旁边拼好完整目录，最后一步才替换旧目录；中途失败不会留下半套源码。
    staging = dest.parent / f".{dest.name}.staging-{os.getpid()}"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    copy_sources(root, staging)
    previous = None
    if dest.exists():
        previous = dest.with_name(f".{dest.name}.previous-{os.getpid()}")
        shutil.rmtree(previous, ignore_errors=True)
        os.replace(dest, previous)
    try:
        os.replace(staging, dest)
    except OSError:
        if previous is not None:
            os.replace(previous, dest)
        raise
    marker_path(dest).write_text(
        json.dumps({"tool": MARKER_TOOL, "root": str(root)}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    if previous is not None:
        shutil.rmtree(previous, ignore_errors=True)
    files = sum(1 for p in dest.rglob("*") if p.is_file())
    print(f"LWA 源码已暂存：{dest}（{files} 个文件）")
    print("下一步：lwa import --from-dir " + str(dest) + " ...")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dest", default=str(ROOT / "runtime" / MANAGED_NAME))
    args = parser.parse_args()
    return stage(Path(args.dest))


if __name__ == "__main__":
    raise SystemExit(main())
