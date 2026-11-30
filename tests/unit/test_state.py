from server.domain.models import Block, Opinion
from server.domain.state import block_state, project_stats


def make_block(bid="U01-P0002", *, opinions=None, align="ok", en="Text.", cn="文本。"):
    return Block(id=bid, seq=1, kind="body", cn=cn, en=en, en_step3="Text.",
                 align_status=align, fingerprint="fp", opinions=opinions or [])


def op(code="1.1.1", severity="redline", result="applied", oid="o1"):
    return Opinion(id=oid, block_id="U01-P0002", code=code, severity=severity,
                   apply_result=result, reason=code)


def test_open_redline_blocks_confirmation():
    block = make_block(opinions=[op()])
    state, reasons = block_state(block, confirmed=False, parked=False,
                                 decisions={}, has_draft=False)
    assert state == "blocked"
    assert any("红线" in r for r in reasons)


def test_decided_redline_allows_confirmation():
    block = make_block(opinions=[op()])
    state, _ = block_state(block, confirmed=True, parked=False,
                           decisions={"o1": "reject"}, has_draft=False)
    assert state == "confirmed"


def test_guard_rejected_requires_explicit_decision():
    block = make_block(opinions=[op(code="1.1.3", result="guard_rejected")])
    state, reasons = block_state(block, confirmed=False, parked=False,
                                 decisions={}, has_draft=False)
    assert state == "blocked"
    assert any("被拦补丁" in r for r in reasons)
    state, _ = block_state(block, confirmed=False, parked=False,
                           decisions={"o1": "accept"}, has_draft=True)
    assert state == "pending"


def test_parked_precedes_everything():
    block = make_block()
    state, reasons = block_state(block, confirmed=True, parked=True,
                                 decisions={}, has_draft=False)
    assert state == "parked"
    assert any("等待答复" in r for r in reasons)


def test_pending_alignment_degrades_to_pending_with_reason():
    block = make_block(align="pending")
    state, reasons = block_state(block, confirmed=False, parked=False,
                                 decisions={}, has_draft=False)
    assert state == "pending"
    assert any("句级对齐待核验" in r for r in reasons)


def test_stats_keep_denominator_honest():
    blocks = [make_block("U01-P0001"), make_block("U01-P0002")]
    blocks[0].kind = "title"
    blocks[0].state = "confirmed"
    blocks[1].state = "pending"
    stats = project_stats(blocks, drafts=1)
    assert stats.total == 2 and stats.confirmed == 1
    assert stats.coverage == 0.5
    assert stats.pending_confirm == 1
    assert stats.next_block_id == "U01-P0002"
