#!/usr/bin/env python3
"""在流水线虚拟环境内运行的只读桥接器（Engine Gateway 的子进程入口）。

设计约束（WBS 0.3/0.4）：
  * 只读：绝不写批次目录、台账与源稿；
  * 不做解析发明：切句、去 <u>、句组校验、术语解析一律调用流水线公开函数；
  * 单次进程单次请求，stdout 只输出一个 JSON 信封，其余输出全部重定向到 stderr；
  * 输入输出均为纯 JSON，便于服务端 CLI 与测试直接调用。

用法：
  python bridge_worker.py --request /path/to/request.json
  echo '{"op":"doctor"}' | python bridge_worker.py --request -
"""
from __future__ import annotations

import json
import os
import re
import sys
import traceback
from contextlib import redirect_stdout
from pathlib import Path

MAX_PARAGRAPHS = 4000


def _fail(message: str, *, trace: str = "") -> dict:
    return {"ok": False, "error": message, "trace": trace[-4000:]}


def _read_request() -> dict:
    if "--request" in sys.argv:
        arg = sys.argv[sys.argv.index("--request") + 1]
        raw = sys.stdin.read() if arg == "-" else Path(arg).read_text(encoding="utf-8")
    else:
        raw = sys.stdin.read()
    if not raw.strip():
        raise SystemExit("缺少 JSON 请求")
    return json.loads(raw)


def _setup_path(pipeline_root: str) -> Path:
    src = Path(pipeline_root) / "3-基础设施" / "src"
    if not src.exists():
        raise RuntimeError(f"流水线 src 不存在：{src}")
    sys.path.insert(0, str(src))
    return src


def _version(src: Path) -> str:
    text = (src / "run.py").read_text(encoding="utf-8")
    match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else ""


def _set_env(req: dict) -> None:
    book = req.get("book") or ""
    root = req.get("output_root") or ""
    if book:
        os.environ["TRANSLATION_BOOK"] = str(book)
    if root:
        os.environ["TRANSLATION_OUTPUT_ROOT_CLI"] = str(root)
    ledger = req.get("ledger_dir") or ""
    if ledger:
        os.environ["TRANSLATION_LEDGER_DIR"] = str(ledger)
    elif req.get("mode") == "test" and root:
        os.environ["TRANSLATION_LEDGER_DIR"] = str(Path(root) / ".ledger")
    batch_date = req.get("batch_date")
    if batch_date:
        os.environ["KUAILE_BATCH_DATE"] = str(batch_date)


# ---------------- 基础设施模块按需导入 ----------------


def _modules():
    import book_config  # noqa: F401
    import paragraph_alignment as pa  # noqa: F401
    import review_pipeline as rp  # noqa: F401
    import sentence_alignment as sa  # noqa: F401
    import translate_pipeline as tp  # noqa: F401
    return book_config, pa, rp, sa, tp


def op_doctor(src: Path) -> dict:
    info = {"version": _version(src), "pipeline_root": str(src.parents[1]),
            "python": sys.version.split()[0], "modules": {}, "errors": []}
    for name in ("book_config", "review_pipeline", "paragraph_alignment",
                 "sentence_alignment", "translate_pipeline", "manual_revision",
                 "release_gate", "ledger_cli"):
        try:
            __import__(name)
            info["modules"][name] = "ok"
        except Exception as exc:  # noqa: BLE001
            info["modules"][name] = f"error: {exc}"
            info["errors"].append(f"{name}: {exc}")
    try:
        book_config, *_ = _modules()
        info["books"] = len(book_config.BOOKS)
        info["book_slugs"] = sorted(book_config.BOOKS)
    except Exception as exc:  # noqa: BLE001
        info["errors"].append(f"book_config: {exc}")
    return info


def _reference_pdf(pipeline_root: Path, book) -> str:
    intake = getattr(book, "intake", None)
    if not intake:
        return ""
    for attr in ("reference_pdf", "origin_pdf"):
        value = getattr(intake, attr, "") or ""
        if value:
            path = Path(value)
            if not path.is_absolute():
                path = pipeline_root / path
            if path.exists():
                return str(path)
    return ""


def op_books(src: Path) -> dict:
    book_config, _, rp, _, tp = _modules()
    out = []
    for book in book_config.BOOKS.values():
        volumes: dict[str, list[str]] = {}
        try:
            text = book.source_md.read_text(encoding="utf-8")
            parsed, _order = tp.parse_book(text, mode=book.mode)
            for key, vol in parsed.items():
                volumes[key] = [c["name"] for c in vol.get("chapters", [])]
        except Exception:  # noqa: BLE001
            pass
        out.append({
            "slug": book.slug,
            "name": book.name,
            "mode": book.mode,
            "source": str(book.source_md),
            "has_preface": bool(book.has_preface),
            "preface_unit": book.preface_unit or "",
            "default_volume": book.default_volume or "",
            "volumes": volumes,
            "volume_numbers": dict(book.volume_numbers or {}),
            "structure_revision": int(book.ledger.structure_revision) if book.ledger else 0,
            "ledger_dir": str(book.canonical_ledger_dir()),
            "reference_pdf": _reference_pdf(src.parents[1], book),
        })
    return {"books": out}


def _ledger_unit_id(book, volume: str, unit: str) -> str:
    import step_protocol as proto

    records = proto.load_active_records(book)
    units = [r for r in records if r.get("kind") == "unit" and r.get("name") == unit]
    if volume:
        by_vol = [u for u in units if str(u.get("group") or "").startswith(volume)]
        units = by_vol or units
    return str(units[0].get("id") or "") if units else ""


def _batch_candidate(value: str) -> str:
    raw = str(value or "")
    if re.fullmatch(r"[A-Z]", raw):
        return raw
    match = re.search(r"-([A-Z])$", raw)
    return match.group(1) if match else ""


def op_lease(req: dict) -> dict:
    """读取流水线台账租约；只读，不改事件流。"""
    book_config, *_ = _modules()
    book = book_config.current()
    ledger = getattr(book, "ledger", None)
    enabled = bool(ledger and int(getattr(ledger, "structure_revision", 0) or 0) > 0)
    out = {"enabled": enabled, "active": False, "unit_id": "", "lease": None}
    if not enabled:
        return out
    uid = ""
    try:
        uid = _ledger_unit_id(book, req.get("volume") or "", req["unit"])
    except Exception as exc:  # noqa: BLE001
        # 读不到台账就无法证明无人持租约：返回 error，让门禁拒绝写入。
        out["error"] = f"台账单元读取失败：{exc}"
        return out
    out["unit_id"] = uid
    if not uid:
        return out
    path = book.events_path()
    if not path.exists():
        return out
    import ledger_events as lev

    wanted = _batch_candidate(req.get("candidate") or "")
    lease = None
    for event in lev.read_events(path):
        if event.get("action") != "lease" or event.get("unit") != uid:
            continue
        have = _batch_candidate(event.get("batch") or "")
        if wanted and have and wanted != have:
            continue
        lease = event
    if not lease:
        return out
    expires = lease.get("expires") or ""
    active = True
    if expires:
        from datetime import datetime

        try:
            deadline = datetime.fromisoformat(expires)
            active = deadline > datetime.now(deadline.tzinfo)
        except ValueError:
            active = False
    out["active"] = active
    out["lease"] = {key: lease.get(key) for key in
                    ("eid", "batch", "gen", "expires", "structure_revision")}
    return out


def op_validate_refresh(req: dict) -> dict:
    """只读复算 refresh() 的整卷验收循环，在写盘前报告所有章节问题。"""
    book_config, pa, rp, _, tp = _modules()
    import release_gate as rg

    volume = req.get("volume") or ""
    unit = req["unit"]
    candidate = req.get("candidate") or ""
    book = book_config.current()
    problems: list[str] = []
    try:
        if volume:
            volumes, _ = tp.parse_book(tp.INPUT_MD.read_text(encoding="utf-8"),
                                       mode=book.mode)
            vol = volumes.get(volume)
            if not vol or not vol.get("chapters"):
                return {"ok": False, "problems": ["源稿无此卷或无章节"]}
            units = [(c["name"], list(rp.current_source_paragraphs(volume, c["name"]) or []))
                     for c in vol["chapters"]]
        else:
            cn = list(rp.current_source_paragraphs(None, unit) or [])
            if not cn:
                return {"ok": False, "problems": ["独立单元无当前中文源段"]}
            units = [(unit, cn)]
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "problems": [f"刷新范围解析失败：{exc}"]}

    found = {name: rg.discover_candidates(rp.current_unit_dir(volume, name), name)
             for name, _cn in units}
    if candidate:
        candidates = [candidate]
    else:
        candidates = sorted({c for values in found.values() for c in values if c})
        if any(None in values for values in found.values()):
            candidates.append(None)
    if not candidates:
        problems.append("当前任务目录无候选产物")
    for cand in candidates:
        for name, cn in units:
            if cand not in found[name]:
                problems.append(f"{name} 缺候选{cand or '单路'}")
                continue
            directory = rp.current_unit_dir(volume, name)
            try:
                s3 = rp.find_step3(directory, name, cand=cand)
                s4 = rp.find_step4_md(volume, name, cand=cand)
                if s3 is None or s4 is None or s4.parent.resolve() != directory.resolve():
                    problems.append(f"{name} 缺本批次 step3/step4")
                    continue
                cert = pa.verify_output(s4, cn)
                if cert.get("upstream") != str(s3.resolve()):
                    problems.append(f"{name} 最新 step3 与 step4 绑定不一致")
                    continue
                pa.read(s3, cn, tp._step_body_before_footer(
                    s3.read_text(encoding="utf-8"), 3))
                body = rp.step4_body_clean(s4.read_text(encoding="utf-8"))
                parts = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
                if not parts or not re.fullmatch(r"# [^\n]+", parts[0]):
                    problems.append(f"{name} 裁决稿缺独立一级英文标题")
                    continue
                if any(re.search(r"^\s*(?:#|>|\[\[P|<<<)|^\s*---\s*$", p, re.M)
                       for p in parts[1:]):
                    problems.append(f"{name} 裁决稿正文夹有标题/标记")
                    continue
                if len(parts) - 1 != len(cn):
                    problems.append(f"{name} 当前 step4 段落覆盖不全")
            except Exception as exc:  # noqa: BLE001
                problems.append(f"{name} 校验失败：{exc}")
    return {"ok": not problems, "problems": problems}


# ---------------- 单元读取 ----------------


def _split_parts(text: str, *, strip_markers: bool = True):
    if strip_markers:
        try:
            import step_protocol as proto
            text = proto.MARK_RE.sub("", text)
        except Exception:  # noqa: BLE001
            text = re.sub(r"^\[\[(?:[A-Z0-9]+-)?P\d+(?:\.\d+)*:[0-9a-f]+\]\]\s*$",
                          "", text, flags=re.M)
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _md_candidates(chap_dir: Path, unit_name: str) -> list[dict]:
    out = []
    if not chap_dir.exists():
        return out
    pattern = re.compile(rf"^{re.escape(unit_name)}-第4步-AI初审-(?:([A-Z])-)?(\d{{8}})\.md$")
    for path in chap_dir.glob(f"{unit_name}-第4步-AI初审-*.md"):
        match = pattern.match(path.name)
        if not match:
            continue
        out.append({"path": path, "candidate": match.group(1) or "",
                    "date": match.group(2), "mtime": path.stat().st_mtime})
    out.sort(key=lambda item: (item["date"], item["mtime"]))
    return out


def _pick_step4(volume: str, unit: str, candidate: str | None, chap_dir: Path):
    cands = _md_candidates(chap_dir, unit)
    if not cands:
        return None
    if candidate:
        hit = [c for c in cands if c["candidate"] == candidate]
        return hit[-1] if hit else None
    plain = [c for c in cands if not c["candidate"]]
    return (plain or cands)[-1]


def _review_json(output_root: Path, volume: str, unit: str, candidate: str | None):
    json_dir = output_root / "json"
    if not json_dir.exists():
        return None
    tag = re.compile(
        rf"^step4-review-{re.escape(volume)}__{re.escape(unit)}"
        r"(?:-([A-Z]))?-(\d{8})\.json$"
    )
    files = []
    for path in json_dir.glob("step4-review-*.json"):
        match = tag.match(path.name)
        if path.is_file() and match and (not candidate or match.group(1) == candidate):
            files.append(path)
    if not files and volume:
        return _review_json(output_root, "", unit, candidate)
    if not files:
        return None
    files.sort(key=lambda p: (p.stat().st_mtime, len(p.name)))
    return files[-1]


def _parse_md_opinions(text: str) -> list[dict]:
    """从 step4 md 的 AI 初审意见区兜底抽取意见（无 review JSON 时）。"""
    if "\n---\n" not in text:
        return []
    tail = text.split("\n---\n", 1)[1]
    items = []
    current = None
    for line in tail.splitlines():
        head = re.match(r"^###\s*(\d+)\.\s*句?(\d+)?\s*[｜|]\s*([0-9.]+)\s*(.*)$", line.strip())
        if head:
            if current:
                items.append(current)
            current = {"sent": int(head.group(2) or 1), "code": head.group(3).strip("."),
                       "reason": (head.group(3) + " " + head.group(4)).strip(),
                       "before": "", "after": "", "note": "", "span": ""}
            continue
        if current is None:
            continue
        m = re.match(r"^[-*]\s*\*\*(审前|审后|问题与修改)\*\*[：:]\s*(.*)$", line.strip())
        if m:
            key, value = m.group(1), m.group(2)
            if key == "审前":
                current["before"] = value
            elif key == "审后":
                current["after"] = value
            else:
                current["note"] = value
    if current:
        items.append(current)
    return items


def _mount_md_opinions(blocks: list[dict], md_opinions: list[dict]) -> list[dict]:
    """无 review JSON 时，把 md 意见挂到「审前」原文唯一出现的那个块。

    找不到或跨块重复（同一片段出现在多个块）时不猜，避免把意见复制到
    其他段落。返回本次实际挂载的意见对象。
    """
    mounted: list[dict] = []
    for op_idx, item in enumerate(md_opinions, start=1):
        before = re.sub(r"</?u>", "", item.get("before") or "").strip()
        probe = before[:48]
        if not probe:
            continue
        matches = [block for block in blocks if probe in (block.get("en") or "")]
        if len(matches) != 1:
            continue
        block = matches[0]
        code = _code(item.get("reason", ""))
        if any(existing.get("code") == code and existing.get("before") == before
               for existing in block["opinions"]):
            continue
        after = re.sub(r"</?u>", "", item.get("after") or "")
        op = {
            "id": f"{block['id']}:MD{op_idx:02d}",
            "block_id": block["id"], "sent_no": item.get("sent"),
            "e_id": f"E{item.get('sent') or 1}", "code": code,
            "layer": int(code.split(".")[0]) if code else 4,
            "severity": "redline" if code in ("1.1.1", "1.1.3") else (
                "normal" if code.startswith(("1.", "2.")) else "hint"
            ),
            "reason": item.get("reason", ""), "note": item.get("note", ""),
            "problem_span": item.get("span", ""), "before": before, "after": after,
            "apply_result": _apply_result(before, after, item.get("span", ""), False),
            "requires_explicit": code in ("1.1.1", "1.1.3"),
            "patch_rejected": False,
        }
        block["opinions"].append(op)
        mounted.append(op)
    return mounted


def _clean(text: str, rp) -> tuple[str, list[list[int]]]:
    plain, spans = rp.strip_u_tags(text)
    return plain, [[int(a), int(b)] for a, b in spans]


def _code(reason: str) -> str:
    match = re.match(r"\s*(\d+\.\d+\.\d+)", reason or "")
    return match.group(1) if match else ""


def _apply_result(before: str, after: str, span: str, rejected: bool) -> str:
    if rejected:
        return "guard_rejected"
    if not after:
        return "pending"
    if after == before:
        return "not_applied"
    if span:
        plain_after = re.sub(r"</?u>", "", after)
        if span.strip() and span.strip() not in plain_after:
            return "applied"
        return "partially_applied"
    return "applied"


def _groups_for(rp, sa, cn_sents: list[str], en_sents: list[str]) -> tuple[list[dict], str]:
    if not cn_sents and not en_sents:
        return [], "pending"
    record = None
    try:
        record = sa.load_cached(rp.sentence_alignment_cache_dir(), cn_sents, en_sents)
    except Exception:  # noqa: BLE001
        record = None
    groups: list[dict] = []
    if record:
        try:
            raw = sa.validate_record(record, cn_sents, en_sents)
            groups = [{"cn_ids": list(g["cn_ids"]), "en_ids": list(g["en_ids"])} for g in raw]
        except Exception:  # noqa: BLE001
            groups = []
    if not groups:
        if cn_sents and en_sents and (len(cn_sents) == 1 or len(en_sents) == 1):
            groups = [{"cn_ids": list(range(1, len(cn_sents) + 1)),
                       "en_ids": list(range(1, len(en_sents) + 1))}]
        elif not cn_sents or not en_sents:
            groups = []
        else:
            return [], "pending"
    status = "grouped" if any(
        len(g["cn_ids"]) > 1 and len(g["en_ids"]) > 1 for g in groups
    ) else "exact"
    return groups, status


def _glossary(pipeline_root: Path) -> list[dict]:
    path = pipeline_root / "4-中间处理-md-files" / "佛教术语表.md"
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    import release_gate as rg
    pairs = rg.glossary_pairs_from_text(text)
    out = []
    for cn, en in pairs:
        options = [piece.strip() for piece in re.split(r"[;,，；]", en) if piece.strip()]
        suspect = bool(re.search(r"(poinson|recieve|seperate|occured)", en, re.I))
        out.append({"cn": cn, "en": en, "options": options, "suspect_spelling": suspect})
    return out


def _load_review(review_path: Path | None) -> dict | None:
    if not review_path:
        return None
    try:
        data = json.loads(review_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            data = {"reviews": data}
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def op_assemble(req: dict) -> dict:
    pipeline_root = Path(req["pipeline_root"])
    output_root = Path(req["output_root"])
    volume = req.get("volume") or ""
    unit = req["unit"]
    candidate = req.get("candidate") or ""
    book_config, pa, rp, sa, tp = _modules()
    book = book_config.current()

    try:
        chap_dir = rp.current_unit_dir(volume, unit) if hasattr(rp, "current_unit_dir") else None
    except Exception:  # noqa: BLE001
        chap_dir = None
    if chap_dir is None:
        chap_dir = (output_root / volume / unit) if volume else (output_root / unit)
    picked = _pick_step4(volume, unit, candidate or None, Path(chap_dir))
    if not picked:
        return _fail(f"找不到 step4 初审稿：{volume}/{unit}（候选 {candidate or '自动'}）")
    step4_path: Path = picked["path"]
    cand_label = picked["candidate"] or candidate or ""

    raw_md = step4_path.read_text(encoding="utf-8")
    body = rp.step4_body_clean(raw_md)
    parts = _split_parts(body)
    if not parts:
        return _fail(f"step4 正文为空：{step4_path}")
    en_title = parts[0].lstrip("#").strip()
    en_bodies = parts[1:]
    if len(en_bodies) > MAX_PARAGRAPHS:
        return _fail(f"段数异常（{len(en_bodies)}），拒绝装配")

    cn_paras: list[str] = []
    source_error = ""
    try:
        cn_paras = list(rp.current_source_paragraphs(volume or None, unit) or [])
    except Exception as exc:  # noqa: BLE001
        source_error = f"当前源段读取失败：{exc}"

    cert_path = Path(str(step4_path) + ".alignment.json")
    cert: dict = {}
    if cert_path.exists():
        try:
            cert = json.loads(cert_path.read_text(encoding="utf-8"))
        except ValueError:
            cert = {}
    step3_value = str(cert.get("upstream") or "").strip()
    step3_path = Path(step3_value) if step3_value else Path()
    step3_parts: list[str] = []
    if step3_value and step3_path.exists():
        step3_parts = _split_parts(rp.step4_body_clean(step3_path.read_text(encoding="utf-8")))
    step3_bodies = step3_parts[1:]
    source_ids = list(cert.get("source_ids") or [])

    review_path = _review_json(output_root, volume, unit, cand_label or None)
    review = _load_review(review_path)
    reviews = list(review.get("reviews") or []) if review else []
    review_by_id = {str(r.get("id")): r for r in reviews if r.get("id")}
    md_opinions = _parse_md_opinions(raw_md) if not reviews else []
    warnings: list[str] = []

    # 批次内真源：review JSON 的 cn 与证书 source_sha256 严格对应；
    # 当前源稿可能在此批次之后变更，故仅作为漂移警告，不覆盖批次内段落。
    use_reviews = bool(reviews) and len(reviews) == len(en_bodies) + 1
    if reviews and not use_reviews:
        warnings.append(
            f"review JSON 段数（{len(reviews)}）与 step4 段数（{len(en_bodies) + 1}）不一致，退回 step4 正文配对"
        )
    if use_reviews:
        body_cns = [str(r.get("cn") or "") for r in reviews[1:]]
    elif cn_paras:
        body_cns = cn_paras[: len(en_bodies)]
    else:
        body_cns = [""] * len(en_bodies)

    # 台账记录（块 ID、页码与源段指纹）
    ledger_unit_blocks: list[dict] = []
    # 只有批次本身带台账证据（review 记录含 U 块 ID 或批次内有 .ledger）才走台账轨，
    # 避免把「书目已启用台账」误套到台账启用之前生成的旧批次上。
    ledger_hint = any(str(r.get("id") or "").startswith("U") for r in reviews) \
        or (output_root / ".ledger").exists()
    ledger_on = False
    try:
        import step_protocol as proto
        ledger_on = bool(ledger_hint and proto.ledger_runtime_on(book))
        if ledger_on:
            records = proto.load_active_records(book)
            units = [r for r in records if r.get("kind") == "unit"]
            match = [u for u in units if u.get("name") == unit]
            if volume:
                by_vol = [u for u in match if str(u.get("group") or "").startswith(volume)]
                match = by_vol or match
            if match:
                uid = match[0].get("id")
                ledger_unit_blocks = sorted(
                    [b for b in records if b.get("kind") == "block" and b.get("unit") == uid],
                    key=lambda b: int(b.get("seq") or 0),
                )
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        warnings.append(f"台账读取失败：{exc}")

    title_record = next((b for b in ledger_unit_blocks if b.get("type") == "title"), None)
    body_records = [b for b in ledger_unit_blocks if b.get("type") == "body"]
    if ledger_on and len(body_records) != len(en_bodies):
        warnings.append(
            f"台账正文块数（{len(body_records)}）与 step4 段数（{len(en_bodies)}）不一致，按序配对"
        )

    blocks: list[dict] = []
    all_opinions: list[dict] = []

    def build_block(idx: int, *, kind: str, cn: str, en_raw: str, en3_raw: str,
                    record: dict | None, review_item: dict,
                    source_id: str | None) -> dict:
        en_clean, spans = _clean(en_raw, rp)
        en3_clean, _ = _clean(en3_raw, rp) if en3_raw else ("", [])
        if record:
            block_id = str(record.get("id"))
            origin_page = record.get("origin_page")
            fingerprint = str(record.get("fp") or "")
        elif review_item.get("id"):
            block_id = str(review_item.get("id"))
            origin_page = None
            fingerprint = pa.digest(cn)[:12]
        else:
            block_id = f"P{idx:04d}"
            origin_page = None
            fingerprint = pa.digest(cn)[:12]
        if kind == "title":
            cn_sents = [cn] if cn else []
        elif record and record.get("sentences"):
            cn_sents = [s.get("text", "") for s in record.get("sentences") or []]
        else:
            cn_sents = rp.split_cn_sentences(cn) if cn else []
        sent_items = review_item.get("sentences") or []
        if sent_items:
            en3_sents = [s.get("en_step3", "") for s in sent_items]
        else:
            en3_sents = rp.split_en_sentences(en3_clean) if en3_clean else []
        en_current_sents = rp.split_en_sentences(en_clean) if en_clean else []
        groups, group_status = _groups_for(rp, sa, cn_sents, en_current_sents)
        align_status = "pending" if group_status == "pending" else "ok"
        if len(en3_sents) != len(en_current_sents):
            align_status = "pending"
        if kind == "body" and not cn_sents:
            align_status = "pending"
        # 草稿基线必须来自当前磁盘 Step4 + 证书，而不是 review JSON 里可能陈旧的
        # output_version；否则落稿后重开单元会拿旧版本号继续写。
        output_version = unit_version
        opinions = []
        for sent_no, sent in enumerate(sent_items, start=1):
            for op_idx, opinion in enumerate(sent.get("opinions") or [], start=1):
                code = _code(opinion.get("reason", ""))
                rejected = bool(opinion.get("patch_rejected"))
                apply_result = _apply_result(
                    sent.get("en_step3", ""), sent.get("en_revised", ""),
                    opinion.get("problem_span", ""), rejected,
                )
                op = {
                    "id": f"{block_id}:S{sent_no:02d}:{op_idx}",
                    "block_id": block_id,
                    "sent_no": sent_no,
                    "e_id": f"E{sent_no}",
                    "code": code,
                    "layer": int(code.split(".")[0]) if code else 4,
                    "severity": "redline" if rejected or code in ("1.1.1", "1.1.3") else (
                        "normal" if code.startswith(("1.", "2.")) else "hint"
                    ),
                    "reason": opinion.get("reason", ""),
                    "note": opinion.get("note", ""),
                    "problem_span": opinion.get("problem_span", ""),
                    "before": sent.get("en_step3", ""),
                    "after": sent.get("en_revised", ""),
                    "apply_result": apply_result,
                    "requires_explicit": bool(rejected or code in ("1.1.1", "1.1.3")),
                    "patch_rejected": rejected,
                }
                opinions.append(op)
                all_opinions.append(op)
        return {
            "id": block_id,
            "source_id": source_id,
            "seq": idx,
            "kind": kind,
            "cn": cn,
            "en_step3": en3_clean,
            "en": en_clean,
            "en_spans": spans,
            "cn_sentences": cn_sents,
            "en_sentences": en_current_sents,
            "groups": [
                {
                    "cn_ids": g["cn_ids"], "en_ids": g["en_ids"],
                    "cn_text": "".join(cn_sents[i - 1] for i in g["cn_ids"] if 0 < i <= len(cn_sents)),
                    "en_text": " ".join(en_current_sents[i - 1] for i in g["en_ids"]
                                          if 0 < i <= len(en_current_sents)),
                    "step3_en_text": " ".join(en3_sents[i - 1] for i in g["en_ids"]
                                               if 0 < i <= len(en3_sents)),
                    "status": "grouped" if len(g["cn_ids"]) > 1 and len(g["en_ids"]) > 1 else "exact",
                    "ratio": f"{len(g['cn_ids'])}:{len(g['en_ids'])}",
                }
                for g in groups
            ],
            "align_status": align_status,
            "align_reason": None if align_status == "ok" else "句级对齐待核验",
            "origin_page": origin_page,
            "fingerprint": fingerprint,
            "output_version": output_version,
            "opinions": opinions,
        }

    actual_step4_digest = pa.file_digest(step4_path)
    actual_cert_digest = pa.file_digest(cert_path) if cert_path.exists() else ""
    unit_version = actual_step4_digest[:12] + (
        ":" + actual_cert_digest[:12] if actual_cert_digest else "")
    title_review = reviews[0] if use_reviews else {}
    title_cn = (title_review.get("cn") or (title_record.get("text") if title_record else "") or unit)
    # 标题以磁盘 Step4 正文为准；review JSON 只在磁盘标题为空时兜底。
    title_en = en_title or title_review.get("en") or ""
    title_en3 = step3_parts[0].lstrip("#").strip() if step3_parts else title_en
    blocks.append(build_block(
        0, kind="title", cn=str(title_cn), en_raw=str(title_en), en3_raw=title_en3,
        record=title_record, review_item=title_review,
        source_id=(title_review.get("source_id") or None),
    ))

    for i, en in enumerate(en_bodies):
        record = body_records[i] if i < len(body_records) else None
        if use_reviews:
            review_item = reviews[i + 1]
        else:
            keys = [str((record or {}).get("id") or ""), f"P{i + 1:04d}"]
            review_item = next((review_by_id[key] for key in keys if key in review_by_id), {})
            if not review_item and i + 1 < len(reviews):
                candidate_review = reviews[i + 1]
                expected_cn = body_cns[i] if i < len(body_cns) else ""
                if not expected_cn or not candidate_review.get("cn") or candidate_review.get("cn") == expected_cn:
                    review_item = candidate_review
        cn = body_cns[i] if i < len(body_cns) else ""
        en3 = step3_bodies[i] if i < len(step3_bodies) else ""
        if not en3 and review_item.get("sentences"):
            en3 = " ".join(s.get("en_step3", "") for s in review_item["sentences"])
        source_id = review_item.get("source_id") or (source_ids[i] if i < len(source_ids) else None)
        if not source_id and record:
            source_id = f"[[{record.get('id')}:{record.get('fp')}]]"
        blocks.append(build_block(
            i + 1, kind="body", cn=cn, en_raw=en, en3_raw=en3,
            record=record, review_item=review_item, source_id=source_id,
        ))

    # 术语命中
    hits: dict[str, dict] = {}
    try:
        pairs = _glossary(pipeline_root)
    except Exception as exc:  # noqa: BLE001
        pairs = []
        warnings.append(f"术语表读取失败：{exc}")
    for pair in pairs:
        for block in blocks:
            if not block["cn"] or pair["cn"] not in block["cn"]:
                continue
            lowered = block["en"].lower()
            applied = any(opt.lower() in lowered for opt in pair["options"])
            item = hits.setdefault(pair["cn"], {
                "term": pair["cn"], "expected": pair["en"],
                "applied": applied, "block_ids": [],
                "suspect_spelling": pair["suspect_spelling"],
                "note": "术语表自身疑似拼写异常" if pair["suspect_spelling"] else "",
            })
            item["applied"] = item["applied"] and applied
            if block["id"] not in item["block_ids"]:
                item["block_ids"].append(block["id"])

    if md_opinions:
        all_opinions.extend(_mount_md_opinions(blocks, md_opinions))

    contract = []
    batch_source_sha = pa.digest(body_cns) if body_cns else ""
    if cert:
        contract.append({
            "key": "cert_source",
            "ok": cert.get("source_sha256") == batch_source_sha,
            "message": "" if cert.get("source_sha256") == batch_source_sha
            else "证书绑定的中文源与批次段落指纹不一致",
        })
        file_sha = pa.file_digest(step4_path)
        contract.append({
            "key": "cert_file",
            "ok": cert.get("file_sha256") == file_sha,
            "message": "" if cert.get("file_sha256") == file_sha else "step4 文件在证书之后被改动过",
        })
        upstream_value = str(cert.get("upstream") or "")
        upstream_sha = str(cert.get("upstream_sha256") or "")
        if upstream_value:
            upstream_path = Path(upstream_value)
            upstream_ok = bool(upstream_path.exists()
                               and pa.file_digest(upstream_path) == upstream_sha)
            contract.append({
                "key": "cert_upstream",
                "ok": upstream_ok,
                "message": "" if upstream_ok else "上游 Step3 已改动或缺失，证书不再可信",
            })
        else:
            contract.append({
                "key": "cert_upstream", "ok": False,
                "message": "证书未记录上游 Step3 指纹，无法校验",
            })
        contract.append({
            "key": "cert_ids",
            "ok": len(source_ids) == len(body_cns),
            "message": "" if len(source_ids) == len(body_cns) else "证书源段编号数与正文段数不一致",
        })
    else:
        contract.append({"key": "cert", "ok": False, "message": "缺少 .alignment.json 对应证书"})
    contract.append({
        "key": "counts",
        "ok": len(en_bodies) == len(body_cns),
        "message": "" if len(en_bodies) == len(body_cns)
        else f"段数不一致：英文 {len(en_bodies)} / 中文 {len(body_cns)}",
    })
    drift = bool(cn_paras) and cn_paras != body_cns
    contract.append({
        "key": "source_drift",
        "ok": not drift,
        "message": "" if not drift else "当前源稿段落与批次内核定源段不同（源稿可能在批次之后变更）",
    })
    if drift:
        warnings.append("检测到源稿漂移：当前源段与批次内 review 记录的源段不一致，落稿前须确认批次有效性")
    if source_error:
        warnings.append(source_error)

    return {
        "track": "ledger" if ledger_on else "legacy",
        "book": {"slug": book.slug, "name": book.name, "mode": book.mode},
        "unit": {
            "unit_id": (ledger_unit_blocks[0].get("unit") if ledger_unit_blocks else ""),
            "volume": volume,
            "name": unit,
            "label": f"{volume}·{unit}" if volume else unit,
            "candidate": cand_label,
            "structure_revision": int(book.ledger.structure_revision) if book.ledger else 0,
            "step4_path": str(step4_path),
            "step3_path": str(step3_path) if step3_value and step3_path.exists() else "",
            "review_json": str(review_path) if review_path else "",
            "cert_sha256": actual_cert_digest,
            "step4_sha256": actual_step4_digest,
            "ledger_events_sha256": (
                pa.file_digest(book.events_path())
                if ledger_on and book.events_path().exists() else ""),
            "human_review": bool(cert.get("human_review")) if cert else False,
            "output_version": blocks[0]["output_version"] if blocks else "",
            "title": en_title,
        },
        "source": {"sha256": batch_source_sha, "paragraphs": len(body_cns),
                   "current_sha256": pa.digest(cn_paras) if cn_paras else ""},
        "blocks": blocks,
        "opinions": all_opinions,
        "glossary": list(hits.values())[:300],
        "contract": contract,
        "warnings": warnings,
    }


def op_glossary(req: dict) -> dict:
    return {"pairs": _glossary(Path(req["pipeline_root"]))}


def op_text(req: dict) -> dict:
    _, _, rp, _, _ = _modules()
    action = req.get("action")
    text = req.get("text") or ""
    if action == "split_cn":
        return {"sentences": rp.split_cn_sentences(text)}
    if action == "split_en":
        return {"sentences": rp.split_en_sentences(text)}
    if action == "normalize":
        return {"text": rp.normalize_english_quotes(text),
                "balanced": rp.balance_u_tags(text)}
    if action == "strip_u":
        plain, spans = rp.strip_u_tags(text)
        return {"text": plain, "spans": [[int(a), int(b)] for a, b in spans]}
    if action == "diff_spans":
        spans = rp.diff_underline_spans(req.get("old", ""), req.get("new", ""))
        return {"spans": [[int(a), int(b)] for a, b in spans]}
    if action == "diff_underline":
        return {"text": rp.apply_md_underlines(
            req.get("new", ""),
            [[int(a), int(b)] for a, b in rp.diff_underline_spans(req.get("old", ""), req.get("new", ""))],
        )}
    return _fail(f"未知 text action: {action}")


def main() -> int:
    try:
        req = _read_request()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps(_fail(f"请求解析失败：{exc}")))
        return 2
    try:
        src = _setup_path(req["pipeline_root"])
        _set_env(req)
        with redirect_stdout(sys.stderr):
            op = req.get("op")
            if op == "doctor":
                data = op_doctor(src)
            elif op == "books":
                data = op_books(src)
            elif op == "lease":
                data = op_lease(req)
            elif op == "validate_refresh":
                data = op_validate_refresh(req)
            elif op == "assemble":
                data = op_assemble(req)
            elif op == "glossary":
                data = op_glossary(req)
            elif op == "text":
                data = op_text(req)
            else:
                data = _fail(f"未知 op: {op}")
        if isinstance(data, dict) and data.get("ok") is False:
            print(json.dumps(data, ensure_ascii=False))
            return 1
        print(json.dumps({"ok": True, "data": data}, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps(_fail(str(exc), trace=traceback.format_exc()), ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())