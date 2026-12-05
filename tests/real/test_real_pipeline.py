"""M0.5 真实流水线：doctor 绑定与双轨 assemble 的稳定锚点。

覆盖：
  * doctor 必须报出绑定版本 V0.3.3 且可写；
  * 快乐之源 20261120 测试批次 卷一/人生苦旅：台账轨 7 块 / 15 条意见 / contract 全绿；
  * 佛法生活 20261113 佛法生活/如法修行：旧轨 49 块（1 标题 + 48 段）/ 403 条意见；
  * 块 ID 一律匹配稳定锚点，两轨块/意见/句组字段完全同构。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.real._support import (
    BLOCK_FIELDS, FOFA_BATCH, GROUP_FIELDS, KUAILE_TEST_BATCH, OPINION_FIELDS,
    PIPELINE_VERSION, SOURCE_FIELDS, UNIT_FIELDS, assemble,
)

pytestmark = pytest.mark.real_pipeline

# 台账轨 U03-P0007 / 旧轨 P0007，r2 拆段块带点号后缀（U37-P0002.1）。
ANCHOR_RE = re.compile(r"^(?:U\d+-)?P\d{4}(?:\.\d+)*$")


def _disk_title(path: str) -> str:
    body = Path(path).read_text(encoding="utf-8").split("\n---\n", 1)[0]
    first = next(part.strip() for part in body.split("\n\n") if part.strip())
    return first.lstrip("#").strip()


@pytest.fixture
def ledger_unit(gateway, real_root):
    return assemble(
        gateway, book="kuaile", output_root=real_root / KUAILE_TEST_BATCH,
        volume="卷一", unit="人生苦旅", mode="test", batch_date="20261120",
    )


@pytest.fixture
def legacy_unit(gateway, real_root):
    return assemble(
        gateway, book="fofa", output_root=real_root / FOFA_BATCH,
        volume="佛法生活", unit="如法修行", mode="production", batch_date="20261113",
    )


def test_doctor_reports_bound_pipeline_version(gateway):
    status = gateway.doctor(force=True)
    assert status.available, status.reason
    assert status.version == PIPELINE_VERSION
    assert status.modules.get("manual_revision") == "ok", status.modules
    assert status.modules.get("paragraph_alignment") == "ok", status.modules
    # 版本一致 + allow_write=true → 引擎可写（否则所有落稿都会 409/只读）
    assert status.ok, status.reason
    assert status.readonly is False


def test_kuaile_test_batch_assembles_on_ledger_track(ledger_unit):
    data = ledger_unit
    assert data["track"] == "ledger"
    assert data["book"]["slug"] == "kuaile"
    assert data["unit"]["volume"] == "卷一"
    assert data["unit"]["name"] == "人生苦旅"
    assert re.fullmatch(r"U\d+", data["unit"]["unit_id"] or ""), data["unit"]["unit_id"]
    assert data["unit"]["structure_revision"] == 2
    assert len(data["blocks"]) == 7          # 1 标题 + 6 段
    assert len(data["opinions"]) == 15
    assert len([b for b in data["blocks"] if b["kind"] == "title"]) == 1
    assert data["source"]["paragraphs"] == 6
    assert [c["key"] for c in data["contract"]] == [
        "cert_source", "cert_file", "cert_upstream", "cert_ids", "counts",
        "source_drift",
    ]
    failed = [c for c in data["contract"] if not c["ok"]]
    assert not failed, failed
    assert data["unit"]["output_version"] == (
        data["unit"]["step4_sha256"][:12] + ":" + data["unit"]["cert_sha256"][:12])
    assert {block["output_version"] for block in data["blocks"]} == {
        data["unit"]["output_version"]}
    assert data["blocks"][0]["en"] == _disk_title(data["unit"]["step4_path"])


def test_fofa_batch_assembles_on_legacy_track(legacy_unit):
    data = legacy_unit
    assert data["track"] == "legacy"
    assert data["book"]["slug"] == "fofa"
    assert data["unit"]["volume"] == "佛法生活"
    assert data["unit"]["name"] == "如法修行"
    kinds = [b["kind"] for b in data["blocks"]]
    assert len(kinds) == 49
    assert kinds.count("title") == 1
    assert kinds.count("body") == 48
    assert len(data["opinions"]) == 403
    assert data["source"]["paragraphs"] == 48
    # 旧轨批次没有台账证据：证书三项与段数必须自洽；source_drift 是已记录的真实数据事实。
    assert data["blocks"][0]["en"] == _disk_title(data["unit"]["step4_path"])
    failed = {c["key"] for c in data["contract"] if not c["ok"]}
    assert failed <= {"source_drift"}, [
        c for c in data["contract"] if not c["ok"]
    ]


def test_both_tracks_use_stable_anchors_and_share_schema(ledger_unit, legacy_unit):
    for data in (ledger_unit, legacy_unit):
        blocks = data["blocks"]
        ids = [b["id"] for b in blocks]
        assert len(ids) == len(set(ids)), "块 ID 必须唯一"
        for block_id in ids:
            assert ANCHOR_RE.match(block_id), block_id
        assert [b["seq"] for b in blocks] == list(range(len(blocks)))
        assert blocks[0]["kind"] == "title"
        assert all(b["kind"] == "body" for b in blocks[1:])
        assert set(data) >= {"track", "book", "unit", "source", "blocks",
                            "opinions", "contract", "warnings"}
        assert set(data["unit"]) == UNIT_FIELDS
        assert set(data["source"]) == SOURCE_FIELDS
        flat = [op for b in blocks for op in b["opinions"]]
        assert len(flat) == len(data["opinions"])
        for block in blocks:
            assert set(block) == BLOCK_FIELDS, sorted(set(block) ^ BLOCK_FIELDS)
            assert block["en"].strip(), block["id"]
            assert block["fingerprint"]
            for opinion in block["opinions"]:
                assert set(opinion) == OPINION_FIELDS
                assert opinion["block_id"] == block["id"]
                assert opinion["layer"] in {1, 2, 3, 4}
                assert opinion["severity"] in {"redline", "normal", "hint"}
            for group in block["groups"]:
                assert set(group) == GROUP_FIELDS
                assert ":" in group["ratio"]
    # 台账轨块 ID 带单元号，旧轨只有 P####；两轨都能被同一锚点正则识别。
    assert all(b["id"].startswith("U") for b in ledger_unit["blocks"])
    assert all(b["id"].startswith("P") for b in legacy_unit["blocks"])
