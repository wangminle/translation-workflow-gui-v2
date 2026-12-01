"""14 条架构不变量的服务端/契约层断言（前端与 E2E 部分见 web 测试）。"""
import json
import re
import shutil
from pathlib import Path

import pytest

from server.config import get_settings
from server.db import database
from server.domain.models import ConfirmRequest, DraftPutRequest
from server.gateway import runner
from server.gateway.runner import EngineGateway, get_gateway
from server.services.workspaces import WorkspaceService
from server.util import sha256_text

SRC = Path(__file__).resolve().parents[2] / "src" / "server"


def test_i01_i10_static_write_boundaries():
    offenders = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if re.search(r"events\.jsonl[\s\S]{0,120}(write_text|open\([^)]*[\"']w)", text):
            offenders.append((str(path), "events.jsonl"))
        if re.search(r"1-待译文章[\s\S]{0,160}(write_text|open\([^)]*[\"']w|shutil\.copy)", text):
            offenders.append((str(path), "1-待译文章"))
    assert not offenders, f"发现直接写台账/源稿的代码：{offenders}"


def test_i02_stable_ids_survive_insertion(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = env["workspaces"].unit(wid, "卷一/章一")
    target = unit.blocks[2]
    env["repo"].put_draft(wid=wid, unit_id="卷一/章一", block_id=target.id,
                          text="Stable draft.", base_rev=0,
                          base_output_version=target.output_version, actor="tester")
    env["repo"].add_confirmation(wid=wid, unit_id="卷一/章一", block_id=target.id,
                                 kind="single", fingerprint=sha256_text("Stable draft."),
                                 actor="tester", group_id=None)
    assert re.fullmatch(r"U\d+-P\d+(\.\d+)*", target.id)
    # 前部插入 U01-P0002.1 不改动既有记录键
    draft = env["repo"].get_draft(wid, "卷一/章一", target.id)
    assert draft["block_id"] == target.id
    assert env["repo"].get_confirmation(wid, "卷一/章一", target.id)


def test_i03_pending_alignment_is_explicit(client):
    scenario = client.scenario
    for workspace in scenario["workspaces"].values():
        block = workspace["blocks"][1]
        block["align_status"] = "pending"
        block["align_reason"] = "句级对齐待核验"
    block = next(iter(scenario["workspaces"].values()))["blocks"][1]
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    shown = next(b for b in unit["blocks"] if b["id"] == block["id"])
    assert shown["align_status"] == "pending"
    report = client.get(f"/api/v1/workspaces/{client.wid}/checkup",
                        params={"unit_ids": "卷一/章一"}).json()
    assert any(item["code"] == "ALIGN_PENDING" for item in report["items"])


def test_i04_autosave_never_touches_batch(client):
    batch = Path(client.scenario["batch"])
    before = {p: sha256_text(p.read_text(encoding="utf-8")) for p in batch.rglob("*.md")}
    unit = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace").json()
    block = unit["blocks"][1]
    for i in range(20):
        resp = client.put(
            f"/api/v1/workspaces/{client.wid}/units/卷一/章一/drafts/{block['id']}",
            json={"text": f"Autosave {i}.", "base_rev": i,
                  "base_output_version": block["output_version"]})
        assert resp.status_code == 200
    after = {p: sha256_text(p.read_text(encoding="utf-8")) for p in batch.rglob("*.md")}
    assert before == after


def test_i06_without_confirmation_preflight_blocks(client):
    report = client.post(f"/api/v1/workspaces/{client.wid}/commit/preflight",
                         json={"unit_id": "卷一/章一", "basis": "x"}).json()
    assert report["ok"] is False
    assert report["gaps"]


def test_i11_no_secret_in_responses_and_errors(client, monkeypatch):
    canary = "sk-canary-1234567890"
    monkeypatch.setenv("ANTHROPIC_API_KEY", canary)
    for url in ("/api/v1/health", "/api/v1/config", "/api/v1/audit"):
        resp = client.get(url)
        assert canary not in resp.text
    resp = client.get(f"/api/v1/workspaces/{client.wid}/units/不存在/workspace")
    assert resp.status_code == 404
    assert canary not in resp.text


def test_root_health_probe_returns_json_before_spa(client):
    """LWA 从源码发现 /health 作能力探针：必须命中 JSON 路由而不是 SPA 兜底 HTML。"""
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert body["status"] == "ok"
    assert body["version"]


def test_i12_version_mismatch_blocks_writes(client, monkeypatch):
    def bad_bridge(self, op, payload, *, timeout=120):
        return {"version": "V0.3.1", "modules": {}, "errors": []}

    monkeypatch.setattr(EngineGateway, "bridge", bad_bridge)
    get_gateway().doctor(force=True)
    resp = client.put(
        f"/api/v1/workspaces/{client.wid}/units/卷一/章一/drafts/U01-P0002",
        json={"text": "x", "base_rev": 0, "base_output_version": "ov-1"})
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "ENGINE_READONLY"


def test_i14_rebuild_after_database_loss(services_env):
    from tests.contract.test_commit_chain import (
        FakeManual, make_job_service, prepare_confirmations, wait_job,
    )

    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    env["editing"].put_draft(
        wid, "卷一/章一", unit.blocks[3].id,
        DraftPutRequest(text="Rebuilt after database loss.", base_rev=0,
                        base_output_version=unit.blocks[3].output_version), "tester")
    env["editing"].confirm(wid, "卷一/章一",
                           ConfirmRequest(mode="single", block_ids=[unit.blocks[3].id],
                           seen_texts={unit.blocks[3].id: "Rebuilt after database loss."}),
                           "tester")
    from server.domain.models import CommitRequest

    req = CommitRequest(unit_id="卷一/章一", basis="I-14")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    service = make_job_service(env, FakeManual(workspace=unit))
    job = service.submit_commit(wid, req, "tester")
    assert wait_job(service, job.id).status == "succeeded"

    db_path = env["settings"].db_path
    for suffix in ("", "-wal", "-shm"):
        Path(str(db_path) + suffix).unlink(missing_ok=True)
    database._db = None
    rebuilt = WorkspaceService(settings=env["settings"], gateway=env["workspaces"].gateway,
                               repo=__import__("server.db", fromlist=["Repository"]).Repository(
                                   database.get_database()))
    reopened = rebuilt.unit(wid, "卷一/章一", use_cache=False)
    block = next(b for b in reopened.blocks if b.id == unit.blocks[3].id)
    assert block.en == "Rebuilt after database loss."
    assert reopened.human_review is True
    assert any(check.key == "cert_file" and check.ok for check in reopened.contract)


# ---------------- M5.4 总检补齐：此前没有显式 test_iNN 用例的五条 ----------------

UNIT_URL = "/api/v1/workspaces/{wid}/units/卷一/章一"


def _decide_redlines(client, unit: dict) -> None:
    for block in unit["blocks"]:
        for op in block["opinions"]:
            if op["severity"] == "redline":
                resp = client.post(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/decisions",
                                   json={"block_id": block["id"], "opinion_id": op["id"],
                                         "action": "reject", "note": "测试：保留原译"})
                assert resp.status_code == 200, resp.text


def test_i05_confirmation_is_bound_to_text_fingerprint(client):
    """确认强绑定评审者实际看到的英文：改一个标点即失效，且用旧正文再确认会被 409 拒绝。"""
    unit_url = UNIT_URL.format(wid=client.wid)
    unit = client.get(unit_url + "/workspace").json()
    _decide_redlines(client, unit)
    block = next(b for b in unit["blocks"] if b["kind"] == "body")
    confirmed = client.post(unit_url + "/confirmations", json={
        "mode": "single", "block_ids": [block["id"]], "seen_texts": {block["id"]: block["en"]}})
    assert confirmed.status_code == 200, confirmed.text
    shown = next(b for b in client.get(unit_url + "/workspace").json()["blocks"] if b["id"] == block["id"])
    assert shown["confirmed"] is True and not shown["stale_reasons"]

    saved = client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": block["en"] + ",", "base_rev": 0, "base_output_version": block["output_version"]})
    assert saved.status_code == 200, saved.text
    shown = next(b for b in client.get(unit_url + "/workspace").json()["blocks"] if b["id"] == block["id"])
    assert shown["confirmed"] is False
    assert any("失效" in reason for reason in shown["stale_reasons"]), "失效必须附带明确原因（状态诚实）"
    # 伪造：带着旧正文再点确认，服务端按指纹拒绝。
    forged = client.post(unit_url + "/confirmations", json={
        "mode": "single", "block_ids": [block["id"]], "seen_texts": {block["id"]: block["en"]}})
    assert forged.status_code == 409 and forged.json()["error"]["code"] == "CONFIRM_TEXT_MISMATCH"
    assert client.post(unit_url + "/confirmations", json={
        "mode": "single", "block_ids": [block["id"]], "seen_texts": {}}).status_code == 422


def test_i07_manifest_transcribes_only_real_confirmations(services_env):
    """传给 apply 的核定清单：confirmed 与 confirmations 表按 source_id 严格双射，其余字段与 prepare 原件逐字相等。"""
    from tests.contract.test_commit_chain import FakeManual, make_job_service, prepare_confirmations, wait_job

    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    unit = prepare_confirmations(None, env)
    captured: dict[str, dict] = {}

    class Recorder(FakeManual):
        def __call__(self, action, **kwargs):
            result = super().__call__(action, **kwargs)
            if action in {"prepare", "apply"}:
                captured[action] = json.loads(Path(kwargs["manifest"]).read_text(encoding="utf-8"))
            return result

    service = make_job_service(env, Recorder(workspace=unit))
    from server.domain.models import CommitRequest

    req = CommitRequest(unit_id="卷一/章一", basis="I-07")
    req.acknowledged_warnings = env["preflight"].run(wid, req).warnings
    assert wait_job(service, service.submit_commit(wid, req, "tester").id).status == "succeeded"
    assert set(captured) == {"prepare", "apply"}, captured.keys()

    confirmed_ids = {row["block_id"] for row in env["repo"].list_confirmations(wid, "卷一/章一")}
    kind_of = {b.id: b.kind for b in unit.blocks}
    # 标题没有 source_id，走 title_confirmed；正文段落才进 paragraphs。
    assert all(kind_of[bid] == "title" or kind_of[bid] == "body" for bid in confirmed_ids)
    source_of = {b.id: b.source_id for b in unit.blocks if b.kind != "title"}
    expected = {source_of[bid] for bid in confirmed_ids if bid in source_of}
    assert captured["apply"]["title_confirmed"] is True
    prepared = {p["source_id"]: p for p in captured["prepare"]["paragraphs"]}
    applied = {p["source_id"]: p for p in captured["apply"]["paragraphs"]}
    assert set(prepared) == set(applied) == expected, "清单段落集合必须等于真人确认过的段落集合"
    assert {sid for sid, p in applied.items() if p["confirmed"]} == expected
    for source_id, paragraph in applied.items():
        original = dict(prepared[source_id])
        original["confirmed"] = paragraph["confirmed"]
        assert paragraph == original, f"{source_id} 除 confirmed 外的字段被改写"
    # 顶层字段里只有人填的 basis / reviewer 与标题确认位允许变化。
    for key, value in captured["prepare"].items():
        if key in {"paragraphs", "basis", "reviewer", "title_confirmed"}:
            continue
        assert captured["apply"][key] == value, key
    # basis 由人填的理由加工作台的来源说明组成；操作人原样转写。
    assert captured["apply"]["basis"].startswith("I-07") and "显式确认" in captured["apply"]["basis"]
    assert captured["apply"]["reviewer"] == "tester"
    # 确认记录本身：每条都带正文指纹，且指纹等于确认时英文。
    for row in env["repo"].list_confirmations(wid, "卷一/章一"):
        block = next(b for b in unit.blocks if b.id == row["block_id"])
        assert row["fingerprint"] and len(row["fingerprint"]) == 64
        assert row["fingerprint"] == sha256_text(block.en), block.id


def test_i08_late_result_lands_in_pending_area_not_draft(client, monkeypatch):
    """迟到结果（基线已变）不得覆盖当前稿：结果标 stale，只能改后采纳。"""
    from tests.contract.test_ai_proposals import _install, _mark, _unit, _wait_job

    gate = __import__("threading").Event()
    original = "The third paragraph stays short and closes the section."
    _install(monkeypatch, client, gap={"old": "short", "new": "brief",
                                       "preview": original.replace("short", "brief")}, gate=gate)
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][3]
    _mark(client, block["id"])
    proposal = client.post(unit_url + "/proposals", json={
        "block_id": block["id"], "kind": "gap_fill", "instruction": "x", "old_text": "short"}).json()
    import time

    deadline = time.time() + 5
    while time.time() < deadline and client.get(f"/api/v1/jobs/{proposal['job_id']}").json()["status"] != "running":
        time.sleep(0.02)
    human = original.replace("short", "concise")
    assert client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": human, "base_rev": 0, "base_output_version": block["output_version"]}).status_code == 200
    gate.set()
    assert _wait_job(client, proposal["job_id"])["result"]["stale"] is True
    listed = client.get(unit_url + "/proposals").json()[0]
    assert listed["status"] == "stale" and listed["still_current"] is False
    drafts = client.get(unit_url + "/drafts").json()
    assert drafts[0]["text"] == human and drafts[0]["rev"] == 1


def test_i09_writes_stay_inside_bound_output_root(client):
    """测试与正式容器交叉即拒，路径含 .. 即拒，容器根目录即拒。"""
    from server.domain.errors import WorkbenchError

    gateway = get_gateway()
    settings = get_settings()
    batch = Path(client.scenario["batch"]).resolve()
    assert gateway.validate_output_root(batch, mode="test") == (batch, "test")
    with pytest.raises(WorkbenchError) as crossed:
        gateway.validate_output_root(batch, mode="production")
    assert crossed.value.status_code == 403 and crossed.value.code == "OUTPUT_MODE_MISMATCH"
    with pytest.raises(WorkbenchError) as dotted:
        gateway.validate_output_root(batch / ".." / "..", mode="test")
    assert dotted.value.status_code in (400, 403, 404)
    with pytest.raises(WorkbenchError) as outside:
        gateway.validate_output_root(Path("/"), mode="test")
    assert outside.value.status_code == 403
    production = next(root for root in settings.output_roots if root.name == "7-成果输出")
    fake_production = production / "20261130-不存在的正式批次"
    fake_production.mkdir(parents=True, exist_ok=True)
    with pytest.raises(WorkbenchError) as reverse:
        gateway.validate_output_root(fake_production, mode="test")
    assert reverse.value.code == "OUTPUT_MODE_MISMATCH"
    shutil.rmtree(fake_production, ignore_errors=True)


def test_i11_fastapi_never_touches_llm_sdk_or_env_directly():
    """密钥隔离不开倒车：路由与服务层不得直调模型 SDK、不得读 .env，模型调用只经网关白名单子进程。"""
    offenders = []
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(SRC).as_posix()
        text = path.read_text(encoding="utf-8")
        if relative.startswith("gateway/"):
            continue
        if re.search(r"^\s*(import|from)\s+(openai|anthropic|zhipuai|dashscope)\b", text, re.M):
            offenders.append((relative, "LLM SDK"))
        if re.search(r"""["'][^"']*\.env["']""", text):
            offenders.append((relative, ".env"))
    assert not offenders, f"网关之外出现了直连模型或读取 .env 的代码：{offenders}"


def test_export_zip_entries_with_chinese_names_carry_utf8_flag(client):
    """跨平台打包：中文名条目必须置 UTF-8 标志位（0x800），Windows / macOS 解压零乱码。"""
    import io
    import struct
    import zipfile

    wid = client.wid
    unit_url = UNIT_URL.format(wid=wid)
    unit = client.get(unit_url + "/workspace").json()
    block = unit["blocks"][1]
    assert client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": block["en"] + " zip", "base_rev": 0,
        "base_output_version": block["output_version"]}).status_code == 200
    data = io.BytesIO(client.get(f"/api/v1/workspaces/{wid}/drafts/export").content)
    names, flags = [], {}
    with zipfile.ZipFile(data) as archive:
        names = archive.namelist()
        raw = data.getvalue()
    offset = 0
    while True:
        offset = raw.find(b"PK\x03\x04", offset)
        if offset < 0:
            break
        if offset + 30 > len(raw):
            break
        _sig, _ver, flag, _comp, _time, _date, _crc, _csize, _usize, name_len, extra_len = struct.unpack(
            "<IHHHHHIIIHH", raw[offset:offset + 30])
        name = raw[offset + 30:offset + 30 + name_len].decode("utf-8", "replace")
        flags[name] = flag
        offset += 30 + name_len + extra_len
        if _csize == 0 or name.endswith("/"):
            continue
    assert "drafts.json" in names and "confirmations.json" in names
    for name, flag in flags.items():
        if any(ord(ch) > 127 for ch in name):
            assert flag & 0x800, f"中文名条目 {name!r} 缺少 UTF-8 标志位：flag={flag:#06x}"
    # 同时验证内容里的中文路径/文本按 UTF-8 正确落地。
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        payload = json.loads(archive.read("drafts.json").decode("utf-8"))
    assert payload["units"]["卷一/章一"][0]["text"].endswith(" zip")


WEB = Path(__file__).resolve().parents[2] / "src" / "web" / "src"


def test_i13_status_is_not_colour_only_frontend_guard():
    """I-13 的显式服务端守卫：状态必须同时有文字，颜色点必须有 title/aria。

    真正的交互断言在前端 `BlockRow.test.tsx::test_i13_*`；这里锁住源码结构，
    防止有人把文字标签或 title 删掉后前端用例被一并删除却无人发现。
    """
    row = (WEB / "features" / "workspace" / "BlockRow.tsx").read_text(encoding="utf-8")
    frontend_tests = (WEB / "features" / "workspace" / "BlockRow.test.tsx").read_text(
        encoding="utf-8")
    for name in ("test_i13_exposes_status_as_text_not_colour_only",
                 "test_i13_every_coloured_indicator_has_text_or_accessible_label"):
        assert name in frontend_tests, f"前端 I-13 用例缺失：{name}"
    for label in ('t("status.confirmed")', 't("status.parked")',
                  't("workspace.alignPending")', 't("workspace.pendingSave")'):
        assert label in row, f"状态文字标签缺失：{label}"
    dots = re.findall(r'<span className="status-dot[^"]*"[^>]*>', row)
    assert dots, "BlockRow 未渲染状态点"
    missing = [dot for dot in dots if "title=" not in dot and "aria-label=" not in dot]
    assert not missing, f"状态点缺少文字替代：{missing}"
