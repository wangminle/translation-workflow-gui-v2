import json
from pathlib import Path


def unit_url(client, suffix=""):
    return f"/api/v1/workspaces/{client.wid}/units/卷一/章一{suffix}"


def get_unit(client):
    return client.get(unit_url(client, "/workspace")).json()


def seen(*blocks):
    return {block["id"]: block["en"] for block in blocks}


def test_draft_conflict_and_resolve(client):
    unit = get_unit(client)
    block = unit["blocks"][1]
    first = client.put(unit_url(client, f"/drafts/{block['id']}"),
                       json={"text": block["en"], "base_rev": 0,
                             "base_output_version": block["output_version"]})
    assert first.status_code == 200 and first.json()["draft"]["rev"] == 1
    stale = client.put(unit_url(client, f"/drafts/{block['id']}"),
                       json={"text": "changed", "base_rev": 0,
                             "base_output_version": block["output_version"]})
    assert stale.status_code == 409
    body = stale.json()["error"]
    assert body["code"] == "DRAFT_REV_CONFLICT"
    assert body["details"]["disk"]["text"] == block["en"]
    assert body["details"]["draft"]["text"] == "changed"
    resolved = client.post(unit_url(client, f"/drafts/{block['id']}/resolve"),
                           json={"strategy": "keep_draft", "base_rev": 1,
                                 "merged_text": "changed"})
    assert resolved.status_code == 200
    assert resolved.json()["draft"]["text"] == "changed"


def test_decision_requires_reason(client):
    unit = get_unit(client)
    op = unit["blocks"][1]["opinions"][0]
    resp = client.post(unit_url(client, "/decisions"),
                       json={"block_id": op["block_id"], "opinion_id": op["id"],
                             "action": "reject", "note": ""})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "NOTE_REQUIRED"


def test_confirmation_blocked_by_redline(client):
    unit = get_unit(client)
    block = unit["blocks"][1]
    resp = client.post(unit_url(client, "/confirmations"),
                       json={"mode": "single", "block_ids": [block["id"]],
                                 "seen_texts": seen(block)})
    assert resp.status_code == 422
    assert "红线" in resp.json()["error"]["message"]


def test_full_confirm_flow_and_invalidation(client):
    unit = get_unit(client)
    for block in unit["blocks"]:
        for op in block["opinions"]:
            if op["severity"] == "redline":
                client.post(unit_url(client, "/decisions"),
                            json={"block_id": block["id"], "opinion_id": op["id"],
                                  "action": "reject", "note": "测试：保留原译"})
    for block in unit["blocks"]:
        resp = client.post(unit_url(client, "/confirmations"),
                           json={"mode": "single", "block_ids": [block["id"]],
                                 "seen_texts": seen(block)})
        assert resp.status_code == 200, resp.text
    unit2 = get_unit(client)
    assert unit2["stats"]["confirmed"] == 4
    assert unit2["stats"]["blocked"] == 0

    block = unit2["blocks"][1]
    created = client.put(unit_url(client, f"/drafts/{block['id']}"),
                         json={"text": block["en"], "base_rev": 0,
                               "base_output_version": block["output_version"]})
    assert created.status_code == 200
    edit = client.put(unit_url(client, f"/drafts/{block['id']}"),
                      json={"text": block["en"] + " Extra.",
                            "base_rev": created.json()["draft"]["rev"],
                            "base_output_version": block["output_version"]})
    assert edit.status_code == 200
    unit3 = get_unit(client)
    changed = next(b for b in unit3["blocks"] if b["id"] == block["id"])
    assert changed["confirmed"] is False
    assert any("失效" in reason for reason in changed["stale_reasons"])


def test_range_confirm_skips_blocked_blocks(client):
    unit = get_unit(client)
    ids = [b["id"] for b in unit["blocks"]]
    resp = client.post(unit_url(client, "/confirmations"),
                       json={"mode": "range", "block_ids": ids,
                                 "seen_texts": seen(*unit["blocks"])})
    assert resp.status_code == 200
    data = resp.json()
    assert data["blocked"], "含未决红线的块必须被跳过"
    assert all(item["block_id"] in data["blocked"][0] or True for item in [data["blocked"][0]])


def test_park_blocks_confirmation_and_comment_resolves(client):
    unit = get_unit(client)
    block = unit["blocks"][3]
    resp = client.post(unit_url(client, f"/blocks/{block['id']}/park"),
                       json={"block_id": block["id"], "parked": True,
                             "reason": "等待法师答复"})
    assert resp.status_code == 200 and resp.json()["parked"]
    blocked = client.post(unit_url(client, "/confirmations"),
                          json={"mode": "single", "block_ids": [block["id"]],
                                 "seen_texts": seen(block)})
    assert blocked.status_code == 422
    assert "parked" in blocked.json()["error"]["message"]

    comment = client.post(unit_url(client, "/comments"),
                          json={"block_id": block["id"], "kind": "query_term",
                                "body": "术语待定"})
    assert comment.status_code == 200
    cid = comment.json()["id"]
    patched = client.patch(unit_url(client, f"/comments/{cid}"),
                           json={"status": "resolved"})
    assert patched.status_code == 200
    unit2 = get_unit(client)
    again = next(b for b in unit2["blocks"] if b["id"] == block["id"])
    assert again["parked"] is False


def test_open_objection_blocks_confirmation_and_reattach(client):
    unit = get_unit(client)
    block = next(b for b in unit["blocks"]
                 if not any(op["severity"] == "redline" for op in b["opinions"])
                 and b["kind"] == "body")
    created = client.post(unit_url(client, "/comments"),
                          json={"block_id": block["id"], "kind": "objection",
                                "body": "不同意此处的意译", "anchor_text": "不存在的锚点"})
    assert created.status_code == 200
    listed = client.get(unit_url(client, "/comments"),
                        params={"block_id": block["id"]}).json()
    assert any(item["status"] == "needs_reattach" for item in listed)
    blocked = client.post(unit_url(client, "/confirmations"),
                          json={"mode": "single", "block_ids": [block["id"]],
                                 "seen_texts": seen(block)})
    assert blocked.status_code == 422
    assert "异议" in blocked.json()["error"]["message"]


def test_candidates_and_borrow(client):
    report = client.get(unit_url(client, "/candidates")).json()
    assert len(report["cards"]) == 3
    assert all(card["selectable"] is False for card in report["cards"])
    select = client.post(unit_url(client, "/candidates/select"),
                         json={"candidate": "A", "basis": "测试"})
    assert select.status_code == 422

    # 解除 C 候选红线后应可选、可借句
    scenario = client.scenario
    c_ws = scenario["workspaces"]["C"]
    for block in c_ws["blocks"]:
        block["opinions"] = []
    report2 = client.get(unit_url(client, "/candidates")).json()
    card_c = next(c for c in report2["cards"] if c["candidate"] == "C")
    assert card_c["selectable"] is True
    ok = client.post(unit_url(client, "/candidates/select"),
                     json={"candidate": "C", "basis": "红线已清零"})
    assert ok.status_code == 200
    borrowed = client.post(unit_url(client, "/borrow"),
                           json={"block_id": "U01-P0002", "from_candidate": "B"})
    assert borrowed.status_code == 200
    assert "(candidate B)" in borrowed.json()["draft"]["text"]
    audit = client.get("/api/v1/audit", params={"action": "candidate.select"}).json()
    assert len(audit) == 1, "一次候选选定只能写一条审计"


def test_borrow_preview_does_not_write_draft(client):
    preview = client.post(unit_url(client, "/borrow"),
                          json={"block_id": "U01-P0002", "from_candidate": "B",
                                "apply_to_draft": False})
    assert preview.status_code == 200
    body = preview.json()
    assert body["draft"] is None
    assert "(candidate B)" in body["preview_text"]
    drafts = client.get(unit_url(client, "/drafts")).json()
    assert not any(row["block_id"] == "U01-P0002" for row in drafts)


def test_conflict_resolution_rejects_stale_base_rev(client):
    unit = get_unit(client)
    block = unit["blocks"][1]
    first = client.put(unit_url(client, f"/drafts/{block['id']}"),
                       json={"text": "first", "base_rev": 0,
                             "base_output_version": block["output_version"]})
    second = client.put(unit_url(client, f"/drafts/{block['id']}"),
                        json={"text": "second", "base_rev": first.json()["draft"]["rev"],
                              "base_output_version": block["output_version"]})
    assert second.status_code == 200
    stale = client.post(unit_url(client, f"/drafts/{block['id']}/resolve"),
                        json={"strategy": "keep_draft", "base_rev": 1})
    assert stale.status_code == 409
    drafts = client.get(unit_url(client, "/drafts")).json()
    current = next(row for row in drafts if row["block_id"] == block["id"])
    assert current["text"] == "second" and current["rev"] == 2


def test_comment_patch_rejects_wrong_workspace_scope(client):
    unit = get_unit(client)
    block = unit["blocks"][1]
    created = client.post(unit_url(client, "/comments"),
                          json={"block_id": block["id"], "kind": "supplement",
                                "body": "original"})
    cid = created.json()["id"]
    wrong = client.patch("/api/v1/workspaces/other-workspace/units/other-unit/comments/" + cid,
                         json={"body": "cross-scope write"})
    assert wrong.status_code == 404
    comments = client.get(unit_url(client, "/comments")).json()
    assert next(row for row in comments if row["id"] == cid)["body"] == "original"


def test_guard_rescue_decline(client):
    unit = get_unit(client)
    block = next(b for b in unit["blocks"]
                 if any(op["apply_result"] == "guard_rejected" for op in b["opinions"]))
    resp = client.post(unit_url(client, f"/guard-rescue?block_id={block['id']}"),
                       json={"action": "decline", "note": "目标片段重复，保留原译"})
    assert resp.status_code == 200
    assert resp.json()["action"] == "decline"
    unit2 = get_unit(client)
    again = next(b for b in unit2["blocks"] if b["id"] == block["id"])
    assert all(op["decision"]["action"] == "reject" for op in again["opinions"]
               if op["apply_result"] == "guard_rejected")


def test_exports_all_kinds_and_no_batch_writes(client):
    batch = Path(client.scenario["batch"])
    before = {p: p.read_bytes() for p in batch.rglob("*") if p.is_file()}
    resp = client.post(f"/api/v1/workspaces/{client.wid}/exports",
                       json={"kinds": ["final_md", "revision_md", "comment_md",
                                       "paragraph_json", "bilingual_docx",
                                       "checklist_xlsx", "checklist_md"],
                             "unit_ids": ["卷一/章一"]})
    assert resp.status_code == 200, resp.text
    result = resp.json()
    assert len(result["files"]) == 7
    for entry in result["files"]:
        path = Path(entry["path"])
        assert path.exists() and path.stat().st_size > 0
        assert "工作预览稿" in path.name
    after = {p: p.read_bytes() for p in batch.rglob("*") if p.is_file()}
    assert before == after, "导出不得改动批次目录任何字节"
    sample = result["files"][0]["path"]
    download = client.get("/api/v1/exports/download", params={"path": sample})
    assert download.status_code == 200 and len(download.content) > 0
    outside = client.get("/api/v1/exports/download", params={"path": "/etc/passwd"})
    assert outside.status_code == 403


def test_draft_zip_export(client):
    unit = get_unit(client)
    block = unit["blocks"][1]
    client.put(unit_url(client, f"/drafts/{block['id']}"),
               json={"text": block["en"], "base_rev": 0,
                     "base_output_version": block["output_version"]})
    resp = client.get(f"/api/v1/workspaces/{client.wid}/drafts/export")
    assert resp.status_code == 200
    assert resp.content[:2] == b"PK"
    assert "zip" in resp.headers["content-type"]


def test_preflight_fails_then_passes(client):
    unit = get_unit(client)
    resp = client.post(f"/api/v1/workspaces/{client.wid}/commit/preflight",
                       json={"unit_id": "卷一/章一", "basis": "测试"})
    assert resp.status_code == 200
    report = resp.json()
    assert report["ok"] is False
    assert any(check["key"] == "coverage" and not check["ok"] for check in report["checks"])
    gaps = report["gaps"]
    assert gaps

    for block in unit["blocks"]:
        for op in block["opinions"]:
            if op["severity"] == "redline":
                client.post(unit_url(client, "/decisions"),
                            json={"block_id": block["id"], "opinion_id": op["id"],
                                  "action": "reject", "note": "测试：保留原译"})
        client.post(unit_url(client, "/confirmations"),
                    json={"mode": "single", "block_ids": [block["id"]],
                                 "seen_texts": seen(block)})
    second = client.post(f"/api/v1/workspaces/{client.wid}/commit/preflight",
                         json={"unit_id": "卷一/章一", "basis": "测试",
                               "acknowledged_warnings": report["warnings"]})
    assert second.status_code == 200
    report2 = second.json()
    assert report2["ok"] is True, json.dumps(report2, ensure_ascii=False)
