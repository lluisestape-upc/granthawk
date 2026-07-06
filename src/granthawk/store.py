"""SQLite persistence layer for GrantHawk.

Owner: backend-engineer.

Designed as a thin, typed interface over sqlite3 so it can be swapped for
Postgres later without touching callers. All other modules go through these
functions; no module opens the DB directly. Parameterized queries only.

Tables:
    profiles(id, workspace_id, channel_id, org_name, mission, focus_areas(json),
             budget_min, budget_max, geography, created_at, updated_at)
        keyed by (workspace_id, channel_id) — the "mission profile".
    grants(id, workspace_id, channel_id, source, ext_id, title, funder, amount,
           deadline, url, fit_score, fit_reason, status, created_at)
        dedupe of grants surfaced, keyed by (workspace_id, channel_id, source,
        ext_id) so /grant-scan never reposts the same grant.
    drafts(id, grant_id, thread_ts, content, created_at)
        generated application drafts linked to a grant.

`status` on grants tracks the demo lifecycle:
    'new' -> 'posted' -> 'drafting' -> 'drafted'.

Public API (see ARCHITECTURE.md contract; both naming sets are provided so
Slack and agent callers merge cleanly):
    connect(db_path)                         -> context-managed connection
    init_db(db_path)                         idempotent schema create
    upsert_profile(db_path, ...)             -> profile dict
    get_profile(db_path, workspace_id, channel_id) -> profile dict | None
    record_grant / insert_grant(db_path, ...) -> (grant_id, is_new)
    has_seen_grant(db_path, ...)             -> bool
    list_grants(db_path, ...)                -> list[dict]
    set_grant_status(db_path, grant_id, status)
    save_draft(db_path, grant_id, content, thread_ts=None) -> draft_id
    get_draft(db_path, grant_id)             -> draft dict | None
    list_upcoming_deadlines(db_path, ...)    -> list[dict]
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator, Optional

# --- Schema ---------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id TEXT NOT NULL,
    channel_id   TEXT NOT NULL DEFAULT '',
    org_name     TEXT,
    mission      TEXT NOT NULL,
    focus_areas  TEXT,                       -- JSON array of strings
    budget_min   INTEGER,
    budget_max   INTEGER,
    geography    TEXT,
    created_at   TEXT DEFAULT (datetime('now')),
    updated_at   TEXT DEFAULT (datetime('now')),
    UNIQUE(workspace_id, channel_id)
);

CREATE TABLE IF NOT EXISTS grants (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    workspace_id  TEXT NOT NULL DEFAULT '',
    channel_id    TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL,
    ext_id        TEXT NOT NULL,
    title         TEXT NOT NULL,
    funder        TEXT,
    amount        TEXT,
    deadline      TEXT,                       -- ISO date string, e.g. 2026-08-01
    url           TEXT,
    fit_score     INTEGER,
    fit_reason    TEXT,
    status        TEXT DEFAULT 'new',
    created_at    TEXT DEFAULT (datetime('now')),
    UNIQUE(workspace_id, channel_id, source, ext_id)
);

CREATE INDEX IF NOT EXISTS idx_grants_scope
    ON grants(workspace_id, channel_id);
CREATE INDEX IF NOT EXISTS idx_grants_deadline
    ON grants(deadline);

CREATE TABLE IF NOT EXISTS drafts (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    grant_id   INTEGER NOT NULL REFERENCES grants(id) ON DELETE CASCADE,
    thread_ts  TEXT,
    content    TEXT NOT NULL,
    created_at TEXT DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_drafts_grant
    ON drafts(grant_id);
"""


# --- Connection -----------------------------------------------------------

@contextmanager
def connect(db_path: str) -> Iterator[sqlite3.Connection]:
    """Yield a sqlite3 connection with sensible pragmas and Row factory.

    Commits on clean exit, rolls back on exception, always closes.
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    # Sensible pragmas: enforce FKs, use WAL for concurrent reads, be patient
    # under lock contention, and balance durability vs. speed for a demo DB.
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str) -> None:
    """Create tables/indexes if they do not exist. Idempotent; safe on startup."""
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)


def _row_to_dict(row: Optional[sqlite3.Row]) -> Optional[dict[str, Any]]:
    return dict(row) if row is not None else None


# --- Profiles -------------------------------------------------------------

def upsert_profile(
    db_path: str,
    *,
    workspace_id: str,
    channel_id: str = "",
    mission: str,
    org_name: Optional[str] = None,
    focus_areas: Optional[list[str]] = None,
    budget_min: Optional[int] = None,
    budget_max: Optional[int] = None,
    geography: Optional[str] = None,
) -> dict[str, Any]:
    """Insert or update the mission profile for (workspace_id, channel_id).

    ``focus_areas`` is stored as a JSON array. Returns the stored profile dict
    (with ``focus_areas`` decoded back to a list).
    """
    focus_json = json.dumps(focus_areas or [])
    with connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO profiles
                (workspace_id, channel_id, org_name, mission, focus_areas,
                 budget_min, budget_max, geography, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(workspace_id, channel_id) DO UPDATE SET
                org_name    = excluded.org_name,
                mission     = excluded.mission,
                focus_areas = excluded.focus_areas,
                budget_min  = excluded.budget_min,
                budget_max  = excluded.budget_max,
                geography   = excluded.geography,
                updated_at  = datetime('now')
            """,
            (
                workspace_id,
                channel_id,
                org_name,
                mission,
                focus_json,
                budget_min,
                budget_max,
                geography,
            ),
        )
    profile = get_profile(db_path, workspace_id, channel_id)
    assert profile is not None  # just written
    return profile


def get_profile(
    db_path: str, workspace_id: str, channel_id: str = ""
) -> Optional[dict[str, Any]]:
    """Return the mission profile for the scope, or None. ``focus_areas`` decoded."""
    with connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM profiles
            WHERE workspace_id = ? AND channel_id = ?
            """,
            (workspace_id, channel_id),
        ).fetchone()
    profile = _row_to_dict(row)
    if profile is not None:
        try:
            profile["focus_areas"] = json.loads(profile.get("focus_areas") or "[]")
        except (TypeError, ValueError):
            profile["focus_areas"] = []
    return profile


# --- Grants ---------------------------------------------------------------

def record_grant(
    db_path: str,
    *,
    workspace_id: str = "",
    channel_id: str = "",
    source: str,
    ext_id: str,
    title: str,
    funder: Optional[str] = None,
    amount: Optional[str] = None,
    deadline: Optional[str] = None,
    url: Optional[str] = None,
    fit_score: Optional[int] = None,
    fit_reason: Optional[str] = None,
    status: str = "new",
) -> tuple[int, bool]:
    """Insert a grant, deduped on (workspace, channel, source, ext_id).

    Returns ``(grant_id, is_new)``. If the grant was already seen, the existing
    row is left untouched and ``is_new`` is False — so /grant-scan won't repost.
    """
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO grants
                (workspace_id, channel_id, source, ext_id, title, funder,
                 amount, deadline, url, fit_score, fit_reason, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(workspace_id, channel_id, source, ext_id) DO NOTHING
            """,
            (
                workspace_id,
                channel_id,
                source,
                ext_id,
                title,
                funder,
                amount,
                deadline,
                url,
                fit_score,
                fit_reason,
                status,
            ),
        )
        if cur.rowcount and cur.lastrowid:
            return int(cur.lastrowid), True
        # Conflict: fetch the existing id.
        row = conn.execute(
            """
            SELECT id FROM grants
            WHERE workspace_id = ? AND channel_id = ? AND source = ? AND ext_id = ?
            """,
            (workspace_id, channel_id, source, ext_id),
        ).fetchone()
        return int(row["id"]), False


# ARCHITECTURE.md names this insert_grant; keep it as an alias of record_grant.
insert_grant = record_grant


def has_seen_grant(
    db_path: str,
    *,
    source: str,
    ext_id: str,
    workspace_id: str = "",
    channel_id: str = "",
) -> bool:
    """True if this grant was already recorded for the scope (dedupe check)."""
    with connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT 1 FROM grants
            WHERE workspace_id = ? AND channel_id = ? AND source = ? AND ext_id = ?
            LIMIT 1
            """,
            (workspace_id, channel_id, source, ext_id),
        ).fetchone()
    return row is not None


def list_grants(
    db_path: str,
    *,
    workspace_id: str = "",
    channel_id: str = "",
    status: Optional[str] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List grants for a scope, newest first. Optionally filter by ``status``."""
    query = [
        "SELECT * FROM grants WHERE workspace_id = ? AND channel_id = ?",
    ]
    params: list[Any] = [workspace_id, channel_id]
    if status is not None:
        query.append("AND status = ?")
        params.append(status)
    query.append("ORDER BY created_at DESC, id DESC LIMIT ?")
    params.append(int(limit))
    with connect(db_path) as conn:
        rows = conn.execute(" ".join(query), params).fetchall()
    return [dict(r) for r in rows]


def set_grant_status(db_path: str, grant_id: int, status: str) -> None:
    """Update a grant's lifecycle status (new/posted/drafting/drafted)."""
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE grants SET status = ? WHERE id = ?",
            (status, grant_id),
        )


def list_upcoming_deadlines(
    db_path: str,
    *,
    workspace_id: str = "",
    channel_id: str = "",
    within_days: Optional[int] = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List grants with a deadline today or later, soonest first.

    Only rows with a non-null, parseable ISO ``deadline`` are returned. If
    ``within_days`` is given, restrict to deadlines within that many days.
    Powers the scheduled Slack reminders.
    """
    query = [
        "SELECT * FROM grants",
        "WHERE workspace_id = ? AND channel_id = ?",
        "AND deadline IS NOT NULL AND deadline != ''",
        "AND date(deadline) >= date('now')",
    ]
    params: list[Any] = [workspace_id, channel_id]
    if within_days is not None:
        query.append("AND date(deadline) <= date('now', ? || ' days')")
        params.append(int(within_days))
    query.append("ORDER BY date(deadline) ASC, id ASC LIMIT ?")
    params.append(int(limit))
    with connect(db_path) as conn:
        rows = conn.execute(" ".join(query), params).fetchall()
    return [dict(r) for r in rows]


# --- Drafts ---------------------------------------------------------------

def save_draft(
    db_path: str,
    grant_id: int,
    content: str,
    thread_ts: Optional[str] = None,
) -> int:
    """Persist a generated draft linked to a grant. Returns the new draft id."""
    with connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO drafts (grant_id, thread_ts, content)
            VALUES (?, ?, ?)
            """,
            (grant_id, thread_ts, content),
        )
        return int(cur.lastrowid)


def get_draft(db_path: str, grant_id: int) -> Optional[dict[str, Any]]:
    """Return the most recent draft for a grant, or None."""
    with connect(db_path) as conn:
        row = conn.execute(
            """
            SELECT * FROM drafts
            WHERE grant_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (grant_id,),
        ).fetchone()
    return _row_to_dict(row)


# --- Inline self-check ----------------------------------------------------

if __name__ == "__main__":
    import os
    import tempfile

    tmpdir = tempfile.mkdtemp(prefix="granthawk_selfcheck_")
    db = os.path.join(tmpdir, "selfcheck.db")

    init_db(db)
    init_db(db)  # idempotent — second call must not error

    prof = upsert_profile(
        db,
        workspace_id="T123",
        channel_id="C999",
        org_name="Riverside Reading Room",
        mission="Close the youth literacy and digital-access gap in rural and low-income communities.",
        focus_areas=["youth literacy", "digital access", "rural education"],
        budget_min=10_000,
        budget_max=75_000,
        geography="US-MW",
    )
    assert prof["mission"].startswith("Close the youth")
    assert prof["focus_areas"] == ["youth literacy", "digital access", "rural education"]

    # upsert again → still one row, mission updated
    upsert_profile(
        db,
        workspace_id="T123",
        channel_id="C999",
        mission="Reduce food insecurity statewide.",
        focus_areas=["food security"],
    )
    got = get_profile(db, "T123", "C999")
    assert got is not None and got["mission"].endswith("statewide.")
    assert get_profile(db, "T123", "MISSING") is None

    assert not has_seen_grant(db, source="rts", ext_id="g-1",
                              workspace_id="T123", channel_id="C999")
    gid, is_new = record_grant(
        db,
        workspace_id="T123",
        channel_id="C999",
        source="rts",
        ext_id="g-1",
        title="Rural Nutrition Innovation Grant",
        funder="USDA",
        amount="$50,000",
        deadline="2026-08-15",
        url="https://example.org/grants/g-1",
        fit_score=87,
        fit_reason="Strong overlap: rural + food security.",
        status="new",
    )
    assert is_new is True
    assert has_seen_grant(db, source="rts", ext_id="g-1",
                          workspace_id="T123", channel_id="C999")

    # re-record same grant → dedupe, same id, is_new False
    gid2, is_new2 = record_grant(
        db, workspace_id="T123", channel_id="C999",
        source="rts", ext_id="g-1", title="dup",
    )
    assert gid2 == gid and is_new2 is False

    # a past-deadline grant should NOT appear in upcoming deadlines
    record_grant(db, workspace_id="T123", channel_id="C999",
                 source="rts", ext_id="g-old", title="Expired grant",
                 deadline="2000-01-01")

    set_grant_status(db, gid, "posted")
    posted = list_grants(db, workspace_id="T123", channel_id="C999",
                         status="posted")
    assert len(posted) == 1 and posted[0]["id"] == gid

    upcoming = list_upcoming_deadlines(db, workspace_id="T123", channel_id="C999")
    assert [g["ext_id"] for g in upcoming] == ["g-1"], upcoming

    within = list_upcoming_deadlines(db, workspace_id="T123", channel_id="C999",
                                     within_days=1)
    assert within == []  # deadline is >1 day out

    draft_id = save_draft(db, gid, "## Draft\nExecutive summary...", thread_ts="1.2")
    assert isinstance(draft_id, int)
    draft = get_draft(db, gid)
    assert draft is not None and draft["content"].startswith("## Draft")

    print("OK")
