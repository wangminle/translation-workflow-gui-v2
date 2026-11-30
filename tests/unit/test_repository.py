import pytest

from server.db.database import Database
from server.db.repository import Repository
from server.util import sha256_text


@pytest.fixture
def repo(tmp_path):
    db = Database(tmp_path / "test.db")
    db.initialize()
    return Repository(db)


def test_draft_optimistic_lock(repo):
    row, conflict = repo.put_draft(wid="w", unit_id="u", block_id="b", text="one",
                                   base_rev=0, base_output_version="ov", actor="a")
    assert conflict is None and row["rev"] == 1
    row2, conflict = repo.put_draft(wid="w", unit_id="u", block_id="b", text="two",
                                    base_rev=0, base_output_version="ov", actor="a")
    assert conflict == "base_rev_stale" and row2["text"] == "one"
    row3, conflict = repo.put_draft(wid="w", unit_id="u", block_id="b", text="two",
                                    base_rev=1, base_output_version="ov2", actor="a")
    assert conflict == "output_version_changed"
    row4, conflict = repo.put_draft(wid="w", unit_id="u", block_id="b", text="two",
                                    base_rev=1, base_output_version="ov", actor="a")
    assert conflict is None and row4["rev"] == 2


def test_confirmation_invalidation(repo):
    repo.add_confirmation(wid="w", unit_id="u", block_id="b", kind="single",
                          fingerprint=sha256_text("one"), actor="a", group_id=None)
    assert repo.get_confirmation("w", "u", "b")
    repo.invalidate_confirmation("w", "u", "b", "draft_changed")
    assert repo.get_confirmation("w", "u", "b") is None
    rows = repo.invalidated_confirmations("w", "u")
    assert rows and rows[0]["invalid_reason"] == "draft_changed"


def test_jobs_interrupted_on_restart(repo):
    job = repo.create_job(wid="w", unit_id="u", kind="commit", params={},
                          steps=[{"key": "prepare"}], actor="a")
    repo.update_job(job["id"], status="running")
    assert repo.mark_interrupted_jobs() == 1
    assert repo.get_job(job["id"])["status"] == "interrupted"


def test_audit_append_and_query(repo):
    repo.append_audit(action="draft.put", actor="a", wid="w", block_id="b",
                      detail={"x": 1}, result="ok")
    rows = repo.query_audit(wid="w")
    assert rows[0]["action"] == "draft.put" and rows[0]["detail"]["x"] == 1


def test_daily_progress(repo):
    assert repo.bump_progress("w", "2026-11-30", 2) == 2
    assert repo.bump_progress("w", "2026-11-30", 3) == 5
    assert repo.get_progress("w", "2026-11-30") == 5


def test_explicit_conflict_resolution_can_rebase_output_version(repo):
    repo.put_draft(wid="w", unit_id="u", block_id="b", text="one",
                   base_rev=0, base_output_version="old", actor="a")
    row, conflict = repo.put_draft(
        wid="w", unit_id="u", block_id="b", text="merged", base_rev=1,
        base_output_version="new", actor="a", allow_output_rebase=True,
    )
    assert conflict is None
    assert row["rev"] == 2 and row["base_output_version"] == "new"


def test_commit_archives_only_unchanged_start_revisions(repo):
    row, _ = repo.put_draft(wid="w", unit_id="u", block_id="b", text="one",
                            base_rev=0, base_output_version="ov", actor="a")
    repo.put_draft(wid="w", unit_id="u", block_id="b", text="two",
                   base_rev=row["rev"], base_output_version="ov", actor="a")
    assert repo.mark_unit_committed("w", "u", {"b": row["rev"]}) == 0
    assert repo.get_draft("w", "u", "b")["text"] == "two"
    assert repo.mark_unit_committed("w", "u", {"b": 2}) == 1
    assert repo.get_draft("w", "u", "b") is None


def test_duplicate_active_job_rejected_atomically(repo):
    repo.create_job(wid="w", unit_id="u", kind="commit", params={}, steps=[], actor="a")
    with pytest.raises(Exception) as exc:
        repo.create_job(wid="w", unit_id="u", kind="commit", params={}, steps=[], actor="b")
    assert getattr(exc.value, "code", "") == "JOB_ALREADY_RUNNING"
    assert len(repo.list_jobs("w")) == 1
