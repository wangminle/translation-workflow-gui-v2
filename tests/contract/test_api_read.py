import json


def test_workspaces_and_detail(client):
    resp = client.get("/api/v1/workspaces")
    assert resp.status_code == 200
    items = resp.json()
    assert len(items) == 1
    item = items[0]
    assert item["book_name"] == "测试书"
    assert item["unit_count"] == 1
    detail = client.get(f"/api/v1/workspaces/{client.wid}").json()
    assert detail["units"][0]["unit_id"] == "卷一/章一"
    assert detail["volumes"] == ["卷一"]


def test_unit_workspace_shape(client):
    resp = client.get(f"/api/v1/workspaces/{client.wid}/units/卷一/章一/workspace")
    assert resp.status_code == 200
    unit = resp.json()
    assert unit["track"] == "ledger"
    assert len(unit["blocks"]) == 4
    assert unit["stats"]["total"] == 4
    assert unit["contract"][0]["ok"] is True
    block = unit["blocks"][2]
    assert block["opinions"][0]["apply_result"] == "guard_rejected"
    assert block["groups"][0]["ratio"] == "1:1"


def test_checkup_categories(client):
    resp = client.get(f"/api/v1/workspaces/{client.wid}/checkup",
                      params={"unit_ids": "卷一/章一"})
    assert resp.status_code == 200
    report = resp.json()
    assert report["summary"]["total"] > 0
    assert {item["category"] for item in report["items"]} >= {"evidence", "norms"}
    assert any(item["code"] == "GUARD_REJECTED" for item in report["items"])


def test_search_and_glossary(client):
    hits = client.get(f"/api/v1/workspaces/{client.wid}/search",
                      params={"q": "paragraph"}).json()
    assert hits["total"] >= 1
    assert hits["hits"][0]["block_id"].startswith("U01-P")
    glossary = client.get(f"/api/v1/workspaces/{client.wid}/glossary").json()
    assert glossary and glossary[0]["term"] == "章一"


def test_position_roundtrip(client):
    resp = client.post(f"/api/v1/workspaces/{client.wid}/position",
                       json={"unit_id": "卷一/章一", "block_id": "U01-P0003",
                             "unit_name": "章一"})
    assert resp.status_code == 200
    detail = client.get(f"/api/v1/workspaces/{client.wid}").json()
    assert detail["last_position"]["block_id"] == "U01-P0003"


def test_workspace_list_respects_engine_readonly(client, monkeypatch):
    from server.gateway.runner import EngineGateway, EngineStatus

    monkeypatch.setattr(
        EngineGateway, "doctor",
        lambda self, **kwargs: EngineStatus(
            available=True, version="V0.3.2", expected="V0.3.2", readonly=True,
        ),
    )
    resp = client.get("/api/v1/workspaces")
    assert resp.status_code == 200
    assert resp.json()[0]["readonly"] is True


def test_spa_never_serves_files_outside_dist(client):
    resp = client.get("/..%2F..%2F..%2FREADME.md")
    assert resp.status_code == 404


def test_origin_pdf_range(client):
    resp = client.get(f"/api/v1/workspaces/{client.wid}/origin-pdf",
                      headers={"Range": "bytes=0-3"})
    assert resp.status_code == 206
    assert resp.content == b"%PDF"
    assert resp.headers["content-range"].startswith("bytes 0-3/")
    assert resp.headers["accept-ranges"] == "bytes"


def test_audit_after_register(client):
    resp = client.post("/api/v1/workspaces", json={"path": str(client.scenario["batch"])})
    assert resp.status_code == 200
    rows = client.get("/api/v1/audit", params={"action": "workspace.register"}).json()
    assert rows and rows[0]["detail"]["path"].endswith("20261101-测试书-测试")
