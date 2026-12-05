"""SV-1.3：step2_review / step3_comments 的确定性抽取——条目切分、三种点名形态与词句反查（R-02）。"""
import pytest

from tests.fixtures.step_helpers import StripUStub, load_bridge

NOTES = (
    "读者A（有佛法基础）整体感受：术语保持准确。P0006 将 “content” 调整为 “Its teachings”。"
    "P0007 保留 “virtuous cycle”。\n\n"
    "**逐段调整说明**：\n\n"
    "- 第2段：把“the people around them grow colder”改为“those around them are growing colder and colder”。\n"
    "- `U09-P0003`：`human causes` 改为 `man-made`。\n"
    "- 功能性替换说明：\n"
    "  1. “做鸵鸟”：保留形象。\n"
    "  2. “白发人送黑发人”：译文采用（b）。\n"
)


@pytest.fixture(scope="module")
def bridge():
    return load_bridge()


def _assign(bridge, blocks, notes, *, step="step3", id_prefix="U09-", text_of=None):
    if text_of is None:
        text_of = {(block["id"], step): (block["en"], "jsonl", []) for block in blocks}
        previous = "step" + str(int(step[-1]) - 1)
        text_of.update({(block["id"], previous): (block["en"], "jsonl", []) for block in blocks})
    notes_of, related_of = bridge._assign_step_notes(
        blocks, id_prefix=id_prefix, notes_raw={step: notes}, text_of=text_of)
    return notes_of, related_of


def test_split_note_entries_keeps_items_with_sub_items_and_splits_prose_by_sentence(bridge):
    entries = bridge._split_note_entries(NOTES)
    assert entries == [
        "读者A（有佛法基础）整体感受：术语保持准确。",
        "P0006 将 “content” 调整为 “Its teachings”。",
        "P0007 保留 “virtuous cycle”。",
        "**逐段调整说明**：",
        "第2段：把“the people around them grow colder”改为“those around them are growing colder and colder”。",
        "`U09-P0003`：`human causes` 改为 `man-made`。",
        "功能性替换说明：",
        "“做鸵鸟”：保留形象。",
        "“白发人送黑发人”：译文采用（b）。",
    ]
    assert bridge._split_note_entries("") == [] and bridge._split_note_entries(None) == []


def test_split_note_entries_never_treats_a_bold_or_italic_marker_as_a_bullet(bridge):
    entries = bridge._split_note_entries(
        "**读者 A（有佛法基础）**：术语保持准确。读者 B 也有同感。\n\n*斜体开头*不算列表。")
    assert entries == ["**读者 A（有佛法基础）**：术语保持准确。", "读者 B 也有同感。", "*斜体开头*不算列表。"]


def test_note_entry_ids_reads_full_bare_and_segment_forms(bridge):
    ids, segments = bridge._note_entry_ids("P0003、P0008 与 `U09-P0012`；另见 U31-P0004。第 6 段", "U09-")
    assert ids == ["U09-P0012", "U09-P0003", "U09-P0008"]   # 别的单元的块 ID 不认
    assert segments == [6]
    # 旧批次轨没有单元前缀：只取块编号。
    assert bridge._note_entry_ids("P0002 与 U09-P0003", "") == (["P0003", "P0002"], [])


def test_assign_notes_by_segment_number_and_bare_block_id(bridge):
    blocks = [{"id": "U09-P0001", "en": "Title."}, {"id": "U09-P0002", "en": "Second."},
              {"id": "U09-P0003", "en": "Third."}]
    notes, _related = _assign(bridge, blocks,
                              "## 逐段调整说明\n\n- 第2段：把“A”改为“B”。\n- P0003：改为 `man-made`。\n"
                              "- 第 9 段：不存在的段。\n")
    # 正文段序从标题起算：第 2 段即 U09-P0002（已用真实批次核对）。
    assert notes[("U09-P0002", "step3")] == ["第2段：把“A”改为“B”。"]
    assert notes[("U09-P0003", "step3")] == ["P0003：改为 `man-made`。"]
    assert ("U09-P0001", "step3") not in notes


def test_assign_notes_name_the_parent_block_of_split_blocks(bridge):
    blocks = [{"id": "U37-P0001", "en": "Title."}, {"id": "U37-P0002.1", "en": "First half."},
              {"id": "U37-P0002.2", "en": "Second half."}]
    notes, _related = _assign(bridge, blocks, "- P0002：整段调整了语序。", id_prefix="U37-")
    assert notes[("U37-P0002.1", "step3")] == notes[("U37-P0002.2", "step3")] == ["P0002：整段调整了语序。"]
    assert ("U37-P0001", "step3") not in notes


def test_related_notes_attach_only_when_the_quoted_phrase_is_the_change(bridge):
    def changed(raw):
        text, spans = bridge._step_text(raw, StripUStub)
        return (text, "jsonl", spans)

    blocks = [{"id": "U09-P0001", "en": "x"}, {"id": "U09-P0002", "en": "x"}, {"id": "U09-P0003", "en": "x"}]
    step2 = "We prefer to pay attention only to new life. Samsara means the cycle of rebirth."
    text_of = {
        ("U09-P0002", "step1"): changed("We want to pay attention only to new life. Samsara means the cycle of rebirth."),
        ("U09-P0002", "step2"): changed("<u>We prefer</u> to pay attention only to new life. Samsara means the cycle of rebirth."),
        ("U09-P0002", "step3"): changed("<u>We would rather</u> pay attention only to new life. Samsara means <u>the cycle of rebirth</u>."),
        ("U09-P0003", "step2"): changed("Unrelated text here."),
        ("U09-P0003", "step3"): changed("Unrelated text here too."),
    }
    notes, related = _assign(bridge, blocks,
                             "本轮将“we prefer”改为“we would rather”，更接近日常英语。", text_of=text_of)
    assert notes == {}
    assert related == {("U09-P0002", "step3"): ["本轮将“we prefer”改为“we would rather”，更接近日常英语。"]}
    # 上一步被换掉的说法（we want 只出现在 Step 1）同样算命中。
    _notes, related = _assign(bridge, blocks, "把“we want”改为“we prefer”。", step="step2", text_of=text_of)
    assert related == {("U09-P0002", "step2"): ["把“we want”改为“we prefer”。"]}
    # 只是提到一个没改动的术语，不算这条说明与本块改动有关。
    _notes, related = _assign(bridge, blocks, "“samsara”保持不变，语义准确。", text_of=text_of)
    assert related == {}


def test_note_limits_apply_per_block_but_chapter_text_is_kept_whole(bridge):
    blocks = [{"id": "U09-P0001", "en": "Title", "en_step3": "Title"}]
    items = "\n".join(f"- P0001：第 {index} 条说明。" for index in range(1, 13))
    step_json = {"step2": {"notes": {"step2_review": items + "\n- P0001：" + "很长的说明。" * 120},
                           "blocks": [{"id": "U09-P0001", "en": "Title"}]}}
    pack, notes_raw, _sources = bridge._collect_step_snapshots(
        blocks, rp=StripUStub, event_rows=[], step_json=step_json, cand_label="", id_prefix="U09-")
    notes = pack["U09-P0001"]["step2"]["notes"]
    assert len(notes) == bridge.STEP_NOTE_LIMIT
    assert all(len(note) <= bridge.STEP_NOTE_CHARS for note in notes)
    assert notes_raw["step2"].startswith("- P0001：第 1 条说明。")
