#!/usr/bin/env python3
"""一条命令的端到端回归（WBS 5.4）：起一次性实例 → 无头浏览器跑关键链路 → 接口核对 → 清理。

把此前的浏览器探针（smoke-ui / verify-save-order / verify-unit-switch）收编成可断言的场景，
并补上 Word 往返、人工标记、发布门禁、审计面板。全程只碰临时副本：真实批次与台账
前后 SHA-256 必须零变化；运行数据（库、导出、上传件、缓存）都落在临时目录。

用法：
  python3 scripts/e2e_regression.py            # 全量（含真实流水线门禁）
  python3 scripts/e2e_regression.py --skip-gate
  python3 scripts/e2e_regression.py --keep --headed   # 失败时保留现场并显示浏览器
需要：src/web/dist 已构建（npm run build）、src/web/node_modules 里有 puppeteer-core、本机 Chrome。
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
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

ACTOR = "e2e-runner"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Client:
    def __init__(self, base: str):
        self.base = base

    def call(self, method: str, path: str, body: dict | None = None) -> object:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base + "/api/v1" + path, data=data, method=method,
                                     headers={"X-Actor": ACTOR, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                return json.loads(resp.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            raise AssertionError(f"{method} {path} → {exc.code}: {exc.read().decode('utf-8')[:400]}") from exc


def _wait_health(client: Client, proc: subprocess.Popen, timeout: float = 60.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise AssertionError("工作台进程提前退出")
        try:
            client.call("GET", "/health")
            return
        except Exception:  # noqa: BLE001
            time.sleep(0.2)
    raise AssertionError("健康检查超时")


def _pick_unit(client: Client, wid: str) -> tuple[str, str, dict]:
    """选一个体量适中的章：正文块足够多、英文够长，方便做改稿、往返与步骤切换。"""
    detail = client.call("GET", f"/workspaces/{wid}")
    units = sorted(detail["units"], key=lambda u: u["unit_id"])
    units = [u for u in units if u["volume"] and 6 <= u["blocks"] <= 60]
    if len(units) < 2:
        raise AssertionError("批次里可用于回归的章节不足两章")
    for unit in units:
        workspace = client.call("GET", f"/workspaces/{wid}/units/" + "/".join(
            urllib.parse.quote(part) for part in unit["unit_id"].split("/")) + "/workspace")
        bodies = [b for b in workspace["blocks"]
                  if b["kind"] == "body" and not b["confirmed"] and not b["has_draft"]
                  and len(b["en"]) >= 40 and not b["parked"]]
        # 6 块给既有的往返 / 冲突场景，第 7 块留给右侧英文栏的步骤切换场景。
        if len(bodies) >= 7:
            other = next(u for u in units if u["unit_id"] != unit["unit_id"])
            return unit["unit_id"], other["name"], workspace
    raise AssertionError("没有一章含 7 个以上未确认、无草稿、英文≥40 字符的正文块")


def _build_external_docx(workspace: dict, picks: dict[str, str], path: Path) -> None:
    """用工作台自己的写出函数模拟外部编辑器：修订作者不带工作台前缀。"""
    from server.domain.models import UnitWorkspace
    from server.services.exchange import write_review_docx

    texts = {b["id"]: b["en"] for b in workspace["blocks"]}
    for block_id in picks.values():
        texts[block_id] = texts[block_id] + f" E2E external {block_id}."
    write_review_docx(UnitWorkspace(**workspace), texts, [], path, actor="母语编辑", external=True)


def run(args: argparse.Namespace) -> int:
    sys.stdout.reconfigure(line_buffering=True)
    from tests.real._support import (  # noqa: F401  (复用只读复制与指纹工具)
        DEFAULT_PIPELINE_ROOT, KUAILE_EQ_BATCH, KUAILE_LEDGER, PIPELINE_VERSION, TEST_CONTAINER,
        copy_ledger, copy_real_batch, manifest_diff, sha256_manifest,
    )

    dist = ROOT / "src" / "web" / "dist"
    node_modules = ROOT / "src" / "web" / "node_modules" / "puppeteer-core"
    if not dist.exists() or not node_modules.exists():
        print("缺少前端构建或 puppeteer-core：cd src/web && npm install && npm run build", file=sys.stderr)
        return 2
    pipeline = Path(args.pipeline) if args.pipeline else DEFAULT_PIPELINE_ROOT
    batch_source = pipeline / KUAILE_EQ_BATCH
    ledger_source = pipeline / KUAILE_LEDGER
    if not batch_source.is_dir() or not ledger_source.is_dir():
        print(f"真实批次或台账不存在：{batch_source} / {ledger_source}", file=sys.stderr)
        return 2

    tmp = Path(tempfile.mkdtemp(prefix="wb-e2e-"))
    runtime = tmp / "runtime"
    container = tmp / TEST_CONTAINER
    artifacts = tmp / "artifacts"
    for folder in (runtime, container, artifacts):
        folder.mkdir(parents=True, exist_ok=True)
    config = tmp / "workbench.toml"
    config.write_text(
        f'pipeline_root = "{pipeline}"\n'
        f'output_roots = ["{container}"]\n'
        # 绑定版本跟着测试支持模块走：写死旧版本会让一次性实例一启动就降级只读。
        f'pipeline_version = "{PIPELINE_VERSION}"\n'
        "allow_write = true\n"
        f'runtime_dir = "{runtime}"\n', encoding="utf-8")

    print(f"[e2e] 临时目录 {tmp}")
    production_before = {"batch": sha256_manifest(batch_source), "ledger": sha256_manifest(ledger_source)}
    copy = copy_real_batch(batch_source, container / (batch_source.name + "-e2e"), batch_source)
    copy_ledger(ledger_source, copy / ".ledger")
    print(f"[e2e] 批次副本 {copy}")

    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {**os.environ, "WORKBENCH_CONFIG": str(config), "PYTHONPATH": str(ROOT / "src"),
           "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "server.app:app", "--host", "127.0.0.1", "--port", str(port),
         "--app-dir", str(ROOT / "src")], env=env, cwd=str(ROOT),
        stdout=open(tmp / "server.log", "w", encoding="utf-8"), stderr=subprocess.STDOUT)
    failures: list[str] = []
    try:
        client = Client(base)
        _wait_health(client, proc)
        info = client.call("POST", "/workspaces", {"path": str(copy)})
        wid = info["id"]
        unit_id, unit2_name, workspace = _pick_unit(client, wid)
        bodies = [b["id"] for b in workspace["blocks"] if b["kind"] == "body" and not b["confirmed"]
                  and not b["has_draft"] and len(b["en"]) >= 40 and not b["parked"]]
        picks = {"X": bodies[0], "Y": bodies[1], "W": bodies[2], "Z": bodies[3],
                 "C": bodies[4], "O": bodies[5], "S": bodies[6]}
        external = artifacts / "external.docx"
        _build_external_docx(workspace, {k: v for k, v in picks.items() if k in {"X", "Y", "W"}}, external)
        en_of = {b["id"]: b["en"] for b in workspace["blocks"]}
        merged = en_of[picks["Y"]] + f" E2E external {picks['Y']}. (merged)"
        print(f"[e2e] 工作区 {wid} 章节 {unit_id} 块 {picks}")

        node_env = {**os.environ, "WB_URL": base, "WB_WID": wid, "WB_UNIT": unit_id,
                    "WB_UNIT2_NAME": unit2_name, "WB_DOCX": str(external), "WB_Y_MERGED": merged,
                    "WB_C_MERGED": en_of[picks["C"]] + " B first. A second.",
                    "WB_RESULT": str(artifacts / "e2e-result.json"), "WB_SHOTS": str(artifacts),
                    "WB_HEADED": "1" if args.headed else "0", "WB_GATE": "0" if args.skip_gate else "1",
                    **{f"WB_{key}": value for key, value in picks.items()}}
        if args.debug_server:
            # 调试：保留实例常驻，打印环境变量后交还给终端手动跑 node。
            print("[e2e] 实例常驻：", base)
            env_file = artifacts / "node-env.json"
            env_file.write_text(json.dumps({k: v for k, v in node_env.items() if k.startswith("WB_")},
                                           ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"[e2e] 手动调试：python3 scripts/e2e_regression.py --debug-node {env_file}")
            proc.wait()
            return 0
        node = subprocess.run(["node", "scripts/e2e.mjs"], cwd=str(ROOT / "src" / "web"), env=node_env,
                              capture_output=True, text=True, timeout=900)
        sys.stdout.write(node.stdout)
        if node.returncode != 0:
            failures.append(f"浏览器场景失败（exit={node.returncode}）：{node.stderr[-1500:]}")

        # ---- 接口侧核对：外部改动只有逐条采纳后才落草稿，且走草稿版本号 ----
        unit_path = f"/workspaces/{wid}/units/" + "/".join(urllib.parse.quote(p) for p in unit_id.split("/"))
        drafts = {d["block_id"]: d for d in client.call("GET", unit_path + "/drafts")}
        expect = {
            picks["X"]: (en_of[picks["X"]] + f" E2E external {picks['X']}.", 1),
            picks["Y"]: (en_of[picks["Y"]] + f" E2E external {picks['Y']}. (merged)", 2),
            picks["C"]: (en_of[picks["C"]] + " B first. A second.", 2),
            picks["O"]: (en_of[picks["O"]] + " E2E offline. unsynced.", 2),
        }
        for block_id, (text, rev) in expect.items():
            got = drafts.get(block_id)
            # X：外部稿一次采纳 → 第 1 版；Y：网页至少改过一次再合并采纳 → 版本号 ≥ 2（自动保存次数不定）。
            rev_ok = bool(got) and (int(got["rev"]) == rev if rev == 1 else int(got["rev"]) >= rev)
            if not got or got["text"] != text or not rev_ok:
                failures.append(f"草稿不符 {block_id}: got={got and (got['text'][-40:], got['rev'])} want=({text[-40:]}, {rev})")
        if picks["W"] in drafts:
            failures.append("被驳回的外部改稿不应产生草稿")
        for key in ("X", "Y"):
            if not drafts.get(picks[key], {}).get("text", "").startswith(
                    next(b["en"] for b in workspace["blocks"] if b["id"] == picks[key])):
                failures.append(f"{key} 采纳后的草稿应以原文开头")
        # 步骤切换场景：成功落盘后切走、409 时停在编辑态再处置，最后一段草稿必须带着这三笔改动。
        step_text = drafts.get(picks["S"], {}).get("text", "")
        for tail in (" E2E shortcut.", " E2E step-switch.", " E2E keep-me."):
            if tail not in step_text:
                failures.append(f"步骤切换场景的草稿缺少 {tail!r}")
        if drafts.get(picks["Z"], {}).get("text", "").endswith(" E2E unit-switch.") is not True:
            failures.append("切章前未保存草稿")
        pending = client.call("GET", unit_path + "/exchange/word/imports")
        if pending != []:
            failures.append(f"处置完后仍有待办提案：{len(pending)} 份导入")
        audit = client.call("GET", "/audit?category=exchange&limit=200")
        actions = [row["action"] for row in audit]
        for needed in ("word.export", "word.import", "word.decide", "word.decide", "word.decide"):
            if needed in actions:
                actions.remove(needed)
            else:
                failures.append(f"审计缺少 {needed}")
        integrity = client.call("GET", "/audit/integrity")
        if not integrity.get("ok"):
            failures.append(f"审计链断裂：{integrity.get('first_break')}")
        exported = artifacts / "exported.docx"
        if exported.is_file():
            import zipfile

            with zipfile.ZipFile(exported) as archive:
                if "word/document.xml" not in archive.namelist():
                    failures.append("导出的校对稿不是有效 docx")
        else:
            failures.append("浏览器没有拿到导出的校对稿")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()

    production_after = {"batch": sha256_manifest(batch_source), "ledger": sha256_manifest(ledger_source)}
    for name in production_before:
        diff = manifest_diff(production_before[name], production_after[name])
        if diff:
            failures.append(f"生产数据被改动（{name}）：{list(diff)[:5]}")

    if failures:
        print("\n[e2e] 失败：")
        for item in failures:
            print("  -", item)
        print(f"[e2e] 现场保留在 {tmp}（server.log、artifacts/）")
        return 1
    if args.keep:
        print(f"[e2e] 通过；现场保留在 {tmp}")
    else:
        shutil.rmtree(tmp, ignore_errors=True)
        print("[e2e] 通过，临时目录已清理")
    return 0


def debug_node(env_file: str) -> int:
    """配合 --debug-server：用实例写出的环境变量单独重跑浏览器脚本，方便看完整报错。"""
    env = {**os.environ, **json.loads(Path(env_file).read_text(encoding="utf-8"))}
    return subprocess.call(["node", "scripts/e2e.mjs"], cwd=str(ROOT / "src" / "web"), env=env)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--keep", action="store_true", help="通过后也保留临时目录")
    parser.add_argument("--headed", action="store_true", help="显示浏览器窗口")
    parser.add_argument("--skip-gate", action="store_true", help="跳过真实流水线发布门禁场景")
    parser.add_argument("--pipeline", default="", help="流水线根目录（默认取 tests/real/_support 的常量）")
    parser.add_argument("--debug-server", action="store_true", help="调试：只拉起一次性实例并常驻")
    parser.add_argument("--debug-node", default="", help="调试：用 --debug-server 写出的环境变量文件重跑浏览器脚本")
    args = parser.parse_args()
    if args.debug_node:
        return debug_node(args.debug_node)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
