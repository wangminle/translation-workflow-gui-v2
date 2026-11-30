"""WBS 3.11 / 5.5：本机注意力埋点、体检卡聚合与关闭开关后的零事件。

埋点只写工作台自己的库与 runtime/logs/metrics.jsonl，不触碰批次、不含正文与密钥。
"""
from __future__ import annotations

import json
from pathlib import Path

METRIC_KEYS = {
    "space.ratio", "confirm.keystrokes", "scroll.unexpected", "state.unexplained",
    "modal.nonconflict", "resume.clicks", "throughput.blocks_per_hour", "qc.dismiss_rate",
}


def _log(client) -> Path:
    return Path(client.app_settings.logs_dir) / "metrics.jsonl"


def _post(client, metric, value=1.0, context=None):
    resp = client.post("/api/v1/attention/events",
                       json={"metric": metric, "value": value, "context": context or {}})
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_eight_metrics_are_aggregated_and_mirrored_to_local_jsonl(client):
    _post(client, "space.ratio", 79)
    _post(client, "confirm.keystrokes", 1)
    _post(client, "confirm.keystrokes", 3)
    _post(client, "resume.clicks", 1)

    report = client.get("/api/v1/attention/report", params={"since": "2000-01-01"}).json()
    assert report["enabled"] is True
    rows = {row["metric"]: row for row in report["metrics"]}
    assert set(rows) == METRIC_KEYS
    assert rows["confirm.keystrokes"]["n"] == 2 and rows["confirm.keystrokes"]["avg"] == 2
    assert rows["confirm.keystrokes"]["peak"] == 3
    assert rows["space.ratio"]["value"] == 79
    # 服务端派生项始终出现在卡上，而不是靠前端猜测。
    assert report["card"]["state.unexplained"] == 0
    assert report["card"]["throughput.blocks_per_hour"] is not None
    assert rows["state.unexplained"]["source"] == "derived"

    lines = _log(client).read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 4
    first = json.loads(lines[0])
    assert first["metric"] == "space.ratio" and first["value"] == 79


def test_metric_context_drops_body_and_redacts_secrets(client):
    _post(client, "qc.dismiss_rate", 25, {
        "text": "整段英文正文不应落盘", "cn": "中文源文", "api_key": "sk-ant-secret-value",
        "rule": "Q007", "note": "保留理由",
    })
    raw = _log(client).read_text(encoding="utf-8")
    assert "整段英文正文" not in raw and "中文源文" not in raw
    assert "sk-ant-secret-value" not in raw
    payload = json.loads(raw.strip().splitlines()[0])
    assert payload["context"] == {"rule": "Q007", "note": "保留理由", "api_key": "[已脱敏]"}


def test_disabled_switch_produces_zero_events(client):
    client.app_settings.metrics_enabled = False
    result = _post(client, "confirm.keystrokes", 1)
    assert result == {"id": 0, "accepted": False, "enabled": False}
    report = client.get("/api/v1/attention/report").json()
    assert report["enabled"] is False
    assert all(row["n"] == 0 for row in report["metrics"])
    assert not _log(client).exists() or _log(client).read_text(encoding="utf-8").strip() == ""


def test_since_is_normalized_to_local_timezone():
    from server.services.attention import _since

    assert _since("2026-11-23T00:00:00Z").endswith("+08:00")
    assert _since("2026-11-23").startswith("2026-11-23T00:00:00+08:00")


def test_unknown_metric_and_bad_since_are_rejected(client):
    bad_metric = client.post("/api/v1/attention/events", json={"metric": "not.a.metric", "value": 1})
    assert bad_metric.status_code == 422 and bad_metric.json()["error"]["code"] == "METRIC_UNKNOWN"
    bad_since = client.get("/api/v1/attention/report", params={"since": "上周"})
    assert bad_since.status_code == 422 and bad_since.json()["error"]["code"] == "INVALID_SINCE"
    huge = client.post("/api/v1/attention/events", json={
        "metric": "space.ratio", "value": 1, "context": {"note": "x" * 4000}})
    assert huge.status_code == 422 and huge.json()["error"]["code"] == "METRIC_CONTEXT_TOO_LARGE"


def test_throughput_and_unexplained_invalidation_are_derived_from_confirmations(services_env):
    env = services_env
    repo, wid, unit = env["repo"], "w-attn", "卷一/章一"
    repo.add_confirmation(wid=wid, unit_id=unit, block_id="P0001", kind="single",
                          fingerprint="f1", actor="tester", group_id=None)
    repo.add_confirmation(wid=wid, unit_id=unit, block_id="P0002", kind="single",
                          fingerprint="f2", actor="tester", group_id=None)
    repo.invalidate_confirmation(wid, unit, "P0002", "")

    from server.services.attention import get_attention_service

    report = get_attention_service().report("2000-01-01")
    card = report.card
    assert card["state.unexplained"] == 1
    assert card["throughput.blocks_per_hour"] is not None and card["throughput.blocks_per_hour"] >= 0
