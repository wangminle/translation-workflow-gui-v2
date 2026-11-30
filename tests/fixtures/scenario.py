"""完全脱敏的最小双轨夹具：合成短句、真实证书与 Step4 文件结构。

每套夹具都落在 pytest 的 tmp_path 下，物理隔绝真实书目目录。
"""
from __future__ import annotations

import json
from pathlib import Path

from server.util import atomic_write_text, sha256_text

BOOKS = [{
    "slug": "demo",
    "name": "测试书",
    "mode": "volume",
    "source": "",
    "has_preface": False,
    "preface_unit": "",
    "default_volume": "卷一",
    "volumes": {"卷一": ["章一"]},
    "volume_numbers": {"卷一": 1},
    "structure_revision": 2,
    "ledger_dir": "",
    "reference_pdf": "",
}]

BODY_EN = [
    "The first paragraph explains the basic idea in plain English.",
    "The second paragraph keeps the original meaning and fixes the wording.",
    "The third paragraph stays short and closes the section.",
]
BODY_CN = [
    "第一段用平实的英文说明基本观点。",
    "第二段保留原意并修正措辞。",
    "第三段保持简短并收束本节。",
]
STEP3_EN = [
    "The first paragraph explains the basic idea in simple English.",
    "The second paragraph keeps the original meaning and fixes the word.",
    "The third paragraph stays short and closes the section.",
]


def _book_catalog(root: Path) -> list[dict]:
    books = json.loads(json.dumps(BOOKS, ensure_ascii=False))
    for book in books:
        book["ledger_dir"] = str(root / "4-中间处理-md-files" / "测试书" / "ledger")
        book["reference_pdf"] = str(root / "1-待译文章" / "测试书" / "原书.pdf")
    return books


def long_bodies(count: int) -> tuple[list[str], list[str], list[str]]:
    """前 3 段沿用常量，其余按序号合成唯一句子（块 ID / 指纹不重复），用于长章压测。"""
    cn, en, step3 = list(BODY_CN), list(BODY_EN), list(STEP3_EN)
    for i in range(len(cn) + 1, count + 1):
        cn.append(f"第{i}段说明压测用的第{i}个要点，包含术语「观点{i}」与数字{i * 7}，并保持句子完整。")
        en.append(f"Paragraph {i} explains stress-test point number {i} with the term viewpoint {i} "
                  f"and the number {i * 7}, keeping the sentence complete.")
        step3.append(f"Paragraph {i} explains stress test point number {i} with the term viewpoint {i} "
                     f"and the number {i * 7}, and keeps the sentence complete.")
    return cn, en, step3


def _review_payload(block_ids: list[str], *, guard: bool,
                    body_cn: list[str] | None = None, body_en: list[str] | None = None,
                    step3_en: list[str] | None = None) -> dict:
    body_cn, body_en, step3_en = list(body_cn or BODY_CN), list(body_en or BODY_EN), list(step3_en or STEP3_EN)
    reviews = [{
        "para": 1, "part": "title", "id": block_ids[0],
        "cn": "章一", "en": "Chapter One",
        "sentences": [{"sent": 1, "en_step3": "Chapter One",
                       "en_revised": "Chapter One", "opinions": []}],
        "output_version": "ov-title",
    }]
    for idx, block_id in enumerate(block_ids[1:], start=1):
        opinions = []
        if idx == 1:
            opinions = [
                {"reason": "1.1.1 原意完整性", "problem_span": "simple English",
                 "note": "①(1.1.1) 保留原意，改为 plain English。"},
                {"reason": "4.1.2 术语表遵循", "problem_span": "basic idea",
                 "note": "①(4.1.2) 术语统一。"},
            ]
        if idx == 2 and guard:
            opinions = [{"reason": "1.1.3 语义完整", "problem_span": "fixes the word",
                         "note": "①(1.1.3) 目标片段重复出现，补丁被拦截。",
                         "patch_rejected": True}]
        if idx == 3:
            opinions = [{"reason": "2.2.1 翻译腔检测",
                         "problem_span": "stays short",
                         "note": "①(2.2.1) 保持自然。"} ]
        reviews.append({
            "para": idx + 1, "part": "body", "id": block_id,
            "cn": body_cn[idx - 1], "en": body_en[idx - 1],
            "sentences": [{
                "sent": 1, "en_step3": step3_en[idx - 1],
                "en_revised": body_en[idx - 1], "opinions": opinions,
            }],
            "output_version": f"ov-{idx}",
        })
    return {
        "schema": "patches", "section": "卷一__章一", "label": "卷一·章一",
        "expect_n": len(block_ids), "reviews": reviews, "raws": [],
        "content_fps": [], "failed_paras": [], "run_id": "fixture",
        "task_usage": {}, "meta": {"volume_key": "卷一", "section": "章一"},
    }


def _workspace(*, step4: Path, step3: Path, cert: Path, review: Path,
               block_ids: list[str], candidate: str = "", track: str = "ledger",
               book: str = "demo", body_en: list[str] | None = None,
               step3_en: list[str] | None = None, body_cn: list[str] | None = None) -> dict:
    body_en = list(body_en or BODY_EN)
    step3_en = list(step3_en or STEP3_EN)
    body_cn = list(body_cn or BODY_CN)
    opinions = []
    for idx, block_id in enumerate(block_ids[1:], start=1):
        if idx == 1:
            opinions += [
                {"id": f"{block_id}:S01:1", "block_id": block_id, "sent_no": 1, "e_id": "E1",
                 "code": "1.1.1", "layer": 1, "severity": "redline", "reason": "1.1.1 原意完整性",
                 "note": "改为 plain English", "problem_span": "simple English",
                 "before": step3_en[0], "after": body_en[0], "apply_result": "applied",
                 "requires_explicit": True, "patch_rejected": False},
                {"id": f"{block_id}:S01:2", "block_id": block_id, "sent_no": 1, "e_id": "E1",
                 "code": "4.1.2", "layer": 4, "severity": "hint", "reason": "4.1.2 术语表遵循",
                 "note": "术语统一", "problem_span": "basic idea",
                 "before": step3_en[0], "after": body_en[0], "apply_result": "applied",
                 "requires_explicit": False, "patch_rejected": False},
            ]
        if idx == 2:
            opinions.append(
                {"id": f"{block_id}:S01:1", "block_id": block_id, "sent_no": 1, "e_id": "E1",
                 "code": "1.1.3", "layer": 1, "severity": "redline", "reason": "1.1.3 语义完整",
                 "note": "目标片段重复，补丁被拦截", "problem_span": "fixes the word",
                 "before": step3_en[1], "after": body_en[1], "apply_result": "guard_rejected",
                 "requires_explicit": True, "patch_rejected": True},
            )
        if idx == 3:
            opinions.append(
                {"id": f"{block_id}:S01:1", "block_id": block_id, "sent_no": 1, "e_id": "E1",
                 "code": "2.2.1", "layer": 2, "severity": "normal", "reason": "2.2.1 翻译腔检测",
                 "note": "保持自然", "problem_span": "stays short",
                 "before": step3_en[2], "after": body_en[2], "apply_result": "applied",
                 "requires_explicit": False, "patch_rejected": False},
            )
    blocks = [{
        "id": block_ids[0], "source_id": None, "seq": 0, "kind": "title",
        "cn": "章一", "en_step3": "Chapter One", "en": "Chapter One", "en_spans": [],
        "cn_sentences": ["章一"], "en_sentences": ["Chapter One"],
        "groups": [{"cn_ids": [1], "en_ids": [1], "cn_text": "章一",
                    "en_text": "Chapter One", "status": "exact", "ratio": "1:1"}],
        "align_status": "ok", "align_reason": None, "origin_page": 1,
        "fingerprint": sha256_text("章一")[:12], "output_version": "ov-title",
        "opinions": [],
    }]
    for idx, block_id in enumerate(block_ids[1:], start=1):
        block_ops = [op for op in opinions if op["block_id"] == block_id]
        blocks.append({
            "id": block_id,
            "source_id": f"[[P{idx:04d}:{sha256_text(body_cn[idx-1])[:12]}]]",
            "seq": idx, "kind": "body",
            "cn": body_cn[idx - 1], "en_step3": step3_en[idx - 1], "en": body_en[idx - 1],
            "en_spans": [],
            "cn_sentences": [body_cn[idx - 1]],
            "en_sentences": [body_en[idx - 1]],
            "groups": [{"cn_ids": [1], "en_ids": [1], "cn_text": body_cn[idx - 1],
                        "en_text": step3_en[idx - 1], "status": "exact", "ratio": "1:1"}],
            "align_status": "ok", "align_reason": None,
            "origin_page": idx + 1, "fingerprint": sha256_text(body_cn[idx-1])[:12],
            "output_version": f"ov-{idx}", "opinions": block_ops,
        })
    file_sha = sha256_text(step4.read_text(encoding="utf-8"))
    cert_obj = json.loads(cert.read_text(encoding="utf-8"))
    return {
        "track": track,
        "book": {"slug": book, "name": "测试书", "mode": "volume"},
        "unit": {
            "unit_id": block_ids[0].split("-")[0], "volume": "卷一", "name": "章一",
            "label": "卷一·章一", "candidate": candidate, "structure_revision": 2,
            "step4_path": str(step4), "step3_path": str(step3), "review_json": str(review),
            "cert_sha256": sha256_text(cert.read_text(encoding="utf-8")),
            "step4_sha256": file_sha,
            "human_review": bool(cert_obj.get("human_review")),
            "output_version": "ov-title", "title": "Chapter One",
        },
        "source": {"sha256": cert_obj.get("source_sha256", ""), "paragraphs": len(body_cn),
                   "current_sha256": cert_obj.get("source_sha256", "")},
        "blocks": blocks,
        "opinions": opinions,
        "glossary": [{"term": "章一", "expected": "Chapter One", "applied": True,
                      "block_ids": [block_ids[0]], "note": "", "suspect_spelling": False}],
        "contract": [
            {"key": "cert_source", "ok": True, "message": ""},
            {"key": "cert_file", "ok": True, "message": ""},
            {"key": "cert_ids", "ok": True, "message": ""},
            {"key": "counts", "ok": True, "message": ""},
            {"key": "source_drift", "ok": True, "message": ""},
        ],
        "warnings": [],
    }


def build_scenario(root: Path, *, with_candidates: bool = False,
                   with_sha_sums: bool = False, body_count: int = 3) -> dict:
    """在 root 下生成一套可读写的完整夹具批次，返回工作区数据与路径。

    body_count > 3 时按 long_bodies 合成更长的章（千块压测用）；默认行为不变。
    """
    pipeline = root
    (pipeline / "3-基础设施" / "src").mkdir(parents=True, exist_ok=True)
    (pipeline / "3-基础设施" / "books").mkdir(parents=True, exist_ok=True)
    (pipeline / "3-基础设施" / "src" / "run.py").write_text('APP_VERSION = "V0.3.2"\n')
    (pipeline / "3-基础设施" / "src" / "manual_revision.py").write_text("")
    (pipeline / "1-待译文章" / "测试书").mkdir(parents=True, exist_ok=True)
    pdf = pipeline / "1-待译文章" / "测试书" / "原书.pdf"
    pdf.write_bytes(b"%PDF-1.4\n% fixture\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n")

    container = "6-测试和对比" if with_candidates else "7-成果输出"
    batch = pipeline / container / ("20261101-测试书-测试" if with_candidates
                                    else "20261101-测试书-正式")
    unit_dir = batch / "卷一" / "章一"
    unit_dir.mkdir(parents=True, exist_ok=True)
    (batch / "json").mkdir(parents=True, exist_ok=True)

    body_cn, body_en_base, step3_texts = long_bodies(body_count)
    # P0001 是标题，其后 body_count 个正文块；默认 3 段时与最初的 P0001–P0004 完全一致。
    block_ids = [f"U01-P{i:04d}" for i in range(1, body_count + 2)]
    step3 = unit_dir / "章一-第3步-易读性-20261101.md"
    step3_text = "# Chapter One\n\n" + "\n\n".join(step3_texts) + "\n"
    atomic_write_text(step3, step3_text)

    candidates = ("A", "B", "C") if with_candidates else ("",)
    paths = {}
    workspaces = {}
    for cand in candidates:
        suffix = f"-{cand}" if cand else ""
        step4 = unit_dir / f"章一-第4步-AI初审{suffix}-20261101.md"
        body_en = list(body_en_base)
        if cand:
            body_en[0] = body_en[0] + f" (candidate {cand})"
        body = ("# Chapter One\n\n" + "\n\n".join(body_en)
                + "\n\n---\n\n## AI初审意见\n\n### 1. 句2｜1.1.1 原意完整性\n\n"
                  "- **审前**：simple English\n- **审后**：plain English\n")
        atomic_write_text(step4, body)
        cert = Path(str(step4) + ".alignment.json")
        source_ids = [f"[[P{i:04d}:{sha256_text(body_cn[i-1])[:12]}]]" for i in range(1, body_count + 1)]
        source_sha = sha256_text(json.dumps(body_cn, ensure_ascii=False, separators=(",", ":")))
        cert_obj = {
            "schema": 1, "kind": "aligned_output", "source_sha256": source_sha,
            "file_sha256": sha256_text(body), "source_ids": source_ids,
            "upstream": str(step3), "upstream_sha256": sha256_text(step3_text),
            "basis": "fixture", "at": "2026-11-01T10:00:00",
        }
        atomic_write_text(cert, json.dumps(cert_obj, ensure_ascii=False, indent=2))
        review = batch / "json" / f"step4-review-卷一__章一{suffix}-20261101.json"
        atomic_write_text(review, json.dumps(_review_payload(block_ids, guard=True, body_cn=body_cn,
                                                             body_en=body_en, step3_en=step3_texts),
                                             ensure_ascii=False, indent=2))
        paths[cand] = {"step4": step4, "cert": cert, "review": review}
        workspaces[cand] = _workspace(
            step4=step4, step3=step3, cert=cert, review=review,
            block_ids=block_ids, candidate=cand, body_en=body_en, step3_en=step3_texts,
            body_cn=body_cn,
        )
    if with_sha_sums:
        (batch / "SHA256SUMS.txt").write_text("fixture\n")

    chosen = "A" if with_candidates else ""
    return {
        "root": root,
        "pipeline": pipeline,
        "batch": batch,
        "unit_dir": unit_dir,
        "paths": paths,
        "block_ids": block_ids,
        "workspace": workspaces[chosen],
        "workspaces": workspaces,
        "books": _book_catalog(root),
        "batch_kind": "test" if with_candidates else "production",
        "unit_id": "卷一/章一",
    }
