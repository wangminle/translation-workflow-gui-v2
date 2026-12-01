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

import importlib
import json
import os
import re
import sys
import traceback
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any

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
    text = str(src)
    if text not in sys.path:
        sys.path.insert(0, text)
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


# 常驻进程首次导入书目配置时的 books/*.toml 指纹；变化后在进程内重载，
# 否则 BOOKS 与 current() 缓存会一直停在首次导入的版本（R-05 写前检查会误判）。
_BOOK_CONFIG_SIGNATURE: tuple | None = None


def _file_signature(path: Path) -> tuple:
    try:
        stat = path.stat()
    except OSError:
        return (str(path), "missing")
    return (str(path), stat.st_mtime_ns, stat.st_size)


def _book_config_signature(books_dir: Path) -> tuple:
    """书目主 TOML 与其 ``<slug>/`` 覆盖目录的 (mtime, size) 指纹。"""
    signature: list[tuple] = []
    try:
        tomls = sorted(books_dir.glob("*.toml"))
    except OSError:
        return ()
    for path in tomls:
        signature.append(_file_signature(path))
        extra_dir = books_dir / path.stem
        if extra_dir.is_dir():
            signature.extend(_file_signature(p) for p in sorted(extra_dir.glob("*.toml")))
    return tuple(signature)


def _refresh_book_config(pinned_book: str = "") -> None:
    """书目配置变化后重载 book_config；失败保留旧配置，下次请求再试。

    若常驻进程已绑定某本书（pinned_book），重载后若该书不存在或 book_config.reload()
    把 TRANSLATION_BOOK 静默回落成了默认书，必须报错阻止跨书串台（R-01）。
    """
    global _BOOK_CONFIG_SIGNATURE
    module = sys.modules.get("book_config")
    if module is None:
        return
    books_dir = getattr(module, "BOOKS_DIR", None)
    if books_dir is None:
        return
    signature = _book_config_signature(Path(books_dir))
    if signature == _BOOK_CONFIG_SIGNATURE:
        return
    book_env = getattr(module, "BOOK_ENV", "TRANSLATION_BOOK")
    prev_env = os.environ.get(book_env)
    try:
        reload_fn = getattr(module, "reload", None)
        if callable(reload_fn):
            reload_fn()
        else:  # 旧版流水线没有 reload()：直接重载模块，至少刷新 BOOKS。
            importlib.reload(module)
    except (Exception, SystemExit) as exc:  # noqa: BLE001
        # 配置可能正写到一半或刚写坏（book_config 用 SystemExit 报配置错误）：
        # 保留旧配置继续服务，下次请求再试，不让常驻桥接进程直接退出。
        if prev_env is not None:
            os.environ[book_env] = prev_env
        print(f"[bridge] 书目配置重载失败：{exc}", file=sys.stderr)
        return
    _BOOK_CONFIG_SIGNATURE = _book_config_signature(Path(books_dir))
    if pinned_book:
        # book_config.reload() 在目标书目被删除/改名时会静默把环境变量改回 DEFAULT_BOOK；
        # 必须立刻拦截，避免常驻进程后续悄悄返回别的书（R-01）。
        lookup = getattr(module, "_lookup", None)
        resolved = lookup(pinned_book) if callable(lookup) else getattr(module, "BOOKS", {}).get(pinned_book)
        if resolved is None:
            os.environ[book_env] = pinned_book
            reset_cache = getattr(module, "reset_cache", None)
            if callable(reset_cache):
                reset_cache()
            raise RuntimeError(f"书目配置变更后找不到当前书目：{pinned_book}")
        if os.environ.get(book_env) != resolved.slug:
            os.environ[book_env] = resolved.slug
            set_book = getattr(module, "set_book", None)
            if callable(set_book):
                set_book(resolved.slug)


def _book_config_files(book) -> list[str]:
    """书目装配实际读取的 TOML：主配置与 ``<slug>/`` 覆盖目录。"""
    getter = getattr(book, "toml_path", None)
    if not callable(getter):
        return []
    try:
        main = Path(getter())
    except (OSError, TypeError, ValueError):
        return []
    files = [str(main)]
    extra_dir = main.parent / main.stem
    if extra_dir.is_dir():
        files.extend(str(p) for p in sorted(extra_dir.glob("*.toml")))
    return files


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
        config_files = _book_config_files(book)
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
            # 装配缓存指纹用：书目 TOML 变化必须让旧装配结果失效。
            "config": config_files[0] if config_files else "",
            "config_files": config_files,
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


# ---------------- 发布门禁辅助（M4：批准投影 / 问题定位 / 交付批次） ----------------


def _is_ledger_book(book) -> bool:
    return bool(book and getattr(book, "ledger", None)
                and int(getattr(book.ledger, "structure_revision", 0) or 0) > 0)


def _delivery_finals(rg, book, key: str) -> tuple[list[Path], list[str]]:
    """当前应当绑定批准的交付文件：台账轨取最新已提交交付批次，旧轨取合订本。"""
    problems: list[str] = []
    if _is_ledger_book(book):
        try:
            finals = [Path(p) for p in rg.discover_ledger_delivery_files(book)]
        except Exception as exc:  # noqa: BLE001
            return [], [f"交付批次异常：{exc}"]
        if not finals:
            problems.append("台账模式无已提交交付批次文件，无法绑定批准指纹")
    else:
        finals = [Path(p) for p in rg.discover_final_files(key)]
        if not finals:
            problems.append("未发现可交付的合订产物")
    return finals, problems


def _file_role(path: Path) -> str:
    name = path.name
    if name.endswith(".manifest.json") or name.endswith(".ledger.json"):
        return "manifest"
    if name.endswith(".md"):
        return "md"
    if name.endswith(".docx"):
        return "docx"
    if name.endswith(".xlsx"):
        return "xlsx"
    return "file"


def _batch_damage(latest: dict) -> list[str]:
    """已提交交付批次自身是否完好：文件与清单同提交登记逐字节一致。空列表 = 完好。

    与 ledger_gates.delivery_gate_for_book 前半段的完整性检查同口径；单独列出来是为了
    把「批次受损」与「台账正常前进导致清单过期」区分开——前者必须人工排查，后者重建即可。
    """
    import ledger_manifest as manifest

    base = Path(latest["_path"]).parent
    damaged: list[str] = []
    if latest.get("purpose") != "delivery":
        damaged.append("最新批次不是正式交付件")
    for role, info in (latest.get("files") or {}).items():
        path = base / ((info or {}).get("name") or role)
        if not path.exists():
            damaged.append(f"批次缺文件 {role}")
        elif manifest.file_sha256(path) != (info or {}).get("sha256"):
            damaged.append(f"批次文件被改动 {role}")
    delivery_mans = [m for m in (latest.get("manifests") or []) if m.get("purpose") == "delivery"]
    if not delivery_mans:
        damaged.append("批次缺少正式交付清单")
    for info in delivery_mans:
        path = base / (info.get("name") or "")
        if not path.exists():
            damaged.append(f"批次清单文件缺失 {info.get('name') or ''}")
        elif manifest.file_sha256(path) != info.get("sha256"):
            damaged.append(f"批次清单被改动 {info.get('name') or ''}")
    return damaged


# 台账正常前进（落稿、补录事件、结构升级）会让已提交交付批次的清单过期。下面这些交付闸门
# 原因只说明「清单落后于台账」，重建批次即可解决；不在此列的原因一律按阻断处理（宁严勿宽）。
# 模式对应 ledger_gates.delivery_gate / delivery_gate_for_book 与
# ledger_artifacts.verify_manifest_against_snap / check_identities 的输出。
DELIVERY_DRIFT_PATTERNS = (
    r"^清单快照与当前状态不一致",
    r"^清单结构版本与活动结构不一致",
    r"^[^:]{1,64}: 产物版本已过期$",
    r"^[^:]{1,64}: 阶段事件已变化$",
    r"^[^:]{1,64}: 状态标签与台账不一致$",
    r"^清单缺行",
    r"^清单行越界",
    r"^[^:]{1,64}: 清单缺该块$",
    r"^[^:]{1,64}: 清单未登记 E 号$",
    r"^[^:]{1,64}: 清单缺行，无法对照台账采用正文$",
    r"^[^:]{1,64}: 清单正文偏离台账采用正文$",
    r"^[^:]{1,64}: 清单中文偏离台账采用正文$",
    r"^MD 与 DOCX 清单 expected_ids 不一致$",
    r"^(缺|多余) ",
)
_DELIVERY_DRIFT_RES = tuple(re.compile(pattern) for pattern in DELIVERY_DRIFT_PATTERNS)


def is_delivery_drift(reason: str) -> bool:
    """这条交付闸门原因是否只是「清单落后于台账」（重建批次即可解决）。"""
    return any(pattern.match(reason or "") for pattern in _DELIVERY_DRIFT_RES)


def _ledger_delivery_state(rg, book, key: str) -> tuple[str, list[str], list[str]]:
    """台账交付证据的状态、交付闸门的全部原因，以及其中重建批次即可解决的那部分。

    ok        最新交付批次与当前台账一致；
    none      还没有任何已提交交付批次；
    stale     批次完好，失败原因全部是「清单落后于台账」——正常落稿、补录事件之后都会如此，
              由工作台生成新批次后重新过闸即可；
    blocked   批次完好，但存在重建解决不了的原因（块未通过 human_review、仍有未关闭问题等），
              必须先处理内容；其中属于清单过期的那部分原因仍可由重建解决；
    corrupt   批次目录或清单受损（缺文件、被改动、不是交付件），必须人工排查，不自动重建。
    """
    import ledger_batch as batch
    import ledger_gates as gates

    try:
        ok, reasons = gates.delivery_gate_for_book(book, volume=key or None)
    except Exception as exc:  # noqa: BLE001
        reason = f"交付闸门异常：{exc}"
        return "corrupt", [reason], []
    if ok:
        return "ok", [], []
    try:
        latest = batch.latest_commit(book.ledger_dir() / "batches", strict=True)
    except batch.BatchError as exc:
        return "corrupt", list(reasons) + [f"交付批次状态异常：{exc}"], []
    if not latest:
        reasons = list(reasons) or ["尚无已提交交付批次"]
        return "none", reasons, reasons
    damaged = _batch_damage(latest)
    if damaged:
        return "corrupt", list(reasons) + damaged, []
    drift = [reason for reason in reasons if is_delivery_drift(reason)]
    state = "stale" if len(drift) == len(reasons) else "blocked"
    return state, list(reasons), drift


def _ledger_evidence_paths(book) -> list[str]:
    """台账轨批准有效性所依赖的证据路径：事件流、活动结构、交付批次目录与最新提交记录。"""
    import ledger_batch as batch

    ledger_dir = book.ledger_dir()
    paths = [str(book.events_path()), str(book.structure_path()), str(ledger_dir / "batches")]
    try:
        latest = batch.latest_commit(ledger_dir / "batches", strict=True)
    except Exception:  # noqa: BLE001
        latest = None
    if latest:
        paths.append(str(latest.get("_path") or ""))
    return [path for path in paths if path]


def op_approval_status(req: dict) -> dict:
    """批准状态实时投影：批准记录登记的文件指纹 ↔ 当前磁盘指纹。

    不缓存、不存布尔值；流水线里这段比对内联在 run_checks 第 4 段，这里按同一规则
    （recorded == current 的字典整体相等）单独投影，供工作台在门禁页与导出前复核。
    """
    book_config, pa, *_ = _modules()
    import release_gate as rg

    book = book_config.current()
    key = str(req["key"])
    finals, problems = _delivery_finals(rg, book, key)
    ledger_track = _is_ledger_book(book)
    ledger_state, ledger_reasons, ledger_regenerable = "legacy", [], []
    evidence: list[str] = []
    if ledger_track:
        ledger_state, ledger_reasons, ledger_regenerable = _ledger_delivery_state(rg, book, key)
        # 台账轨的批准有效性取决于事件流、活动结构与最新交付批次，而不只是批准文件本身；
        # 把这些路径交给服务端纳入缓存指纹，任一字节变化都要重新投影。
        evidence = _ledger_evidence_paths(book)
    current: dict[str, str] = {}
    for path in finals:
        try:
            current[str(path)] = rg.sha256_of(path)
        except OSError as exc:
            problems.append(f"产物不可读：{path.name}（{exc}）")
    ap = rg.approval_path(key)
    out: dict = {
        "key": key, "approval_path": str(ap), "exists": ap.is_file(), "valid": False,
        "approver": "", "basis": "", "date": "", "approval_sha256": "",
        "warnings_at_approval": [], "files": [], "problems": problems,
        "finals": [{"path": p, "role": _file_role(Path(p)), "sha256": current.get(p)}
                   for p in sorted(current)],
        "ledger_track": ledger_track,
        "ledger_state": ledger_state,
        "ledger_reasons": ledger_reasons,
        "ledger_regenerable": ledger_regenerable,
        "evidence": evidence,
    }
    if not out["exists"]:
        out["problems"].append("无人工批准记录：须人工复核后由批准人签收")
        return out
    if ledger_reasons:
        out["problems"].extend(dict.fromkeys(ledger_reasons))
    try:
        out["approval_sha256"] = pa.file_digest(ap)
        rec = json.loads(ap.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        out["problems"].append(f"批准记录损坏（{exc}），须重新批准")
        return out
    out["approver"] = str(rec.get("approver") or "")
    out["basis"] = str(rec.get("basis") or "")
    out["date"] = str(rec.get("date") or "")
    out["warnings_at_approval"] = list(rec.get("warnings_at_approval") or [])
    if not out["approver"].strip() or not out["basis"].strip():
        out["problems"].append("批准记录缺 approver/basis，须重新批准")
    recorded = {str(item["path"]): str(item["sha256"])
                for item in (rec.get("files") or []) if isinstance(item, dict)}
    files = []
    for path in sorted(set(recorded) | set(current)):
        rec_sha = recorded.get(path)
        cur_sha = current.get(path)
        files.append({"path": path, "role": _file_role(Path(path)), "sha256": rec_sha or "",
                      "current_sha256": cur_sha or "",
                      "ok": bool(rec_sha) and rec_sha == cur_sha})
    out["files"] = files
    missing = sorted(p for p in recorded if p not in current)
    changed = sorted(p for p in recorded if p in current and current[p] != recorded[p])
    added = sorted(p for p in current if p not in recorded)
    if missing:
        out["problems"].append("批准后产物被删除或移走：" + "、".join(Path(p).name for p in missing[:5]))
    if changed:
        out["problems"].append("批准后产物被改动：" + "、".join(Path(p).name for p in changed[:5]))
    if added:
        out["problems"].append("批准后新增了产物：" + "、".join(Path(p).name for p in added[:5]))
    out["valid"] = not out["problems"]
    return out


def op_locate_issues(req: dict) -> dict:
    """把一份 Step4 的结构问题定位到正文段序号（服务端再映射为块 ID）。"""
    _, _, rp, _, _ = _modules()
    import md_structure_check as msc

    path = Path(req["step4_path"])
    body = rp.step4_body_clean(path.read_text(encoding="utf-8"))
    parts = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
    out = []
    for idx, part in enumerate(parts):
        for item in msc.check_markdown(part):
            text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)
            blocking = ("空 `<u>" in text) or ("`<u>` 不成对" in text)
            out.append({"paragraph": idx, "item": text, "blocking": blocking})
    return {"path": str(path), "paragraphs": len(parts), "issues": out}


def op_verify_docx(req: dict) -> dict:
    """按原顺序严格核对可见正文，不把截断的子串当作完整段落。"""
    from html.parser import HTMLParser

    import markdown
    from docx import Document
    from docx.text.paragraph import Paragraph
    from md2docx import escape_non_emphasis_asterisks

    class TextReader(HTMLParser):
        separators = {"p", "li", "td", "th", "br", "hr", "pre"} | {
            f"h{level}" for level in range(1, 7)}

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts: list[str] = []

        def handle_starttag(self, tag, attrs):
            if tag in self.separators:
                self.parts.append(" ")

        def handle_endtag(self, tag):
            self.handle_starttag(tag, [])

        def handle_data(self, data):
            self.parts.append(data)

    def normalize(text):
        return " ".join(text.split())

    def paragraphs(container):
        for item in container.iter_inner_content():
            if isinstance(item, Paragraph):
                yield item.text
            else:
                for row in item.rows:
                    for cell in row.cells:
                        yield from paragraphs(cell)

    try:
        doc = Document(str(req["docx_path"]))
        actual = [text for p in paragraphs(doc) if (text := normalize(p))]
        source = Path(req["md_path"]).read_text(encoding="utf-8")
        reader = TextReader()
        reader.feed(markdown.markdown(
            escape_non_emphasis_asterisks(source), extensions=["tables", "sane_lists"],
            output_format="html5"))
        reader.close()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "paragraphs": 0, "problems": [f"无法回读源稿或 Word：{exc}"]}
    expected = normalize("".join(reader.parts))
    actual_text = " ".join(actual)
    ok = bool(expected) and actual_text == expected
    return {"ok": ok, "paragraphs": len(actual),
            "expected": sum(bool(line.strip()) for line in source.splitlines()),
            "problems": [] if ok else [
                f"Word 与源稿正文不一致：源稿 {len(expected)} 字符，Word {len(actual_text)} 字符"]}


def op_delivery_commit(req: dict) -> dict:
    """台账轨交付批次：建暂存 → 生成 delivery.md/docx 与清单 → 整批提交。

    流水线没有建暂存目录的 CLI（.roles.json 由 ledger_batch.begin 写），所以这一步
    在桥接进程内按流水线自己的函数顺序完成；不手拼任何事件。
    """
    import argparse

    book_config, *_ = _modules()
    import ledger_artifacts as artifacts
    import ledger_batch as batch
    import ledger_cli as cli
    import ledger_gates as gates
    import ledger_manifest as manifest
    import ledger_status as status

    book = book_config.current()
    if not _is_ledger_book(book):
        return _fail("书目未启用台账，无需交付批次")
    key = str(req["key"])
    batch_id = str(req["batch_id"])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", batch_id):
        return _fail(f"交付批次号不合法：{batch_id}")
    scope = argparse.Namespace(volume=None, chapter=None, ids=None)
    if req.get("kind", "volume") == "volume":
        scope.volume = key
    else:
        scope.chapter = key
    ids = cli._scope_ids(book, scope)
    if not ids:
        return _fail("活动结构台账没有可交付的块")
    root = book.ledger_dir() / "batches"
    work = batch.begin(root, batch_id, roles=["delivery.md", "delivery.docx"])
    pack: dict = {}
    try:
        snap = status.fold_events(book.events_path())
        pack = artifacts.generate_artifacts(
            purpose="delivery", out_dir=work, snap=snap, expected_ids=ids, batch=batch_id,
            structure_revision=book.ledger.structure_revision,
            trim_to_column=book.trim_to_column, require_same_candidate=True)
        records = gates._structure_records(book)
        expected = ids if scope.volume else [
            row["id"] for row in records if row.get("kind") == "block"
        ]
        current = status.fold_events(book.events_path())
        md = work / "delivery.md"
        cfg = getattr(book, "gates", None)
        ok, reasons = gates.delivery_gate(
            current, expected_ids=expected,
            man=manifest.read_manifest(manifest.manifest_path_for(md)), product_path=md,
            src_fps={row["id"]: row.get("fp") or row.get("fp_loose") or ""
                     for row in records if row.get("kind") == "block"},
            structure_revision=book.ledger.structure_revision,
            d1_report=gates._load_merged_d1_report(book, snap=current, expected_ids=expected),
            require_d1_coverage=bool(getattr(cfg, "require_d1_coverage", False)),
            require_d1_unit_scope=bool(getattr(cfg, "require_d1_unit_scope", False)),
        )
        if not ok:
            raise ValueError("交付暂存未通过台账闸门：" + "；".join(reasons))
        rec = batch.commit(root, batch_id, snap=current)
    except Exception:
        # 未提交的暂存目录立即清掉，避免留下半套文件（begin 也会清理未提交的旧暂存）。
        try:
            batch.cleanup_staging(root, batch_id)
        except Exception:  # noqa: BLE001
            pass
        raise
    return {"batch_id": batch_id, "dir": str(work), "blocks": len(ids),
            "files": {role: str(work / info["name"]) for role, info in (rec.get("files") or {}).items()},
            "manifests": [str(work / m["name"]) for m in (rec.get("manifests") or [])],
            "products": sorted((pack or {}).get("files", {}))}


# ---------------- M4：AI 定点提案（缺口最小替换 / 单段对齐建议） ----------------

GAP_FILL_SYSTEM = (
    "你是佛教文本英译的定点补译助手。任务：根据中文原意、当前英文译文和审校人的说明，"
    "给出一个最小替换 {old, new}。old 必须是当前英文译文中逐字连续出现的一小段；"
    "new 是替换后的文本，风格、术语与上下文保持一致，不改动 old 之外的任何内容。"
    "遇到被拦补丁（模型此前给出的改写未被应用）时，把补丁意图安全地落到最小片段上，"
    "不要整段重写。只输出一个 JSON 对象："
    '{"old": "…", "new": "…", "note": "一句话说明"}，不要输出其它文字。'
)


def _parse_json_object(text: str) -> dict:
    """容忍 ``` 围栏与前后杂讯，取第一个 balanced JSON 对象。"""
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except ValueError:
        pass
    start = cleaned.find("{")
    depth = 0
    for index in range(start, len(cleaned)) if start >= 0 else []:
        char = cleaned[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(cleaned[start:index + 1])
                except ValueError:
                    break
    return {}


def _model_text(msg) -> str:
    return "".join(
        getattr(block, "text", "") for block in (getattr(msg, "content", None) or [])
        if getattr(block, "type", "") == "text"
    ).strip()


def op_gap_fill(req: dict) -> dict:
    """缺口最小替换提案：只调一次模型，返回 {old, new, note}，并严验 old 在当前英文中唯一出现。

    端点配置由流水线自己的 load_config 加载（默认 test 档）；本进程不读 .env，
    返回值里永远不含密钥。
    """
    book_config, *_ = _modules()
    import translate_pipeline as tp

    profile = str(req.get("profile") or "test")
    if profile not in tp.PROFILES:
        return _fail(f"未知端点档位：{profile}")
    cn = str(req.get("cn") or "")
    en = str(req.get("en") or "")
    if not en.strip():
        return _fail("当前英文为空，无法定位替换片段")
    cfg = dict(tp.load_config(profile))
    # 单点补译用低推理档、限制输出长度，避免为一句改动烧掉整段预算。
    cfg["effort"] = "low"
    cfg["max_tokens"] = min(int(cfg.get("max_tokens") or 8000), 8000)
    client = tp.make_client(cfg)
    payload = {
        "中文原文": cn,
        "当前英文译文": en,
        "审校说明": str(req.get("instruction") or ""),
        "需替换的原片段（如有）": str(req.get("old_text") or ""),
    }
    if req.get("guard"):
        guard = req.get("guard") or {}
        payload["被拦补丁"] = {
            "审前": guard.get("before", ""), "模型补丁": guard.get("after", ""),
            "问题片段": guard.get("span", ""), "拦截原因": guard.get("reason", ""),
        }
    system_block = [{"type": "text", "text": GAP_FILL_SYSTEM,
                     "cache_control": {"type": "ephemeral"}}]
    message, request_id = tp._stream_once_with_retry(
        client, cfg, system_block,
        [{"role": "user", "content": json.dumps(payload, ensure_ascii=False)}],
        "WB-GAP")
    text = _model_text(message)
    data = _parse_json_object(text)
    old = str(data.get("old") or "").strip()
    new = str(data.get("new") or "")
    if not old or not new:
        return {"ok": False, "error": "模型没有给出可用的替换片段", "code": "NO_PATCH",
                "raw": text[:400]}
    hint = str(req.get("old_text") or "").strip()
    if hint and hint in en and old != hint:
        return {"ok": False, "error": "模型给出的 old 与审校人指定的片段不一致", "code": "OLD_MISMATCH",
                "old": old[:200]}
    count = en.count(old)
    if count != 1:
        return {"ok": False, "code": "OLD_NOT_UNIQUE" if count > 1 else "OLD_NOT_FOUND",
                "error": (f"old 片段在当前译文中出现 {count} 次，无法唯一替换，已拒收" if count > 1
                          else "old 片段在当前译文中不存在，已拒收"),
                "old": old[:200]}
    return {
        "old": old, "new": new, "note": str(data.get("note") or ""),
        "preview": en.replace(old, new, 1),
        "model": cfg.get("model"), "endpoint_name": cfg.get("name"),
        "request_id": request_id, "profile": profile,
    }


def op_align_suggest(req: dict) -> dict:
    """单段句组对齐建议：先查批次缓存与建议缓存，命中则零模型调用；否则走测试端点两段判读。

    结果只写工作台自己的建议缓存目录，不写批次的 json/sentence-alignment。
    """
    _, _, rp, sa, tp = _modules()
    cn = [str(s) for s in req.get("cn_sentences") or []]
    en = [str(s) for s in req.get("en_sentences") or []]
    if not cn or not en:
        return _fail("中文或英文句子为空，不能认证映射")
    profile = str(req.get("profile") or "test")
    # 1) 批次缓存（只读）
    try:
        batch_cache = Path(rp.sentence_alignment_cache_dir())
        cached = sa.load_cached(batch_cache, cn, en)
        if cached is not None:
            return {"groups": sa.validate_record(cached, cn, en),
                    "method": cached.get("method"), "model": cached.get("model"),
                    "source": "batch_cache"}
    except Exception:  # noqa: BLE001
        cached = None
    # 2) 工作台建议缓存
    cache_dir = Path(req["cache_dir"])
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached = sa.load_cached(cache_dir, cn, en)
    if cached is not None:
        return {"groups": sa.validate_record(cached, cn, en), "method": cached.get("method"),
                "model": cached.get("model"), "source": "suggestion_cache"}
    # 3) 单侧单句：纯结构认证，不调模型
    if len(cn) == 1 or len(en) == 1:
        record = sa.make_record(cn, en, sa._structural(cn, en), method="structural",
                                model=None, request_id=None, requests=[],
                                usage=dict.fromkeys(sa._USAGE_FIELDS, 0), usage_incomplete=False)
        return {"groups": sa.validate_record(record, cn, en), "method": "structural",
                "model": None, "source": "structural"}
    # 4) 多对多：调模型两段判读（默认测试端点）
    if profile not in tp.PROFILES:
        return _fail(f"未知端点档位：{profile}")
    cfg = dict(tp.load_config(profile))
    cfg["effort"] = "low"
    client = tp.make_client(cfg)
    record = sa.ensure_alignment(cn, en, cache_dir, client, cfg)
    return {"groups": sa.validate_record(record, cn, en), "method": record.get("method"),
            "model": record.get("model"), "request_id": record.get("request_id"),
            "source": "model", "profile": profile}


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


def _dispatch(req: dict, src: Path) -> Any:
    op = req.get("op")
    if op == "doctor":
        return op_doctor(src)
    if op == "books":
        return op_books(src)
    if op == "lease":
        return op_lease(req)
    if op == "validate_refresh":
        return op_validate_refresh(req)
    if op == "approval_status":
        return op_approval_status(req)
    if op == "locate_issues":
        return op_locate_issues(req)
    if op == "verify_docx":
        return op_verify_docx(req)
    if op == "delivery_commit":
        return op_delivery_commit(req)
    if op == "gap_fill":
        return op_gap_fill(req)
    if op == "align_suggest":
        return op_align_suggest(req)
    if op == "assemble":
        return op_assemble(req)
    if op == "glossary":
        return op_glossary(req)
    if op == "text":
        return op_text(req)
    return _fail(f"未知 op: {op}")


def _context_key(req: dict) -> tuple[str, str, str, str, str]:
    return (
        str(req.get("pipeline_root") or ""),
        str(req.get("book") or ""),
        str(req.get("output_root") or ""),
        str(req.get("mode") or ""),
        str(req.get("batch_date") or ""),
    )


def _serve_loop() -> int:
    """WBS 3.9 常驻只读桥接模式（一书/一输出根一进程，stdio JSON 行协议）。

    协议输出独占原始 stdout；所有流水线业务代码的 print 一律重定向到 stderr，
    不会污染 JSON 行协议。进程绑定首个请求的上下文键，拒绝跨书/跨输出根复用（R-01）。
    """
    global _BOOK_CONFIG_SIGNATURE
    protocol_out = sys.stdout
    pinned: tuple[str, str, str, str, str] | None = None
    src: Path | None = None
    for raw in sys.stdin:
        if not raw.strip():
            continue
        try:
            req = json.loads(raw)
        except Exception as exc:  # noqa: BLE001
            protocol_out.write(json.dumps(_fail(f"请求解析失败：{exc}"), ensure_ascii=False) + "\n")
            protocol_out.flush()
            continue
        try:
            key = _context_key(req)
            if pinned is None:
                src = _setup_path(req["pipeline_root"])
                _set_env(req)
                pinned = key
            elif key != pinned:
                protocol_out.write(json.dumps(
                    _fail("常驻桥接进程上下文不匹配（禁止跨书/跨输出根复用）"),
                    ensure_ascii=False,
                ) + "\n")
                protocol_out.flush()
                continue
            assert src is not None
            op = req.get("op")
            pinned_book = str(req.get("book") or "")
            # 重载与首次指纹采集全部放在 redirect_stdout(sys.stderr) 内，
            # 防止 book_config.reload() 意外打印污染 JSON 行协议；首次请求前先采集
            # books/*.toml 快照，避免首次请求刚导入完又白跑一次 reload()。
            with redirect_stdout(sys.stderr):
                had_book_config = "book_config" in sys.modules
                pre_sig = (
                    _book_config_signature(src.parent / "books")
                    if not had_book_config else None
                )
                if had_book_config:
                    _refresh_book_config(pinned_book)
                data = _dispatch(req, src)
                if not had_book_config and "book_config" in sys.modules:
                    module = sys.modules["book_config"]
                    books_dir = getattr(module, "BOOKS_DIR", None)
                    if books_dir is not None and Path(books_dir) == src.parent / "books":
                        _BOOK_CONFIG_SIGNATURE = pre_sig
                    elif books_dir is not None:
                        _BOOK_CONFIG_SIGNATURE = _book_config_signature(Path(books_dir))
            if isinstance(data, dict) and data.get("ok") is False and op != "verify_docx":
                envelope = data
            else:
                envelope = {"ok": True, "data": data}
        except Exception as exc:  # noqa: BLE001
            envelope = _fail(str(exc), trace=traceback.format_exc())
        protocol_out.write(json.dumps(envelope, ensure_ascii=False) + "\n")
        protocol_out.flush()
    return 0


def main() -> int:
    if "--serve" in sys.argv:
        return _serve_loop()
    try:
        req = _read_request()
    except Exception as exc:  # noqa: BLE001
        print(json.dumps(_fail(f"请求解析失败：{exc}")))
        return 2
    try:
        src = _setup_path(req["pipeline_root"])
        _set_env(req)
        op = req.get("op")
        with redirect_stdout(sys.stderr):
            data = _dispatch(req, src)
        if isinstance(data, dict) and data.get("ok") is False and op != "verify_docx":
            print(json.dumps(data, ensure_ascii=False))
            return 1
        print(json.dumps({"ok": True, "data": data}, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps(_fail(str(exc), trace=traceback.format_exc()), ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
