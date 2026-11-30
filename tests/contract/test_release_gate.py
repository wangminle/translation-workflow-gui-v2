"""WBS 4.4 / 4.5 发布门禁、批准签收与正式交付（离线，假引擎 + 假工具输出）。

覆盖：三项工具输出解析、FAIL/WARN 回跳定位、WARN 逐条签收、批准实时投影、
批准失效后 422、未落稿草稿阻断导出、白名单参数校验、归档只读。
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from server.domain.errors import Forbidden, Unprocessable
from server.gateway.runner import CommandResult, EngineGateway
from server.services.release import (
    delivery_scope_args, locate_message, parse_format_check, parse_release_gate,
    parse_structure_check,
)
from server.util import sha256_file

W = "{wid}"
BASE = f"/api/v1/workspaces/{W}"


def _install(monkeypatch, client, state: dict) -> Path:
    """在夹具批次里放一份合订本，并替换网关的工具与桥接调用。"""
    scenario = client.scenario
    batch = Path(scenario["batch"])
    final = batch / "卷一" / "卷一-英文译文-20261101.md"
    final.parent.mkdir(parents=True, exist_ok=True)
    final.write_text("# 卷一\n\nChapter One\n\nThe first paragraph.\n", encoding="utf-8")
    approval_path = batch / "卷一" / "发布批准.json"
    original_bridge = EngineGateway.bridge
    # 扫描器实际选中的 Step4（夹具有三候选时取最后一个字母稿），结构自检的输出要指向它。
    from server.gateway.adapters import WorkspaceScanner

    picked = WorkspaceScanner(client.app_settings).scan()[0].units[0].step4_path
    state["picked_step4"] = str(picked)

    def fake_tool(self, tool, args, *, book_slug, output_root, mode, timeout=600, writable=False):
        state.setdefault("calls", []).append((tool, list(args), writable))
        if tool == "release_gate":
            if "approve" in args:
                approver = next(a.split("=", 1)[1] for a in args if a.startswith("--approver="))
                basis = next(a.split("=", 1)[1] for a in args if a.startswith("--basis="))
                approval_path.write_text(json.dumps({
                    "unit": "卷一", "approver": approver, "basis": basis, "date": "2026-11-30 13:00",
                    "warnings_at_approval": ["术语冲突 3 处"],
                    "files": [{"path": str(final), "sha256": sha256_file(final)}],
                }, ensure_ascii=False), encoding="utf-8")
                return CommandResult(True, 0, args, stdout="已写批准记录\n")
            if state.get("fail"):
                return CommandResult(False, 1, args, stdout=(
                    "⚠ 术语冲突 3 处\n✗ 无人工批准记录\n✗ 缺 step4：卷一/章一 U01-P0002\n\n"
                    "=== 发布门禁未通过：2 项阻断 / 1 项警告 ===\n"))
            if not approval_path.exists():
                return CommandResult(False, 1, args, stdout=(
                    "⚠ 术语冲突 3 处\n✗ 无人工批准记录（发布批准.json）：先人工复核\n"
                    + ("✗ 尚无已提交交付批次\n" if state.get("ledger") and not state.get("delivery") else "")
                    +
                    "=== 发布门禁未通过：1 项阻断 / 1 项警告 ===\n"))
            return CommandResult(True, 0, args, stdout=(
                "⚠ 术语冲突 3 处\n\n=== 发布门禁通过：0 阻断 / 1 警告（AI 修订稿已获人工批准，可交付） ===\n"))
        if tool == "delivery_format_check":
            if state.get("format_fail"):
                return CommandResult(False, 1, args, stdout=(
                    "【交付前形式检查】\n  ✓ 合订 md 存在\n  ✗ docx 左右两列对照 — 未找到两列表格\n\n"
                    "结论：1/2 通过；1 项待处理\n"))
            return CommandResult(True, 0, args, stdout=(
                "【交付前形式检查】\n  ✓ 合订 md 存在\n  ✓ 合订中英对照 docx 存在\n\n结论：2/2 通过\n"))
        if tool == "md_structure_check":
            if state.get("struct_fail"):
                return CommandResult(False, 1, args, stdout=(
                    f"{picked}\n   - `<u>` 不成对：开 2 / 闭 1\n\n"
                    "合计 1 份文件 / 1 项（阻断 1）\n"))
            return CommandResult(True, 0, args, stdout=f"{batch}：所有 step4 md 未发现结构问题\n")
        if tool == "md2docx":
            Path(args[1]).write_text("FAKE-DOCX:" + Path(args[0]).read_text(encoding="utf-8"),
                                     encoding="utf-8")
            return CommandResult(True, 0, args, stdout=f"[ok] {args[0]} → {args[1]}\n")
        raise AssertionError(f"unexpected tool {tool}")

    def fake_bridge(self, op, payload, *, timeout=120):
        if op == "approval_status":
            problems = []
            current = {str(final): sha256_file(final)}
            out = {"key": payload["key"], "approval_path": str(approval_path), "exists": approval_path.exists(),
                   "valid": False, "approver": "", "basis": "", "date": "", "approval_sha256": "",
                   "warnings_at_approval": [], "files": [], "problems": problems,
                   "ledger_track": bool(state.get("ledger")),
                   "finals": [{"path": p, "role": "md", "sha256": s} for p, s in current.items()]}
            if not approval_path.exists():
                problems.append("无人工批准记录：须人工复核后由批准人签收")
                return out
            rec = json.loads(approval_path.read_text(encoding="utf-8"))
            out.update(approver=rec["approver"], basis=rec["basis"], date=rec["date"],
                       approval_sha256=sha256_file(approval_path),
                       warnings_at_approval=rec.get("warnings_at_approval") or [])
            recorded = {i["path"]: i["sha256"] for i in rec["files"]}
            out["files"] = [{"path": p, "role": "md", "sha256": recorded.get(p, ""),
                             "current_sha256": current.get(p, ""),
                             "ok": recorded.get(p) == current.get(p)} for p in sorted(set(recorded) | set(current))]
            if recorded != current:
                problems.append("批准后产物被改动：卷一-英文译文-20261101.md")
            out["valid"] = not problems
            return out
        if op == "locate_issues":
            return {"path": payload["step4_path"], "paragraphs": 4,
                    "issues": [{"paragraph": 2, "item": "`<u>` 不成对：开 2 / 闭 1", "blocking": True}]}
        if op == "delivery_commit":
            assert state.get("ledger")
            state.setdefault("calls", []).append((op, [], True))
            state["delivery"] = True
            if state.get("fail_after_delivery"):
                state["fail"] = True
            return {"batch_id": payload["batch_id"]}
        if op == "verify_docx":
            text = Path(payload["docx_path"]).read_text(encoding="utf-8")
            ok = text.startswith("FAKE-DOCX:")
            return {"ok": ok, "paragraphs": 3, "expected": 3, "problems": [] if ok else ["正文缺失"]}
        # 其余操作（assemble、doctor 等）沿用夹具的假引擎。
        return original_bridge(self, op, payload, timeout=timeout)

    monkeypatch.setattr(EngineGateway, "run_tool", fake_tool)
    monkeypatch.setattr(EngineGateway, "bridge", fake_bridge)
    return final


def _run_gate(client):
    return client.post(BASE.format(wid=client.wid) + "/release/gate", json={"target": "卷一"}).json()


def _approve(client, **overrides):
    """与页面一致：先跑门禁拿到报告，再把报告的 WARN 指纹随批准一起提交。"""
    body = {"approver": "核定人甲", "basis": "逐段复核完成",
            "acknowledgements": [{"id": "rg-1", "reason": "术语变体已逐条核对"}],
            "warn_fingerprint": _run_gate(client)["warn_fingerprint"]}
    body.update(overrides)
    return client.post(BASE.format(wid=client.wid) + "/release/approve?target=卷一", json=body)


@pytest.mark.parametrize(("overrides", "options", "expected", "writes"), [
    ({}, {"format_fail": True}, 422, []),
    ({"acknowledgements": []}, {}, 422, []),
    ({}, {"fail_after_delivery": True}, 422, ["delivery_commit"]),
    ({}, {}, 200, ["delivery_commit", "release_gate"]),
])
def test_ledger_approval_checks_before_delivery_and_rechecks_after(
        client, monkeypatch, overrides, options, expected, writes):
    state = {"ledger": True, **options}
    _install(monkeypatch, client, state)
    response = _approve(client, **overrides)
    assert response.status_code == expected, response.text
    assert [tool for tool, _, writable in state["calls"] if writable] == writes


# ---------------- 解析器 ----------------


def test_parse_release_gate_lines():
    items = parse_release_gate(
        "⚠ 术语冲突 3 处\n✗ 无人工批准记录\n✗ 批准记录与当前产物不一致\n\n=== 发布门禁未通过：2 项阻断 / 1 项警告 ===\n", 1)
    assert [i.level for i in items] == ["warn", "fail", "fail"]
    assert items[1].message == "无人工批准记录" and items[0].id == "rg-1"
    ok = parse_release_gate("\n=== 发布门禁通过：0 阻断 / 2 警告（AI 修订稿已获人工批准，可交付） ===\n", 0)
    assert ok[-1].level == "pass" and "发布门禁通过" in ok[-1].message
    broken = parse_release_gate("", 2, stderr="Traceback …")
    assert broken[0].level == "fail" and "exit=2" in broken[0].message


def test_parse_format_and_structure_lines():
    fmt = parse_format_check("【交付前形式检查】\n  ✓ 合订 md 存在\n  ✗ docx 左右两列对照 — 未找到两列表格\n\n结论：1/2 通过；1 项待处理\n", 1)
    assert [i.level for i in fmt] == ["pass", "fail", "fail"]
    assert fmt[1].message == "docx 左右两列对照：未找到两列表格"
    struct = parse_structure_check("/b/卷一/章一/第4步.md\n   - `<u>` 不成对：开 2 / 闭 1\n   - `**` 个数为奇数（3），加粗未闭合\n合计 1 份文件 / 2 项（阻断 1）\n", 1)
    assert [i.level for i in struct] == ["fail", "warn", "pass"]
    assert struct[0].file.endswith("第4步.md") and struct[0].id == "msc-1"
    clean = parse_structure_check("/b：所有 step4 md 未发现结构问题\n", 0)
    assert clean[0].level == "pass"
    clean_file = parse_structure_check("章一-第4步-AI初审.md：未发现问题\n", 0)
    assert [item.level for item in clean_file] == ["pass"]


def test_locate_message_extracts_unit_and_block():
    unit, block = locate_message("缺 step4：卷一/章一 U37-P0002.1")
    assert (unit, block) == ("", "U37-P0002.1")
    unit, block = locate_message("`<u>` 不成对", file="/x/卷一/人生苦旅/人生苦旅-第4步-AI初审-A-20261120.md")
    assert unit == "人生苦旅" and block == ""


def test_delivery_scope_uses_volume_and_chapter_never_unit():
    from types import SimpleNamespace

    assert delivery_scope_args("volume", "卷一", []) == ["--volume=卷一"]
    assert delivery_scope_args("unit", "章一", [SimpleNamespace(volume="卷一")]) == [
        "--volume=卷一", "--chapter=章一"]
    # 独立单元没有父卷：单元名就是脚本要求的顶层 --volume，不能只传可选的 --chapter。
    assert delivery_scope_args("unit", "章一", [SimpleNamespace(volume="")]) == ["--volume=章一"]


def test_tool_argv_whitelist():
    ok = EngineGateway.tool_argv("release_gate", ["--book=kuaile", "--volume=卷三", "check"])
    assert ok[0] == "src/release_gate.py" and ok[-1] == "check"
    assert EngineGateway.tool_argv("md2docx", ["/a/b.md", "/a/b.docx"]) == ["src/md2docx.py", "/a/b.md", "/a/b.docx"]
    for tool, args in (("release_gate", ["--book=kuaile", "--output-root=/x", "check"]),
                       ("release_gate", ["--book=kuaile", "--volume=卷三", "destroy"]),
                       ("ledger_cli", ["--book=kuaile", "artifacts", "--out=/x", "--evil=1"]),
                       ("release_gate", ["--basis=ok", "check", ""]),
                       ("release_gate", ["--volume=卷三", "CHECK"])):
        with pytest.raises(Forbidden):
            EngineGateway.tool_argv(tool, args)
    with pytest.raises(ValueError):
        EngineGateway.tool_argv("rm_rf", [])


# ---------------- 服务流程 ----------------


def test_gate_report_parses_tools_and_locates_fail_to_block(client, monkeypatch):
    state = {"fail": True, "struct_fail": True}
    _install(monkeypatch, client, state)
    base = BASE.format(wid=client.wid)
    targets = client.get(base + "/release/targets").json()
    assert [t["key"] for t in targets["targets"]] == ["卷一"] and targets["targets"][0]["kind"] == "volume"
    assert client.get(base + "/release/gate", params={"target": "卷一"}).json() is None

    resp = client.post(base + "/release/gate", json={"target": "卷一"})
    assert resp.status_code == 200, resp.text
    delivery = [args for tool, args, _ in state.get("calls", []) if tool == "delivery_format_check"]
    assert delivery, state.get("calls")
    assert "--volume=卷一" in delivery[-1] and not any(str(a).startswith("--unit=") for a in delivery[-1])
    structure = [args for tool, args, _ in state.get("calls", []) if tool == "md_structure_check"]
    assert structure == [[f"--root={state['picked_step4']}"]]
    report = resp.json()
    assert report["ok"] is False and report["fail_count"] >= 3 and report["warn_count"] == 1
    tools = [g["tool"] for g in report["groups"]]
    assert tools == ["release_gate", "delivery_format_check", "md_structure_check", "approval"]
    assert all(g["exit_code"] in (0, 1) for g in report["groups"][:3])
    assert "发布门禁未通过" in report["groups"][0]["summary"]
    # 带块 ID 的阻断项定位到具体块；结构自检项按段序号落到块 U01-P0003。
    block_fail = next(i for i in report["groups"][0]["items"] if "U01-P0002" in i["message"])
    assert block_fail["unit_id"] == "卷一/章一" and block_fail["block_id"] == "U01-P0002"
    struct = next(i for i in report["groups"][2]["items"] if i["level"] == "fail")
    assert struct["unit_id"] == "卷一/章一" and struct["block_id"] == "U01-P0003"
    approval = report["groups"][3]
    assert approval["ok"] is False and "无人工批准记录" in approval["items"][0]["message"]
    assert report["approval"]["exists"] is False and report["approval"]["valid"] is False
    # 所有工具调用都是只读；GET 读到缓存报告。
    assert all(not writable for _, _, writable in state["calls"])
    assert client.get(base + "/release/gate", params={"target": "卷一"}).json()["target"] == "卷一"
    # 门禁有 FAIL：批准与导出都在服务端被拒。
    assert client.post(base + "/release/approve?target=卷一", json={
        "approver": "甲", "basis": "x", "acknowledgements": []}).status_code == 422
    blocked = client.post(base + "/release/export?target=卷一", json={})
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "APPROVAL_MISSING"


def test_approve_requires_every_warn_reason_then_succeeds(client, monkeypatch):
    state = {}
    _install(monkeypatch, client, state)
    base = BASE.format(wid=client.wid)
    # WARN 未逐条写理由：拒绝并列出缺的条目。
    resp = _approve(client, acknowledgements=[])
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "WARN_UNACKNOWLEDGED"
    assert resp.json()["error"]["details"]["missing"] == ["rg-1"]
    resp = _approve(client, approver="  ")
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "APPROVER_REQUIRED"

    resp = _approve(client)
    assert resp.status_code == 200, resp.text
    result = resp.json()
    approval = result["approval"]
    assert approval["valid"] and approval["approver"] == "核定人甲"
    assert "【WARN 逐条接受】" in approval["basis"] and "术语冲突 3 处 —— 理由：术语变体已逐条核对" in approval["basis"]
    assert result["report"]["ok"] is True and result["report"]["approval"]["valid"] is True
    # 批准落盘的是流水线自己的 发布批准.json，绑定合订本指纹。
    recorded = json.loads(Path(approval["approval_path"]).read_text(encoding="utf-8"))
    assert recorded["approver"] == "核定人甲" and recorded["files"][0]["sha256"] == sha256_file(
        client.scenario["batch"] / "卷一" / "卷一-英文译文-20261101.md")
    status = client.get(base + "/release/status", params={"target": "卷一"}).json()
    assert status["stale"] is False and status["approval"]["valid"] is True
    audit = client.get("/api/v1/audit", params={"category": "approve"}).json()
    approve_rows = [r for r in audit if r["action"] == "release.approve"]
    assert approve_rows and approve_rows[0]["detail"]["acknowledged"] == 1
    assert approve_rows[0]["detail"]["approver"] == "核定人甲"


def test_approval_is_a_live_projection_and_blocks_export_when_stale(client, monkeypatch):
    state = {}
    final = _install(monkeypatch, client, state)
    base = BASE.format(wid=client.wid)
    assert _approve(client).status_code == 200

    resp = client.post(base + "/release/export?target=卷一", json={})
    assert resp.status_code == 200, resp.text
    exported = resp.json()
    kinds = sorted(f["kind"] for f in exported["files"])
    assert kinds == ["delivery_manifest", "formal_docx"]
    docx = next(f for f in exported["files"] if f["kind"] == "formal_docx")
    assert docx["name"].startswith("卷一-正式交付稿-") and Path(docx["path"]).is_file()
    manifest = json.loads(Path(next(f["path"] for f in exported["files"] if f["kind"] == "delivery_manifest")).read_text(encoding="utf-8"))
    assert manifest["source"]["path"] == str(final) and manifest["approval"]["approver"] == "核定人甲"
    assert manifest["format"] == {"latin": "Times New Roman", "cjk": "宋体", "size_pt": 12, "line_spacing": 1.5}
    assert exported["verification"]["ok"] is True and exported["verification"]["paragraphs"] == 3
    audit = [r for r in client.get("/api/v1/audit", params={"category": "export"}).json()
             if r["action"] == "release.export"]
    assert audit and audit[0]["detail"]["docx_sha256"] == docx["sha256"]

    # 批准后再改一个字节：批准立即失效，正式导出返回 422。
    final.write_text(final.read_text(encoding="utf-8") + "touched\n", encoding="utf-8")
    status = client.get(base + "/release/status", params={"target": "卷一"}).json()
    assert status["stale"] is True and status["approval"]["valid"] is False
    assert any("被改动" in p for p in status["approval"]["problems"])
    resp = client.post(base + "/release/export?target=卷一", json={})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "APPROVAL_INVALID"
    # 重新批准后恢复；但存在未落稿草稿时仍不能正式导出。
    assert _approve(client).status_code == 200
    unit = base + "/units/卷一/章一"
    block = client.get(unit + "/workspace").json()["blocks"][3]
    assert client.put(unit + f"/drafts/{block['id']}", json={
        "text": block["en"] + " Changed.", "base_rev": 0,
        "base_output_version": block["output_version"]}).status_code == 200
    resp = client.post(base + "/release/export?target=卷一", json={})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "UNCOMMITTED_DRAFTS"
    # 所选文件不在批准记录内。
    assert client.post(base + "/release/export?target=卷一", json={"path": "/etc/passwd"}).status_code == 422


def test_export_is_withdrawn_when_docx_readback_mismatches(client, monkeypatch):
    state = {"verify_fail": True}
    final = _install(monkeypatch, client, state)
    base = BASE.format(wid=client.wid)
    assert _approve(client).status_code == 200
    bridge = EngineGateway.bridge

    def bad_verify(self, op, payload, *, timeout=120):
        if op == "verify_docx":
            return {"ok": False, "paragraphs": 1, "expected": 3, "problems": ["docx 中找不到正文行：The first paragraph."]}
        return bridge(self, op, payload, timeout=timeout)

    monkeypatch.setattr(EngineGateway, "bridge", bad_verify)
    resp = client.post(base + "/release/export?target=卷一", json={})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "EXPORT_VERIFY_FAILED"
    assert "找不到正文行" in resp.json()["error"]["details"]["problems"][0]
    # 反读不一致的 Word 已被撤回，不留半成品。
    assert not list(Path(client.app_settings.exports_dir).rglob("*正式交付稿*.docx"))


def test_archive_batch_rejects_approve_and_export(prod_scenario, tmp_path, monkeypatch):
    from tests.conftest import _reset_singletons, install_fake_engine, make_settings

    settings = make_settings(tmp_path, prod_scenario)
    _reset_singletons(settings)
    install_fake_engine(monkeypatch, prod_scenario, settings)
    settings.ensure_runtime_dirs()
    from server.db import get_database
    from server.services.release import ReleaseService
    from server.domain.models import ApproveRequest, ReleaseExportRequest

    get_database().initialize()
    service = ReleaseService(settings=settings)
    wid = service.targets(service.workspaces.list_workspaces()[0].id).workspace_id
    with pytest.raises(Forbidden):
        service.approve(wid, "卷一", "volume", ApproveRequest(approver="甲", basis="乙"), "t")
    with pytest.raises(Forbidden):
        service.export(wid, "卷一", "volume", ReleaseExportRequest(), "t")


def test_unknown_target_returns_404(client, monkeypatch):
    _install(monkeypatch, client, {})
    resp = client.post(BASE.format(wid=client.wid) + "/release/gate", json={"target": "卷九"})
    assert resp.status_code == 404 and resp.json()["error"]["code"] == "RELEASE_TARGET_NOT_FOUND"


def test_write_routes_closed_when_engine_readonly(client, monkeypatch):
    _install(monkeypatch, client, {})
    from server.gateway.runner import EngineStatus

    monkeypatch.setattr(EngineGateway, "doctor",
                        lambda self, **kw: EngineStatus(available=True, version="V0.3.1", expected="V0.3.2", readonly=True))
    base = BASE.format(wid=client.wid)
    assert client.post(base + "/release/approve?target=卷一", json={
        "approver": "甲", "basis": "x"}).status_code == 403
    assert client.post(base + "/release/export?target=卷一", json={}).status_code == 403
    # 只读检查不受影响。
    assert client.post(base + "/release/gate", json={"target": "卷一"}).status_code == 200
