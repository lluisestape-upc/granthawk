"""Slack renderer seam — feed real run_agent events through slack_app helpers.

Owner: qa-tester.

Item 5: without a live Slack connection, verify the pure rendering seam:
    - _extract_grants / _extract_draft correctly pull payloads from AgentUpdates,
    - grant_card_blocks() / _draft_blocks() build valid Block Kit (list of dicts
      with section/actions) without raising,
    - the draft button `value` packs and unpacks losslessly and stays <=2000 chars.

slack_app imports slack_bolt at module load; if it isn't installed the whole
file is skipped (so the suite still runs on a machine without the Slack SDK).
"""

from __future__ import annotations

import json

import pytest

# slack_app pulls in slack_bolt at import; skip cleanly if unavailable.
slack_app = pytest.importorskip("granthawk.slack_app")

from tests.conftest import run_search


def _block_types(blocks) -> set:
    return {b.get("type") for b in blocks}


# ==========================================================================
# _extract_grants — pull the flat grant dict out of a 'grant_card' event.
# ==========================================================================
def test_extract_grants_from_real_grant_card_event(youth_profile):
    """A real 'grant_card' AgentUpdate yields exactly one grant with a stable id
    (grant_id normalized to 'id' for the card + draft button)."""
    card_updates = [u for u in run_search(youth_profile) if u.kind == "grant_card"]
    assert card_updates

    grants = slack_app._extract_grants(card_updates[0])
    assert len(grants) == 1
    g = grants[0]
    # grant_id was normalized to `id` so the button carries a stable identifier.
    assert g["id"] is not None
    assert g["id"] == card_updates[0].data["grant_id"]
    assert g["title"] and isinstance(g["fit_score"], int)


def test_extract_grants_ignores_non_card_events(youth_profile):
    """Status / tool_call / done events carry no grant — extractor returns []."""
    for u in run_search(youth_profile):
        if u.kind != "grant_card":
            assert slack_app._extract_grants(u) == []


# ==========================================================================
# grant_card_blocks — valid Block Kit, section + actions present.
# ==========================================================================
def test_grant_card_blocks_are_valid_block_kit(youth_profile):
    """Every grant card renders as a list of dict blocks including a section and
    an actions block with the Draft button — and never raises."""
    card = [u for u in run_search(youth_profile) if u.kind == "grant_card"][0]
    grant = slack_app._extract_grants(card)[0]

    blocks = slack_app.grant_card_blocks(grant)
    assert isinstance(blocks, list) and blocks
    assert all(isinstance(b, dict) and "type" in b for b in blocks)
    types = _block_types(blocks)
    assert "section" in types and "actions" in types

    # The actions block holds the Draft button with the canonical action_id.
    actions = [b for b in blocks if b["type"] == "actions"][0]
    button = actions["elements"][0]
    assert button["action_id"] == slack_app.ACTION_DRAFT_GRANT
    assert button["value"]  # non-empty packed value


def test_grant_card_blocks_tolerate_sparse_grant():
    """A near-empty grant still renders without raising (optional-safe)."""
    blocks = slack_app.grant_card_blocks({"title": "Bare grant"})
    assert isinstance(blocks, list) and blocks
    assert "section" in _block_types(blocks)


# ==========================================================================
# Draft button value — pack/unpack round-trip + Slack's 2000-char cap.
# ==========================================================================
def test_draft_button_value_packs_and_unpacks(youth_profile):
    """The button value is JSON that unpacks back to the grant's key fields."""
    card = [u for u in run_search(youth_profile) if u.kind == "grant_card"][0]
    grant = slack_app._extract_grants(card)[0]

    packed = slack_app._pack_grant_value(grant)
    assert isinstance(packed, str)
    assert len(packed) <= 2000, "Slack caps action value at 2000 chars"

    unpacked = slack_app._unpack_grant_value(packed)
    assert unpacked["id"] == grant["id"]
    assert unpacked["title"].startswith(grant["title"][:50])
    assert unpacked["url"] == grant.get("url")


def test_unpack_grant_value_is_robust_to_garbage():
    """A malformed value yields {} rather than raising (defensive)."""
    assert slack_app._unpack_grant_value("not json {{{") == {}
    assert slack_app._unpack_grant_value("") == {}


def test_pack_value_truncates_giant_fields():
    """An absurdly long title still produces a <=2000-char value."""
    packed = slack_app._pack_grant_value({"id": 1, "title": "x" * 5000, "funder": "y" * 5000})
    assert len(packed) <= 2000


# ==========================================================================
# _extract_draft + _draft_blocks — the drafting render path.
# ==========================================================================
def test_extract_draft_from_real_draft_event(youth_profile):
    """A real 'draft' AgentUpdate exposes grant_id + content (from markdown)."""
    from granthawk.agent import run_agent

    grant = {"title": "Rural Youth Digital Literacy & Coding Fund", "ext_id": "ED-GRANTS-YDL-2026"}
    updates = list(run_agent("draft application",
                             {"intent": "draft", "profile": youth_profile,
                              "grant": grant, "grant_id": None}))
    draft_update = [u for u in updates if u.kind == "draft"][0]

    draft = slack_app._extract_draft(draft_update)
    assert draft is not None
    assert draft["content"] and "## Summary" in draft["content"]


def test_draft_blocks_are_valid_and_chunk_long_content():
    """_draft_blocks builds valid Block Kit and splits >3000-char content across
    multiple section blocks (Slack's per-block text cap)."""
    long_md = "## Summary\n" + ("lorem ipsum " * 600)  # > 3000 chars
    blocks = slack_app._draft_blocks("Big Grant", long_md)
    assert isinstance(blocks, list)
    assert all(isinstance(b, dict) and "type" in b for b in blocks)
    section_blocks = [b for b in blocks if b["type"] == "section"]
    # Header section + at least 2 chunked body sections.
    assert len(section_blocks) >= 3
    assert all(len(b["text"]["text"]) <= 3000 for b in section_blocks)


def test_draft_blocks_handle_empty_content():
    """Empty draft content still renders a valid (non-raising) block list."""
    blocks = slack_app._draft_blocks("Grant", "")
    assert isinstance(blocks, list) and blocks
    assert "section" in _block_types(blocks)
