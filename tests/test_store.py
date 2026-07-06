"""store.py unit checks + pipeline persistence/dedupe.

Owner: qa-tester.

Covers items 3 (persistence + dedupe round-trip through the agent) and 7
(store-level unit checks: idempotent init, parameterized queries, dedupe,
upcoming-deadline query, draft round-trip). All against tmp_path DBs.
"""

from __future__ import annotations

import pytest

from granthawk import store
from tests.conftest import run_search


# ==========================================================================
# 7. store.py unit checks.
# ==========================================================================
def test_init_db_is_idempotent(tmp_path):
    """Calling init_db repeatedly must not raise (safe on every app startup)."""
    p = str(tmp_path / "idem.db")
    store.init_db(p)
    store.init_db(p)
    store.init_db(p)
    # Tables exist and are queryable.
    assert store.list_grants(p) == []


def test_record_grant_dedupes_on_scope_source_extid(db_path):
    """A second identical record_grant returns the same id with is_new=False."""
    gid1, new1 = store.record_grant(
        db_path, workspace_id="T1", channel_id="C1", source="grants.gov",
        ext_id="X-1", title="Digital Literacy Fund", fit_score=90,
    )
    assert new1 is True
    gid2, new2 = store.record_grant(
        db_path, workspace_id="T1", channel_id="C1", source="grants.gov",
        ext_id="X-1", title="Digital Literacy Fund (dup)",
    )
    assert gid2 == gid1 and new2 is False
    # Only one row persisted for that scope.
    rows = store.list_grants(db_path, workspace_id="T1", channel_id="C1")
    assert len(rows) == 1


def test_insert_grant_is_alias_of_record_grant():
    """ARCHITECTURE.md names the fn insert_grant; it must be the same callable."""
    assert store.insert_grant is store.record_grant


def test_parameterized_query_resists_sql_injection(db_path):
    """ext_id carrying SQL is stored as a literal value, not executed — proves
    queries are parameterized (a nasty ext_id must not drop the table)."""
    nasty = "x'); DROP TABLE grants;--"
    gid, is_new = store.record_grant(
        db_path, workspace_id="T", channel_id="C", source="s",
        ext_id=nasty, title="Injection attempt",
    )
    assert is_new is True
    # The table survives and the literal value round-trips intact.
    assert store.has_seen_grant(db_path, source="s", ext_id=nasty, workspace_id="T", channel_id="C")
    rows = store.list_grants(db_path, workspace_id="T", channel_id="C")
    assert rows[0]["ext_id"] == nasty


def test_list_grants_filters_by_status_and_scope(db_path):
    """list_grants honors the status filter and the (workspace, channel) scope."""
    store.record_grant(db_path, workspace_id="T1", channel_id="C1", source="s",
                       ext_id="a", title="A", status="new")
    gid, _ = store.record_grant(db_path, workspace_id="T1", channel_id="C1", source="s",
                                ext_id="b", title="B", status="new")
    store.record_grant(db_path, workspace_id="T2", channel_id="C1", source="s",
                       ext_id="c", title="C", status="new")
    store.set_grant_status(db_path, gid, "posted")

    posted = store.list_grants(db_path, workspace_id="T1", channel_id="C1", status="posted")
    assert [r["id"] for r in posted] == [gid]
    # Scope isolation: T2's grant never leaks into T1's list.
    t1_all = store.list_grants(db_path, workspace_id="T1", channel_id="C1")
    assert {r["ext_id"] for r in t1_all} == {"a", "b"}


def test_upcoming_deadlines_excludes_past_and_respects_window(db_path):
    """Only future deadlines appear, soonest-first; within_days narrows the window."""
    store.record_grant(db_path, workspace_id="T", channel_id="C", source="s",
                       ext_id="past", title="Expired", deadline="2000-01-01")
    store.record_grant(db_path, workspace_id="T", channel_id="C", source="s",
                       ext_id="soon", title="Soon", deadline="2099-01-01")
    store.record_grant(db_path, workspace_id="T", channel_id="C", source="s",
                       ext_id="later", title="Later", deadline="2099-12-31")
    store.record_grant(db_path, workspace_id="T", channel_id="C", source="s",
                       ext_id="nodl", title="No deadline", deadline=None)

    upcoming = store.list_upcoming_deadlines(db_path, workspace_id="T", channel_id="C")
    # Past + null-deadline rows excluded; future rows sorted ascending by date.
    assert [r["ext_id"] for r in upcoming] == ["soon", "later"]


def test_save_and_get_draft_round_trip(db_path):
    """save_draft persists content linked to a grant; get_draft returns the latest."""
    gid, _ = store.record_grant(db_path, workspace_id="T", channel_id="C", source="s",
                                ext_id="g", title="G")
    draft_id = store.save_draft(db_path, gid, "## Summary\nfirst", thread_ts="1.0")
    assert isinstance(draft_id, int)

    # A later save wins (get_draft returns the newest).
    store.save_draft(db_path, gid, "## Summary\nsecond", thread_ts="2.0")
    got = store.get_draft(db_path, gid)
    assert got is not None
    assert got["content"] == "## Summary\nsecond"
    assert got["grant_id"] == gid


def test_upsert_profile_round_trips_focus_areas(db_path):
    """focus_areas stored as JSON and decoded back to a list; upsert is 1 row."""
    store.upsert_profile(db_path, workspace_id="T", mission="M1",
                         focus_areas=["a", "b"], org_name="Org")
    store.upsert_profile(db_path, workspace_id="T", mission="M2", focus_areas=["c"])
    prof = store.get_profile(db_path, "T")
    assert prof is not None
    assert prof["mission"] == "M2"
    assert prof["focus_areas"] == ["c"]  # decoded to list, and overwritten (upsert)


# ==========================================================================
# 3. Persistence + dedupe through the AGENT pipeline (end-to-end).
# ==========================================================================
def test_pipeline_records_then_dedupes_on_rescan(youth_profile, tmp_path, monkeypatch):
    """First scan records N new grants; an identical re-scan dedupes to 0 new,
    and store.list_grants returns the persisted rows."""
    db = str(tmp_path / "pipeline.db")
    monkeypatch.setenv("GRANTHAWK_DB_PATH", db)

    first = run_search(youth_profile)
    first_new = [u for u in first if u.kind == "done"][-1].data["counts"]["new"]
    cards = [u for u in first if u.kind == "grant_card"]
    assert first_new == len(cards) and first_new >= 3

    # Grants landed in SQLite (default scope: workspace_id="" channel_id="").
    persisted = store.list_grants(db)
    assert len(persisted) == first_new
    # Every card carries a real DB grant_id.
    assert all(c.data["grant_id"] is not None for c in cards)

    # Identical re-scan: same grants, deduped -> 0 new, row count unchanged.
    second = run_search(youth_profile)
    second_new = [u for u in second if u.kind == "done"][-1].data["counts"]["new"]
    assert second_new == 0, "re-scan must dedupe every grant"
    assert len(store.list_grants(db)) == first_new


def test_draft_branch_persists_draft(youth_profile, tmp_path, monkeypatch):
    """When a scan persisted a grant, drafting it saves the draft under that id."""
    db = str(tmp_path / "draft.db")
    monkeypatch.setenv("GRANTHAWK_DB_PATH", db)

    from granthawk.agent import run_agent

    scan = run_search(youth_profile)
    top = [u for u in scan if u.kind == "grant_card"][0].data
    gid = top["grant_id"]
    assert gid is not None

    list(run_agent("draft application",
                   {"intent": "draft", "profile": youth_profile,
                    "grant": top, "grant_id": gid}))

    draft = store.get_draft(db, gid)
    assert draft is not None and "## Summary" in draft["content"]
    # Status flipped to 'drafted'.
    row = [g for g in store.list_grants(db) if g["id"] == gid][0]
    assert row["status"] == "drafted"
