"""pytest 基座：临时配置、脱敏双轨夹具、假引擎与写后清理。"""
from __future__ import annotations

import copy
import importlib
import json
import re
import time
from pathlib import Path

import pytest

import server.config as config
from server.config import Settings
from server.db import database
from server.domain.errors import WorkbenchError
from server.gateway import runner
from server.util import sha256_file, sha256_text
from tests.fixtures import build_scenario


def _reset_singletons(settings: Settings) -> None:
    config._settings = settings
    database._db = None
    runner._gateway = None
    from server.services import checkup, editing, exports, jobs, preflight, qc, workspaces

    workspaces._service = None
    editing._service = None
    checkup._service = None
    preflight._service = None
    exports._service = None
    jobs._service = None
    qc._qc = None
    # M4/M5 的服务单例同样绑定 settings 与扫描器，必须一起重置，否则跨用例串台。
    for module_name in ("release", "ai", "exchange", "attention", "production_gate"):
        try:
            module = importlib.import_module(f"server.services.{module_name}")
        except ModuleNotFoundError:
            continue
        for attr in ("_service", "_services", "_gate"):
            if hasattr(module, attr):
                setattr(module, attr, None)


def unlock_production_for_tests() -> None:
    """夹具批次在 7-成果输出/：默认开锁，让既有写链路用例聚焦各自断言。

    生产闸门本身由 test_invariants 的 I-09 用例显式关闭开关/重新锁定验证。
    """
    from server.services.production_gate import get_production_gate

    get_production_gate()._unlock = {
        "by": "tester", "reason": "离线夹具", "until": time.time() + 3600,
    }


def make_settings(tmp_path: Path, scenario: dict) -> Settings:
    settings = Settings(
        repo_root=tmp_path,
        pipeline_root=scenario["pipeline"],
        output_roots=[scenario["pipeline"] / "7-成果输出",
                      scenario["pipeline"] / "6-测试和对比"],
        pipeline_version="V0.3.2",
        allow_write=True,
        # 离线用例的夹具批次位于 7-成果输出/：默认打开管理员开关，
        # 闸门本身由 test_invariants 的 I-09 用例单独验证。
        allow_production_write=True,
        db_path=tmp_path / "runtime" / "workbench.db",
        exports_dir=tmp_path / "runtime" / "exports",
        backup_dir=tmp_path / "runtime" / "backups",
        logs_dir=tmp_path / "runtime" / "logs",
        audit_dir=tmp_path / "runtime" / "audit",
    )
    managed = scenario["pipeline"] / "3-基础设施" / ".venv" / "bin"
    managed.mkdir(parents=True, exist_ok=True)
    (managed / "python").touch()
    return settings


def install_fake_engine(monkeypatch, scenario: dict, settings: Settings) -> None:
    def fake_bridge(self, op: str, payload: dict, *, timeout: float = 120) -> dict:
        if op == "doctor":
            modules = {name: "ok" for name in (
                "book_config", "review_pipeline", "paragraph_alignment",
                "sentence_alignment", "translate_pipeline", "manual_revision",
            )}
            return {"version": settings.pipeline_version, "modules": modules,
                    "errors": [], "python": "3.13", "books": 1}
        if op == "books":
            return {"books": scenario["books"]}
        if op == "lease":
            return {"enabled": False, "active": False, "unit_id": "", "lease": None}
        if op == "validate_refresh":
            return {"ok": True, "problems": []}
        if op == "approval_status":
            # 与真实桥接同口径：批准记录存在且登记指纹等于当前指纹才有效。
            key = payload.get("key") or ""
            root = Path(payload.get("output_root") or "")
            approval = root / key / "发布批准.json"
            finals = sorted((root / key).glob("*-英文译文-*.md")) if (root / key).is_dir() else []
            current = {str(p): sha256_file(p) for p in finals}
            problems = [] if finals else ["未发现可交付的合订产物"]
            out = {"key": key, "approval_path": str(approval), "exists": approval.is_file(),
                   "valid": False, "approver": "", "basis": "", "date": "", "approval_sha256": "",
                   "warnings_at_approval": [], "files": [], "problems": problems,
                   "ledger_track": False,
                   "finals": [{"path": p, "role": "md", "sha256": s} for p, s in current.items()]}
            if approval.is_file():
                rec = json.loads(approval.read_text(encoding="utf-8"))
                recorded = {str(i["path"]): i["sha256"] for i in rec.get("files") or []}
                out.update(approver=rec.get("approver", ""), basis=rec.get("basis", ""),
                           date=rec.get("date", ""), approval_sha256=sha256_file(approval),
                           warnings_at_approval=rec.get("warnings_at_approval") or [],
                           files=[{"path": p, "role": "md", "sha256": recorded.get(p, ""),
                                   "current_sha256": current.get(p, ""),
                                   "ok": recorded.get(p) == current.get(p)}
                                  for p in sorted(set(recorded) | set(current))])
                if recorded != current:
                    problems.append("批准后产物被改动")
                out["valid"] = not problems
            elif not out["problems"]:
                out["problems"] = ["无人工批准记录：须人工复核后由批准人签收"]
            return out
        if op == "locate_issues":
            return {"path": payload.get("step4_path"), "paragraphs": 0, "issues": []}
        if op == "verify_docx":
            return {"ok": True, "paragraphs": 0, "expected": 0, "problems": []}
        if op == "delivery_commit":
            raise WorkbenchError("夹具书目未启用台账", code="ENGINE_BRIDGE_FAILED", status_code=502)
        if op == "glossary":
            return {"pairs": [
                {"cn": "章一", "en": "Chapter One", "options": ["Chapter One"],
                 "suspect_spelling": False},
                {"cn": "观点", "en": "viewpoint", "options": ["viewpoint"],
                 "suspect_spelling": False},
            ]}
        if op == "assemble":
            candidate = payload.get("candidate") or ""
            data = scenario["workspaces"].get(candidate)
            if data is None:
                raise WorkbenchError(f"夹具无候选 {candidate}", code="ENGINE_BRIDGE_FAILED",
                                     status_code=502)
            data = copy.deepcopy(data)
            # 与真实桥接一致：每次装配都从磁盘重读 Step4 与证书，
            # 保证落稿后的正文/人工核定态可被重新打开验证（I-14）。
            step4 = Path(data["unit"]["step4_path"])
            if step4.exists():
                raw = step4.read_text(encoding="utf-8")
                body = raw.split("\n---\n", 1)[0]
                parts = [p.strip() for p in body.split("\n\n") if p.strip()]
                data["blocks"][0]["en"] = parts[0].lstrip("#").strip()
                for block, part in zip(data["blocks"][1:], parts[1:]):
                    block["en"] = part
            cert = Path(str(step4) + ".alignment.json")
            if cert.exists():
                cert_obj = json.loads(cert.read_text(encoding="utf-8"))
                data["unit"]["human_review"] = bool(cert_obj.get("human_review"))
                data["unit"]["step4_sha256"] = cert_obj.get("file_sha256", "")
                data["unit"]["cert_sha256"] = sha256_text(cert.read_text(encoding="utf-8"))
            return data
        if op == "text":
            action = payload.get("action")
            text = payload.get("text") or ""
            if action == "split_cn" or action == "split_en":
                import re as _re

                stripped = (text or "").strip()
                if not stripped:
                    return {"sentences": []}
                # 仅用于夹具：按句末标点切分，不处理英文缩写；真实桥接使用流水线切句器
                return {"sentences": [s for s in _re.split(r"(?<=[.!?…])\s+", stripped) if s]}
            if action == "normalize":
                return {"text": text, "balanced": text}
            if action == "strip_u":
                plain, spans = re.subn(r"</?u>", "", text)
                return {"text": plain, "spans": []}
            if action == "diff_spans":
                return {"spans": []}
            if action == "diff_underline":
                return {"text": payload.get("new", "")}
            return {}
        raise WorkbenchError(f"未知 op {op}", code="ENGINE_BRIDGE_FAILED", status_code=502)

    monkeypatch.setattr(runner.EngineGateway, "bridge", fake_bridge)


@pytest.fixture
def scenario(tmp_path: Path) -> dict:
    return build_scenario(tmp_path / "pipeline", with_candidates=True)


@pytest.fixture
def prod_scenario(tmp_path: Path) -> dict:
    return build_scenario(tmp_path / "pipeline-prod", with_candidates=False,
                          with_sha_sums=True)


@pytest.fixture
def writable_prod_scenario(tmp_path: Path) -> dict:
    """7-成果输出/ 下未归档的正式批次（闸门用例专用）。"""
    return build_scenario(tmp_path / "pipeline-prod-writable", with_candidates=False,
                          with_sha_sums=False)


@pytest.fixture
def services_env(scenario, tmp_path, monkeypatch):
    settings = make_settings(tmp_path, scenario)
    _reset_singletons(settings)
    install_fake_engine(monkeypatch, scenario, settings)
    settings.ensure_runtime_dirs()
    database.get_database().initialize()
    unlock_production_for_tests()
    from server.db import Repository, get_database
    from server.services.checkup import get_checkup_service
    from server.services.editing import get_editing_service
    from server.services.preflight import get_preflight_service
    from server.services.workspaces import get_workspace_service

    env = {
        "settings": settings, "scenario": scenario,
        "repo": Repository(get_database()),
        "workspaces": get_workspace_service(),
        "editing": get_editing_service(),
        "checkup": get_checkup_service(),
        "preflight": get_preflight_service(),
    }
    yield env
    _reset_singletons(settings)


@pytest.fixture
def client(scenario, tmp_path, monkeypatch):
    settings = make_settings(tmp_path, scenario)
    _reset_singletons(settings)
    install_fake_engine(monkeypatch, scenario, settings)
    unlock_production_for_tests()
    from fastapi.testclient import TestClient
    from server.app import create_app

    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as test_client:
        test_client.app_settings = settings  # type: ignore[attr-defined]
        test_client.scenario = scenario  # type: ignore[attr-defined]
        test_client.wid = test_client.get("/api/v1/workspaces").json()[0]["id"]  # type: ignore[attr-defined]
        yield test_client
    _reset_singletons(settings)


@pytest.fixture
def prod_client(writable_prod_scenario, tmp_path, monkeypatch):
    """正式批次客户端：工作区位于 7-成果输出/，用于验证生产写入闸门。"""
    scenario = writable_prod_scenario
    settings = make_settings(tmp_path, scenario)
    _reset_singletons(settings)
    install_fake_engine(monkeypatch, scenario, settings)
    unlock_production_for_tests()
    from fastapi.testclient import TestClient
    from server.app import create_app

    app = create_app()
    with TestClient(app, raise_server_exceptions=False) as test_client:
        test_client.app_settings = settings  # type: ignore[attr-defined]
        test_client.scenario = scenario  # type: ignore[attr-defined]
        test_client.wid = test_client.get("/api/v1/workspaces").json()[0]["id"]  # type: ignore[attr-defined]
        yield test_client
    _reset_singletons(settings)
