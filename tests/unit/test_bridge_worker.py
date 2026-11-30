import importlib.util
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[2] / "src" / "server" / "gateway" / "bridge_worker.py"


def _bridge():
    spec = importlib.util.spec_from_file_location("bridge_worker_test", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_parse_md_opinions_reads_headed_sections():
    bridge = _bridge()
    md = (
        "# Chapter One\n\nBody.\n\n---\n\n## AI初审意见\n\n"
        "### 1. 句2｜1.1.1 原意完整性\n\n"
        "- **审前**：old sentence\n- **审后**：new sentence\n"
        "- **问题与修改**：①(1.1.1) 保留原意。\n"
    )
    items = bridge._parse_md_opinions(md)
    assert len(items) == 1
    assert items[0]["sent"] == 2
    assert items[0]["code"] == "1.1.1"
    assert items[0]["before"] == "old sentence"
    assert items[0]["after"] == "new sentence"
    assert "保留原意" in items[0]["note"]


def test_batch_candidate_accepts_single_letter_and_batch_suffix():
    bridge = _bridge()
    assert bridge._batch_candidate("A") == "A"
    assert bridge._batch_candidate("step1-A") == "A"
    assert bridge._batch_candidate("single") == ""


def test_parse_md_opinions_without_footer_returns_empty():
    bridge = _bridge()
    assert bridge._parse_md_opinions("# Title\n\nBody only.") == []


def _md_item(before: str) -> dict:
    return {"sent": 1, "code": "1.1.1", "reason": "1.1.1 原意完整性",
            "before": before, "after": "Better sentence.", "note": "", "span": ""}


def test_mount_md_opinions_skips_cross_block_duplicates():
    bridge = _bridge()
    blocks = [
        {"id": "P0001", "en": "Same sentence here.", "opinions": []},
        {"id": "P0002", "en": "Same sentence here.", "opinions": []},
    ]
    mounted = bridge._mount_md_opinions(blocks, [_md_item("Same sentence here.")])
    assert mounted == []
    assert all(not block["opinions"] for block in blocks)


def test_mount_md_opinions_mounts_unique_block():
    bridge = _bridge()
    blocks = [
        {"id": "P0001", "en": "Unique sentence here.", "opinions": []},
        {"id": "P0002", "en": "Other text.", "opinions": []},
    ]
    mounted = bridge._mount_md_opinions(blocks, [_md_item("Unique sentence here.")])
    assert [op["block_id"] for op in mounted] == ["P0001"]
    assert mounted[0]["id"] == "P0001:MD01"
    assert mounted[0]["severity"] == "redline"
    assert mounted[0]["requires_explicit"] is True
    assert blocks[0]["opinions"] == mounted


def test_reference_pdf_ignores_empty_values(tmp_path):
    bridge = _bridge()

    class Intake:
        reference_pdf = ""
        origin_pdf = ""

    class Book:
        intake = Intake()

    assert bridge._reference_pdf(tmp_path, Book()) == ""
