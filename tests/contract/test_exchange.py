"""WBS 5.1 / 5.2 / 5.3：带修订与批注的 Word 往返、外部校对稿逐条提案、审核表导出与回读。

全部离线：docx / xlsx 在测试里用 python-docx / openpyxl 现场生成；台账轨的
ledger_cli 由假工具代替，只验证契约与分流逻辑。
"""
from __future__ import annotations

import io
import json
import shutil
import zipfile
from pathlib import Path

from openpyxl import Workbook

from server.gateway.runner import CommandResult, EngineGateway
from server.services.exchange import normalize_cn, parse_review_docx, word_revisions, write_review_docx

UNIT = "/api/v1/workspaces/{wid}/units/卷一/章一"


def _unit(client):
    return UNIT.format(wid=client.wid)


def _docx_xml(path: Path, name: str) -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name).decode("utf-8")


def _fake_tool(monkeypatch, handler):
    monkeypatch.setattr(EngineGateway, "run_tool", handler)


def test_word_revisions_merge_adjacent_fragments():
    revs = word_revisions("The quick brown fox jumps over the lazy dog.", "A quick fox leaps over the lazy dog today.")
    kinds = [k for k, _ in revs]
    # 相邻同类型片段必须合并，且 eq+del 复原基线、eq+ins 得到当前稿。
    assert all(a != b for a, b in zip(kinds, kinds[1:])), revs
    assert "".join(t for k, t in revs if k != "ins") == "The quick brown fox jumps over the lazy dog."
    assert "".join(t for k, t in revs if k != "del") == "A quick fox leaps over the lazy dog today."
    assert word_revisions("same text", "same text") == [("eq", "same text")]
    assert normalize_cn("认识 心的\u3000本来 面目") == "认识心的本来面目"


def test_word_export_has_native_revisions_and_comments(client):
    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    block = unit["blocks"][1]
    other = unit["blocks"][3]
    changed = block["en"].replace("plain English", "simple, clear English")
    assert client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": changed, "base_rev": 0, "base_output_version": block["output_version"]}).status_code == 200
    assert client.post(unit_url + "/comments", json={
        "block_id": other["id"], "kind": "query_term", "body": "术语「plain」是否保留？"}).status_code == 200
    resp = client.post(unit_url + "/exchange/word/export")
    assert resp.status_code == 200, resp.text
    result = resp.json()
    path = Path(result["file"]["path"])
    assert path.is_file() and path.name.startswith("校对用修订对照-")
    assert result["insertions"] >= 1 and result["deletions"] >= 1 and result["comments"] == 1
    document = _docx_xml(path, "word/document.xml")
    assert "<w:ins " in document and "<w:del " in document and "<w:delText" in document
    assert "simple, clear " in document
    assert "<w:commentReference" in document
    comments = _docx_xml(path, "word/comments.xml")
    assert "术语「plain」是否保留？" in comments and 'w:author=' in comments
    # 左列中文只读；右列未改动的段不含修订。
    assert "第二段保留原意并修正措辞。" in document
    # 导出不改动批次目录。
    audit = [r for r in client.get("/api/v1/audit", params={"category": "exchange"}).json()
             if r["action"] == "word.export"]
    assert audit and audit[0]["detail"]["comments"] == 1


def _external_docx(client, texts_override: dict[str, str], path: Path, comments: list[dict] | None = None) -> Path:
    from server.services.workspaces import get_workspace_service

    ws = get_workspace_service().unit(client.wid, "卷一/章一")
    texts = {b.id: b.en for b in ws.blocks}
    texts.update(texts_override)
    write_review_docx(ws, texts, comments or [], path, actor="母语编辑", external=True)
    return path


def test_word_round_trip_creates_proposals_and_adoption_uses_draft_lock(client, tmp_path):
    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    block, other = unit["blocks"][1], unit["blocks"][3]
    external = _external_docx(client, {
        block["id"]: block["en"].replace("plain English", "plain and graceful English"),
    }, tmp_path / "external.docx", comments=[{
        "block_id": other["id"], "kind": "query_term", "body": "closes 是否改为 ends？", "status": "open",
        "actor": "外部编辑", "id": "c1"}])
    resp = client.post(unit_url + "/exchange/word/import", files={"file": ("external.docx", external.read_bytes())})
    assert resp.status_code == 200, resp.text
    report = resp.json()
    assert report["rows"] == len(unit["blocks"]) and report["matched"] == len(unit["blocks"]) and report["unmatched"] == 0
    kinds = sorted(p["kind"] for p in report["proposals"])
    assert kinds == ["comment", "replace"], kinds
    replace = next(p for p in report["proposals"] if p["kind"] == "replace")
    assert replace["block_id"] == block["id"] and "plain and graceful English" in replace["new_text"]
    assert "插入 1 处" in replace["summary"] and replace["conflict"] is False
    comment = next(p for p in report["proposals"] if p["kind"] == "comment")
    assert comment["block_id"] == other["id"] and comment["comments"][0]["text"].endswith("closes 是否改为 ends？")
    # 采纳前工作区没有任何草稿。
    assert client.get(unit_url + "/drafts").json() == []

    base = unit_url + f"/exchange/word/imports/{report['import_id']}/proposals/"
    adopted = client.post(base + replace["id"], json={"action": "accept"})
    assert adopted.status_code == 200, adopted.text
    assert adopted.json()["draft"]["text"] == replace["new_text"] and adopted.json()["draft"]["rev"] == 1
    noted = client.post(base + comment["id"], json={"action": "accept"})
    assert noted.status_code == 200 and "closes 是否改为 ends？" in noted.json()["comment"]["body"]
    assert "外部编辑" in noted.json()["comment"]["body"]
    # 已处置的提案不能再处置；导入列表里不再有待办。
    assert client.post(base + replace["id"], json={"action": "accept"}).status_code in (404, 422)
    assert client.get(unit_url + "/exchange/word/imports").json() == []
    audit = [r["action"] for r in client.get("/api/v1/audit", params={"category": "exchange"}).json()]
    assert "word.import" in audit and "word.decide" in audit


def test_word_import_flags_cross_block_move_as_structure_request(client, tmp_path):
    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    target, source = unit["blocks"][1], unit["blocks"][3]
    external = _external_docx(client, {target["id"]: source["en"]}, tmp_path / "moved.docx")
    report = client.post(unit_url + "/exchange/word/import",
                         files={"file": ("moved.docx", external.read_bytes())}).json()
    moves = [p for p in report["proposals"] if p["kind"] == "move_request"]
    assert len(moves) == 1 and moves[0]["block_id"] == target["id"], report["proposals"]
    assert "结构调整申请" in moves[0]["summary"]
    # 采纳搬移提案只登记结构调整申请，绝不改写冻结块界或草稿。
    decided = client.post(unit_url + f"/exchange/word/imports/{report['import_id']}/proposals/{moves[0]['id']}",
                          json={"action": "accept"})
    assert decided.status_code == 200, decided.text
    comment = decided.json()["comment"]
    assert comment["kind"] == "structure" and "结构调整申请" in comment["body"]
    assert client.get(unit_url + "/drafts").json() == []


def test_word_import_marks_conflict_when_block_changed_after_export(client, tmp_path):
    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    block = unit["blocks"][1]
    external = _external_docx(client, {block["id"]: block["en"].replace("plain English", "elegant English")},
                              tmp_path / "external.docx")
    report = client.post(unit_url + "/exchange/word/import",
                        files={"file": ("external.docx", external.read_bytes())}).json()
    replace = next(p for p in report["proposals"] if p["kind"] == "replace")
    # 导出后网页里改了同一段：外部改稿不能直接覆盖。
    assert client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": block["en"] + " (web edit)", "base_rev": 0,
        "base_output_version": block["output_version"]}).status_code == 200
    unit_now = client.get(unit_url + "/workspace").json()
    block_now = next(b for b in unit_now["blocks"] if b["id"] == block["id"])
    external2 = _external_docx(client, {block["id"]: block["en"].replace("plain English", "elegant English")},
                              tmp_path / "external2.docx")
    report2 = client.post(unit_url + "/exchange/word/import",
                         files={"file": ("external2.docx", external2.read_bytes())}).json()
    conflict = next(p for p in report2["proposals"] if p["kind"] == "replace")
    assert conflict["conflict"] is True
    base = unit_url + f"/exchange/word/imports/{report2['import_id']}/proposals/"
    refused = client.post(base + conflict["id"], json={"action": "accept"})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "WORD_IMPORT_CONFLICT"
    merged = client.post(base + conflict["id"], json={"action": "accept", "text": block_now["en"] + " elegant"})
    assert merged.status_code == 200 and merged.json()["draft"]["rev"] == 2
    assert report["import_id"] and replace["id"]


def _tracked_insert(paragraph, text: str, author: str = "母语编辑") -> None:
    """在段落末尾追加一段外部作者的 Word 修订（w:ins）。"""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    wrapper = OxmlElement("w:ins")
    wrapper.set(qn("w:id"), "9001")
    wrapper.set(qn("w:author"), author)
    wrapper.set(qn("w:date"), "2026-11-30T00:00:00Z")
    run = OxmlElement("w:r")
    node = OxmlElement("w:t")
    node.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    node.text = text
    run.append(node)
    wrapper.append(run)
    paragraph._p.append(wrapper)


def test_word_round_trip_with_web_draft(client, tmp_path):
    """网页已有草稿 → 导出 → 原样返回不产生提案；外部在其基础上修订不算冲突；导入后网页再改则必须给合并文本。"""
    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    block = unit["blocks"][1]
    web_text = block["en"].replace("plain English", "simple English")
    assert client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": web_text, "base_rev": 0, "base_output_version": block["output_version"]}).status_code == 200
    exported = client.post(unit_url + "/exchange/word/export").json()
    original = Path(exported["file"]["path"])
    document = _docx_xml(original, "word/document.xml")
    assert "工作台导出:" in document            # 工作台自己的修订带可识别的作者前缀

    untouched = client.post(unit_url + "/exchange/word/import",
                            files={"file": ("back.docx", original.read_bytes())}).json()
    assert untouched["rows"] == len(unit["blocks"]) and untouched["matched"] == len(unit["blocks"])
    assert untouched["proposals"] == []        # 原样返回：没有可采纳的内容，也不该冒出「冲突」

    from docx import Document

    edited = tmp_path / "edited.docx"
    shutil.copyfile(original, edited)
    doc = Document(str(edited))
    table = doc.tables[0]
    row = next(r for r in table.rows if r.cells[0].text == block["cn"])
    _tracked_insert(row.cells[1].paragraphs[0], " Indeed.")
    doc.save(str(edited))
    report = client.post(unit_url + "/exchange/word/import",
                         files={"file": ("edited.docx", edited.read_bytes())}).json()
    assert [p["kind"] for p in report["proposals"]] == ["replace"]
    proposal = report["proposals"][0]
    assert proposal["block_id"] == block["id"] and proposal["new_text"].endswith("Indeed.")
    assert proposal["conflict"] is False and "插入 1 处" in proposal["summary"]

    base = unit_url + f"/exchange/word/imports/{report['import_id']}/proposals/"
    # 导入之后网页又改了同一段：不带合并文本的采纳被拒。
    assert client.put(unit_url + f"/drafts/{block['id']}", json={
        "text": web_text + " (newer web edit)", "base_rev": 1,
        "base_output_version": block["output_version"]}).status_code == 200
    refused = client.post(base + proposal["id"], json={"action": "accept"})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "WORD_IMPORT_CONFLICT"
    merged = client.post(base + proposal["id"], json={"action": "accept", "text": proposal["new_text"] + " (merged)"})
    assert merged.status_code == 200 and merged.json()["draft"]["rev"] == 3   # 两次网页草稿 + 一次合并采纳
    assert merged.json()["draft"]["text"].endswith("(merged)")


def test_word_split_rows_merge_into_one_proposal(client, tmp_path):
    unit_url = _unit(client)
    unit = client.get(unit_url + "/workspace").json()
    block = unit["blocks"][1]
    # 外部编辑把这一段拆成两行：第二行左列为空。
    from docx import Document

    external = _external_docx(client, {}, tmp_path / "split.docx")
    doc = Document(str(external))
    table = doc.tables[0]
    row_index = next(i for i, row in enumerate(table.rows) if row.cells[0].text == block["cn"])
    cells = table.rows[row_index].cells
    first, second = block["en"].split(". ", 1)
    cells[1].paragraphs[0].text = first.rstrip(".") + "."
    new_row = table.add_row()
    new_row.cells[0].text = ""
    new_row.cells[1].paragraphs[0].text = second
    # 把新行移到被拆段之后（python-docx 的 add_row 只能追加到末尾）。
    table._tbl.remove(new_row._tr)
    table.rows[row_index]._tr.addnext(new_row._tr)
    doc.save(str(external))
    report = client.post(unit_url + "/exchange/word/import",
                        files={"file": ("split.docx", external.read_bytes())}).json()
    assert report["split_rows"] == 1 and report["matched"] == len(unit["blocks"])
    proposal = next(p for p in report["proposals"] if p["block_id"] == block["id"])
    assert proposal["kind"] == "split_merge" and proposal["new_text"] == block["en"]
    assert "拆成 2 行" in proposal["summary"]


def test_word_import_rejects_dtd_entities_and_non_docx(client):
    unit_url = _unit(client)
    assert client.post(unit_url + "/exchange/word/import",
                      files={"file": ("x.docx", b"not a zip")}).json()["error"]["code"] == "DOCX_INVALID"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", '<!DOCTYPE x [<!ENTITY a "b">]><w:document/>')
    resp = client.post(unit_url + "/exchange/word/import", files={"file": ("x.docx", buffer.getvalue())})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "DOCX_ENTITY_FORBIDDEN"
    client.app_settings.max_upload_mb = 0
    resp = client.post(unit_url + "/exchange/word/import", files={"file": ("x.docx", buffer.getvalue())})
    assert resp.status_code == 422 and resp.json()["error"]["code"] == "UPLOAD_TOO_LARGE"


def test_legacy_sheet_round_trip(client, monkeypatch):
    unit_url = _unit(client)
    for workspace in client.scenario["workspaces"].values():
        workspace["track"] = "legacy"
    from server.services.workspaces import get_workspace_service
    get_workspace_service().cache.clear()
    unit = client.get(unit_url + "/workspace").json()
    batch = Path(client.scenario["batch"])
    headers2 = ["卷号", "章节号", "段落序号", "句子序号", "所属部分", "中文原文", "译文", "复核后译文", "复核原因", "AI复核意见说明",
                *["人工列" + c for c in "KLMNOPQRST"]]
    wb = Workbook()
    ws_ = wb.active
    ws_.title = "章一"
    ws_.append(["AI初次译文"] * 10 + ["人工二次审核情况"] * 6 + ["人工三次审核情况"] * 4)
    ws_.append(headers2)
    rows = {}
    for n, block in enumerate(unit["blocks"][1:], start=1):
        values = ["1", "1", str(n), "1", "正文", block["cn"], block["en_step3"], block["en"], "", ""]
        rows[block["id"]] = values
        ws_.append(values + [""] * 10)
    product = batch / "卷一-译稿审核输出表-20261101.xlsx"
    wb.save(product)
    filled_path = batch / "filled.xlsx"
    wb.save(filled_path)
    import openpyxl

    filled = openpyxl.load_workbook(filled_path)
    sheet = filled["章一"]
    note_block, p_block, tamper_block = unit["blocks"][1]["id"], unit["blocks"][2]["id"], unit["blocks"][3]["id"]
    sheet.cell(row=3, column=11, value="K11：不同意 1.1.1，保留原译")          # K 列批注
    sheet.cell(row=4, column=16, value="P16：三审改稿后的英文")               # P 列改稿
    sheet.cell(row=5, column=6, value="被篡改的中文原文")                     # A–J 被改动
    filled.save(filled_path)

    exported = client.post(unit_url + "/exchange/sheet/export")
    assert exported.status_code == 200, exported.text
    files = exported.json()["files"]
    sheet_file = next(f for f in files if f["kind"] == "review_sheet")
    assert Path(sheet_file["path"]).is_file()

    # 不传 product_path：默认取本章最近一次导出的审核表当原件。
    resp = client.post(unit_url + "/exchange/sheet/import",
                       files={"file": ("filled.xlsx", filled_path.read_bytes())})
    assert resp.status_code == 200, resp.text
    report = resp.json()
    # 3 行数据：K 列批注、P 列改稿两行可回读，A–J 被篡改的一行拒绝。
    assert report["rows"] == 3 and report["accepted_rows"] == 2 and report["rejected_rows"] == 1
    assert len(report["rejected"]) == 1 and "受审内容被修改" in report["rejected"][0]["reason"]
    assert report["rejected_all"] is True
    proposals = report["proposals"]
    assert {p["kind"] for p in proposals} == {"note", "replace"}
    note_proposal = next(p for p in proposals if p["kind"] == "note")
    assert note_proposal["block_id"] == note_block and "K11" in note_proposal["text"]
    replace = next(p for p in proposals if p["kind"] == "replace")
    assert replace["block_id"] == p_block and replace["conflict"] is False
    base = unit_url + f"/exchange/sheet/imports/{report['import_id']}/proposals/"
    noted = client.post(base + note_proposal["id"], json={"action": "accept"})
    assert noted.status_code == 200 and "K11" in noted.json()["comment"]["body"]
    # 导入后、采纳前才出现的网页草稿同样不得被 P 列覆盖。
    p = unit["blocks"][2]
    draft_url = unit_url + f"/drafts/{p_block}"
    assert client.put(draft_url, json={
        "text": "New web draft.", "base_rev": 0, "base_output_version": p["output_version"],
    }).status_code == 200
    refused = client.post(base + replace["id"], json={"action": "accept"})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "SHEET_IMPORT_CONFLICT"
    assert client.get(unit_url + "/drafts").json()[0]["text"] == "New web draft."
    adopted = client.post(base + replace["id"], json={"action": "accept", "text": replace["text"]})
    assert adopted.status_code == 200 and adopted.json()["draft"]["text"] == "P16：三审改稿后的英文"
    # 网页里已有确认态时，外部 P 列标为冲突（防双源改稿覆盖）。
    other = unit["blocks"][3]["id"]
    sheet.cell(row=5, column=6, value=rows[other][5])   # 还原篡改
    sheet.cell(row=5, column=16, value="P16 again")
    filled.save(filled_path)
    assert client.post(unit_url + "/confirmations", json={
        "mode": "single", "block_ids": [other], "seen_texts": {other: unit["blocks"][3]["en"]}}).status_code == 200
    report2 = client.post(unit_url + "/exchange/sheet/import", data={"product_path": sheet_file["path"]},
                          files={"file": ("filled.xlsx", filled_path.read_bytes())}).json()
    conflict = [p for p in report2["proposals"] if p["kind"] == "replace" and p["block_id"] == other]
    assert conflict and conflict[0]["conflict"] is True
    decide = unit_url + f"/exchange/sheet/imports/{report2['import_id']}/proposals/{conflict[0]['id']}"
    # 服务端必须拦截：冲突提案不能不带合并文本直接覆盖网页已确认段。
    refused = client.post(decide, json={"action": "accept"})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "SHEET_IMPORT_CONFLICT"
    merged = client.post(decide, json={"action": "accept", "text": "P16 merged by reviewer"})
    assert merged.status_code == 200, merged.text
    assert merged.json()["draft"]["text"] == "P16 merged by reviewer"


def test_legacy_sheet_prefills_notes_and_reimports_only_changes(client):
    from openpyxl import load_workbook

    from server.services.workspaces import get_workspace_service

    for workspace in client.scenario["workspaces"].values():
        workspace["track"] = "legacy"
        workspace["blocks"][1]["cn_sentences"] = ["第一句。", "第二句。"]
    get_workspace_service().cache.clear()
    unit_url = _unit(client)
    block = client.get(unit_url + "/workspace").json()["blocks"][1]
    assert len(block["cn_sentences"]) > 1
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "章一"
    sheet.append(["Group"])
    sheet.append([f"Column {col}" for col in range(1, 21)])
    for n, source in enumerate(block["cn_sentences"], 1):
        sheet.append(["1", "1", "1", str(n), "正文", source, "", "", "", ""])
    sheet["L4"] = "Existing external note"
    source = Path(client.scenario["batch"]) / "卷一-1-章一-单章-译稿审核输出表-20261101.xlsx"
    workbook.save(source)
    before = source.read_bytes()
    assert client.post(unit_url + "/comments", json={
        "block_id": block["id"], "kind": "query_term", "sentence_no": 2, "body": "=Web note",
    }).status_code == 200
    exported = client.post(unit_url + "/exchange/sheet/export")
    assert exported.status_code == 200, exported.text
    product = Path(exported.json()["files"][0]["path"])
    result = load_workbook(product)
    row = result["章一"]
    assert row["L3"].value is None and row["L4"].value == "Existing external note\n=Web note"
    assert row["L4"].data_type == "s" and row["P4"].value is None
    assert source.read_bytes() == before
    unchanged = client.post(unit_url + "/exchange/sheet/import", files={"file": ("same.xlsx", product.read_bytes())})
    assert unchanged.json()["proposals"] == []

    row["P4"] = "A revised sentence, not the entire block."
    edited = io.BytesIO()
    result.save(edited)
    report = client.post(unit_url + "/exchange/sheet/import", files={"file": ("edited.xlsx", edited.getvalue())}).json()
    proposal, = report["proposals"]
    assert proposal["kind"] == "note" and proposal["sentence_no"] == 2
    response = client.post(unit_url + f"/exchange/sheet/imports/{report['import_id']}/proposals/{proposal['id']}",
                           json={"action": "accept"})
    assert response.json()["comment"]["sentence_no"] == 2
    assert client.get(unit_url + "/drafts").json() == []


def test_sheet_product_rejects_sibling_prefix_directory(client):
    unit_url = _unit(client)
    root = Path(client.app_settings.exports_dir)
    evil = root.parent / (root.name + "-evil")
    evil.mkdir(parents=True, exist_ok=True)
    fake = evil / "looks-like-product.xlsx"
    fake.write_bytes(b"not a workbook")
    resp = client.post(unit_url + "/exchange/sheet/import", data={"product_path": str(fake)},
                       files={"file": ("filled.xlsx", b"not a workbook")})
    assert resp.status_code == 403, resp.text


def test_sheet_import_without_export_is_refused(client):
    unit_url = _unit(client)
    resp = client.post(unit_url + "/exchange/sheet/import",
                       files={"file": ("x.xlsx", io.BytesIO().getvalue())})
    assert resp.status_code == 404 and resp.json()["error"]["code"] == "SHEET_PRODUCT_REQUIRED"
    # 原件必须是本工作台导出到 runtime/exports 的文件，不能拿任意路径冒充。
    assert client.post(unit_url + "/exchange/sheet/import", data={"product_path": "/etc/hosts"},
                       files={"file": ("x.xlsx", io.BytesIO().getvalue())}).status_code == 403


def test_legacy_sheet_with_ten_columns_has_no_human_area(client):
    unit_url = _unit(client)
    for workspace in client.scenario["workspaces"].values():
        workspace["track"] = "legacy"
    from server.services.workspaces import get_workspace_service
    get_workspace_service().cache.clear()
    unit = client.get(unit_url + "/workspace").json()
    batch = Path(client.scenario["batch"])
    wb = Workbook()
    sheet = wb.active
    sheet.title = "章一"
    sheet.append(["AI初次译文"] * 10)
    sheet.append(["卷号", "章节号", "段落序号", "句子序号", "所属部分", "中文原文", "译文", "复核后译文", "复核原因", "说明"])
    for n, block in enumerate(unit["blocks"][1:], start=1):
        sheet.append(["1", "1", str(n), "1", "正文", block["cn"], block["en_step3"], block["en"], "", ""])
    product = batch / "卷一-译稿审核输出表-20261101.xlsx"
    wb.save(product)
    exported = client.post(unit_url + "/exchange/sheet/export").json()
    sheet_file = next(f for f in exported["files"] if f["kind"] == "review_sheet")
    report = client.post(unit_url + "/exchange/sheet/import", data={"product_path": sheet_file["path"]},
                        files={"file": ("filled.xlsx", Path(product).read_bytes())}).json()
    assert report["proposals"] == [] and any("A–J" in w for w in report["warnings"])


def test_ledger_sheet_uses_pipeline_readback(client, monkeypatch):
    unit_url = _unit(client)
    calls: list[tuple] = []

    def fake_tool(self, tool, args, *, book_slug, output_root, mode, timeout=600, writable=False):
        calls.append((tool, list(args)))
        if args[1] == "artifacts":
            out = Path(next(a.split("=", 1)[1] for a in args if a.startswith("--out=")))
            wb = Workbook()
            wb.active.append(["块ID", "中文", "英文", "问题码", "状态标签", "人工意见", "loc_key", "row_check"])
            wb.active.append(["U01-P0002", "中文", "English", "", "正常", "", "U01-P0002|ov-1|E01", "abc"])
            wb.save(out / "review.xlsx")
            (out / "review.xlsx.manifest.json").write_text("{}", encoding="utf-8")
            return CommandResult(True, 0, args, stdout=json.dumps({"files": {"xlsx": str(out / "review.xlsx")}}))
        if args[1:3] == ["review", "readback"]:
            return CommandResult(True, 0, args, stdout=json.dumps({
                "accepted": [{"block_id": "U01-P0002", "e_id": "E01", "text": "K 列意见", "loc_key": "U01-P0002|ov-1|E01"}],
                "rejected": [{"loc_key": "U01-P0003|ov-2|E01", "reason": "受审内容被修改"}],
                "unread": [], "ignored_columns": []}))
        raise AssertionError(f"unexpected {args}")

    _fake_tool(monkeypatch, fake_tool)
    exported = client.post(unit_url + "/exchange/sheet/export").json()
    sheet_file = next(f for f in exported["files"] if f["kind"] == "review_sheet")
    manifest = next(f for f in exported["files"] if f["kind"] == "sheet_manifest")
    assert Path(sheet_file["path"]).name == "review.xlsx"
    tool, args = calls[0]
    assert tool == "ledger_cli" and args[1:4] == ["artifacts", "--purpose=review", "--out=" + str(Path(sheet_file["path"]).parent)]
    filled = Path(sheet_file["path"]).read_bytes()
    resp = client.post(unit_url + "/exchange/sheet/import", data={"product_path": sheet_file["path"]},
                       files={"file": ("filled.xlsx", filled)})
    assert resp.status_code == 200, resp.text
    report = resp.json()
    assert report["accepted_rows"] == 1 and report["unread_rows"] == 0
    assert report["rejected"] == [{"loc_key": "U01-P0003|ov-2|E01", "reason": "受审内容被修改"}]
    assert report["rejected_all"] is True
    assert [p["kind"] for p in report["proposals"]] == ["note"] and report["proposals"][0]["text"] == "K 列意见"
    tool, args = calls[1]
    assert tool == "ledger_cli" and args[1:3] == ["review", "readback"]
    assert f"--product={sheet_file['path']}" in args and f"--manifest={manifest['path']}" in args
    # 原件必须是我们导出的文件，不能拿任意路径。
    bad = client.post(unit_url + "/exchange/sheet/import", data={"product_path": "/etc/passwd"},
                      files={"file": ("filled.xlsx", filled)})
    assert bad.status_code == 403
