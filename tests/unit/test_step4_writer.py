from pathlib import Path

import pytest

from server.domain.errors import Unprocessable
from server.services.step4_writer import Step4Writer, apply_underline, strip_u
from server.domain.errors import Unprocessable


def test_strip_and_apply_roundtrip():
    plain, spans = strip_u("A <u>word</u> here.")
    assert plain == "A word here." and spans == [(2, 6)]
    assert apply_underline(plain, spans) == "A <u>word</u> here."


def test_plan_keeps_unchanged_paragraphs_byte_identical(services_env):
    env = services_env
    workspace = env["workspaces"].unit(env["scenario"]["batch"].name and
                                       env["workspaces"].list_workspaces()[0].id,
                                       "卷一/章一")
    path = Path(workspace.step4_path)
    original = path.read_text(encoding="utf-8")
    writer = Step4Writer(env["workspaces"].gateway)
    target = workspace.blocks[1]
    plan = writer.plan(workspace, {target.id: "A completely new sentence."})
    assert plan.changed == [target.id]
    assert plan.unchanged == 3
    new = plan.new_text
    assert "A completely new sentence." in new
    assert "The first paragraph explains the basic idea in plain English." not in new
    # 未改段落原样保留
    assert "The second paragraph keeps the original meaning and fixes the wording." in new
    assert "The third paragraph stays short and closes the section." in new
    assert new.rstrip().endswith("plain English")
    assert len(new.split("\n\n")) == len(original.split("\n\n"))


def test_backup_never_md_and_restore(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    workspace = env["workspaces"].unit(wid, "卷一/章一")
    path = Path(workspace.step4_path)
    original = path.read_bytes()
    writer = Step4Writer(env["workspaces"].gateway)
    plan = writer.plan(workspace, {workspace.blocks[1].id: "New body."})
    plan = writer.backup(plan, env["scenario"]["batch"])
    assert plan.backup_file and plan.backup_file.exists()
    assert plan.backup_file.suffix != ".md"
    assert "_work/workbench/backup" in str(plan.backup_file)
    writer.write(plan)
    assert path.read_bytes() != original
    writer.restore(plan)
    assert path.read_bytes() == original


def test_empty_paragraph_rejected(services_env):
    import pytest
    from server.domain.errors import Unprocessable

    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    workspace = env["workspaces"].unit(wid, "卷一/章一")
    writer = Step4Writer(env["workspaces"].gateway)
    with pytest.raises(Unprocessable):
        writer.plan(workspace, {workspace.blocks[1].id: "   "})


def test_crlf_footer_and_horizontal_rule_are_preserved(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    workspace = env["workspaces"].unit(wid, "卷一/章一")
    path = Path(workspace.step4_path)
    paragraphs = [block.en for block in workspace.blocks]
    paragraphs[1] = paragraphs[1] + "\n---\nStill the same paragraph."
    raw = ("# " + paragraphs[0] + "\r\n\r\n"
           + "\r\n\r\n".join(paragraphs[1:])
           + "\r\n\r\n---\r\n\r\n## AI初审意见\r\n\r\n- original footer\r\n")
    path.write_bytes(raw.encode("utf-8"))
    writer = Step4Writer(env["workspaces"].gateway)
    target = workspace.blocks[-1]
    plan = writer.plan(workspace, {target.id: "Changed final paragraph."})
    assert "\r\n\r\n---\r\n\r\n## AI初审意见" in plan.new_text
    assert plan.new_text.endswith("- original footer\r\n")
    assert "\n---\nStill the same paragraph." in plan.new_text
    assert plan.new_text.count("\n") == raw.count("\n")


def test_multiple_blank_lines_preserve_paragraph_count(services_env):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    workspace = env["workspaces"].unit(wid, "卷一/章一")
    path = Path(workspace.step4_path)
    raw = path.read_text(encoding="utf-8").replace("\n\n", "\n\n\n")
    path.write_bytes(raw.encode("utf-8"))
    writer = Step4Writer(env["workspaces"].gateway)
    target = workspace.blocks[1]
    plan = writer.plan(workspace, {target.id: "Changed with original spacing retained."})
    assert plan.changed == [target.id]
    assert plan.new_text.count("\n\n\n") == raw.count("\n\n\n")


@pytest.mark.parametrize("incoming", ["First\n\nSecond", "First\n---\nSecond",
                                      "</u><u>inverted</u></u>"])
def test_block_boundary_and_inverted_underline_rejected(services_env, incoming):
    env = services_env
    wid = env["workspaces"].list_workspaces()[0].id
    workspace = env["workspaces"].unit(wid, "卷一/章一")
    writer = Step4Writer(env["workspaces"].gateway)
    with pytest.raises(Unprocessable):
        writer.plan(workspace, {workspace.blocks[1].id: incoming})
