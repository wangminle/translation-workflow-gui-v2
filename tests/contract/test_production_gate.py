"""WBS 3.8 / I-09：生产写入闸门。

默认关闭管理员开关；即便打开，也必须手输确认短语、填写理由并领取有时限的解锁。
测试批次（6-测试和对比/）不受影响；被闸门拒绝时不得改动生产批次任何字节。
"""
from __future__ import annotations

from pathlib import Path

from server.services.production_gate import CONFIRM_PHRASE, get_production_gate
from server.util import sha256_file


def _snapshot(root: Path) -> dict[str, str]:
    return {str(p): sha256_file(p) for p in sorted(root.rglob("*")) if p.is_file()}


def _commit(prod_client):
    return prod_client.post(f"/api/v1/workspaces/{prod_client.wid}/commit",
                       json={"unit_id": "卷一/章一", "basis": "闸门测试"})


def test_i09_production_write_is_locked_by_default_and_changes_nothing(prod_client):
    settings = prod_client.app_settings
    gate = get_production_gate()
    gate.lock("tester")
    settings.allow_production_write = False

    status = prod_client.get("/api/v1/production/write-status").json()
    assert status["admin_enabled"] is False and status["unlocked"] is False
    assert status["confirm_phrase"] == CONFIRM_PHRASE
    assert status["production_roots"]

    batch = Path(prod_client.scenario["batch"])
    before = _snapshot(batch)
    blocked = _commit(prod_client)
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "PRODUCTION_WRITE_LOCKED"
    assert blocked.json()["error"]["details"]["reason"] == "ADMIN_DISABLED"
    assert _snapshot(batch) == before, "闸门拒绝时生产批次不得发生任何改动"

    # 管理员开关打开但未解锁：仍然拒绝，且原因是未解锁而不是管理员关闭。
    settings.allow_production_write = True
    still_locked = _commit(prod_client)
    assert still_locked.status_code == 403
    assert still_locked.json()["error"]["details"]["reason"] == "NOT_UNLOCKED"


def test_i09_unlock_requires_phrase_and_reason_then_allows_non_production_paths(prod_client):
    gate = get_production_gate()
    settings = prod_client.app_settings
    gate.lock("tester")
    settings.allow_production_write = True

    # 短语错误、理由为空都必须 422，且保持锁定。
    wrong = prod_client.post("/api/v1/production/unlock", json={
        "confirm_phrase": "随便写", "reason": "演示", "unlock_minutes": 10})
    assert wrong.status_code == 422 and wrong.json()["error"]["code"] == "PHRASE_MISMATCH"
    no_reason = prod_client.post("/api/v1/production/unlock", json={
        "confirm_phrase": CONFIRM_PHRASE, "reason": "  ", "unlock_minutes": 10})
    assert no_reason.status_code == 422 and no_reason.json()["error"]["code"] == "REASON_REQUIRED"
    assert prod_client.get("/api/v1/production/write-status").json()["unlocked"] is False

    opened = prod_client.post("/api/v1/production/unlock", json={
        "confirm_phrase": CONFIRM_PHRASE, "reason": "本次正式落稿演练",
        "unlock_minutes": 5})
    assert opened.status_code == 200, opened.text
    body = opened.json()
    assert body["unlocked"] is True and body["unlocked_by"] == "local-reviewer"
    assert body["unlocked_until"]

    # 解锁后落稿走到预检（缺确认 => 422），说明 3.8 已放行而不是拦住一切。
    after_unlock = _commit(prod_client)
    assert after_unlock.status_code == 422
    assert after_unlock.json()["error"]["code"] == "PREFLIGHT_FAILED"

    # 审计：解锁与重新锁定都要留痕，且属于高敏「生产写入解锁」类别。
    locked = prod_client.post("/api/v1/production/lock")
    assert locked.status_code == 200 and locked.json()["unlocked"] is False
    rows = prod_client.get("/api/v1/audit", params={"category": "production"}).json()
    assert {row["action"] for row in rows} >= {"production.unlock", "production.lock"}
    assert all(row["category_label"] == "生产写入解锁" for row in rows)

    # 测试容器不在闸门范围内：直接调用守卫也不应抛错。
    test_root = next(root for root in settings.output_roots if root.name == "6-测试和对比")
    gate.ensure_allowed(test_root / "任意测试批次")
    gate.ensure_allowed(None)


def test_i09_expired_or_relocked_unlock_blocks_again(prod_client):
    gate = get_production_gate()
    settings = prod_client.app_settings
    settings.allow_production_write = True

    opened = prod_client.post("/api/v1/production/unlock", json={
        "confirm_phrase": CONFIRM_PHRASE, "reason": "短时演示", "unlock_minutes": 1})
    assert opened.status_code == 200 and opened.json()["unlocked"] is True

    # 模拟到期：不改配置文件，只让进程内解锁失效。
    gate._unlock = {**gate._unlock, "until": 0}
    status = prod_client.get("/api/v1/production/write-status").json()
    assert status["unlocked"] is False
    denied = _commit(prod_client)
    assert denied.status_code == 403
    assert denied.json()["error"]["details"]["reason"] == "NOT_UNLOCKED"


def test_i09_nested_output_root_cannot_bypass_production_gate(prod_client):
    """把 output_roots 误配成 7-成果输出/ 下的子目录，也要按生产路径拦截。"""
    gate = get_production_gate()
    settings = prod_client.app_settings
    root = next(root for root in settings.output_roots if root.name == "7-成果输出")
    original = list(settings.output_roots)
    settings.output_roots = [root / "某个批次子目录"]
    settings.allow_production_write = False
    try:
        assert gate.is_production_path(root / "某个批次子目录" / "单元")
        gate.ensure_allowed(root / "某个批次子目录" / "单元")
    except Exception as exc:  # noqa: BLE001
        from server.domain.errors import WorkbenchError

        assert isinstance(exc, WorkbenchError) and exc.code == "PRODUCTION_WRITE_LOCKED"
    else:
        raise AssertionError("嵌套 output_root 绕过了生产写入闸门")
    finally:
        settings.output_roots = original

def test_i09_release_approve_is_gated_but_formal_export_is_not(prod_client):
    """批准会写生产批次；正式 Word 导出只写 runtime/exports，不应被生产闸门误拦。"""
    gate = get_production_gate()
    settings = prod_client.app_settings
    settings.allow_production_write = True
    gate.lock("tester")
    targets = prod_client.get(f"/api/v1/workspaces/{prod_client.wid}/release/targets").json()
    assert targets["batch_kind"] == "production"
    target = targets["targets"][0]["key"]

    approve = prod_client.post(
        f"/api/v1/workspaces/{prod_client.wid}/release/approve",
        params={"target": target},
        json={"approver": "tester", "basis": "闸门测试", "acknowledgements": []})
    assert approve.status_code == 403
    assert approve.json()["error"]["code"] == "PRODUCTION_WRITE_LOCKED"

    export = prod_client.post(
        f"/api/v1/workspaces/{prod_client.wid}/release/export",
        params={"target": target}, json={"path": ""})
    assert export.status_code == 422
    assert export.json()["error"]["code"] == "APPROVAL_MISSING"
