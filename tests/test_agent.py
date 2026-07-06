"""Agent-brain tests via the CLI seam (`run_agent`) — no Slack, no network, no LLM.

Owner: qa-tester.

These guard the demo happy-path (relevance ranking) and the loop guardrails
(bounded iterations, always-terminates, graceful degradation). Everything runs
in DEMO MODE with the stub scorer (see conftest.deterministic_env), so results
are deterministic and hermetic.
"""

from __future__ import annotations

import pytest

from tests.conftest import run_search


# ==========================================================================
# 1. Demo-mode relevance — the make-or-break for the demo.
# ==========================================================================
def test_demo_relevance_ranks_on_mission_grants_high(youth_profile):
    """A youth-digital-literacy profile yields >=3 cards, a strong top fit, and a
    descending ranking. This is the core thing a judge watches on screen."""
    updates = run_search(youth_profile)

    cards = [u.data for u in updates if u.kind == "grant_card"]
    assert len(cards) >= 3, f"expected >=3 grant cards, got {len(cards)}"

    scores = [c["fit_score"] for c in cards]
    # Top card must be a confident match.
    assert scores[0] >= 75, f"top fit_score should be >=75, got {scores[0]}"
    # Cards must arrive ranked best-first (agent sorts descending).
    assert scores == sorted(scores, reverse=True), f"cards not descending: {scores}"

    # A 'done' event always terminates the stream, with counts.
    done = [u for u in updates if u.kind == "done"]
    assert len(done) == 1
    assert done[-1] is updates[-1], "done must be the final event"
    assert done[-1].data["counts"]["cards"] == len(cards)


def test_top_card_is_topically_on_mission(youth_profile):
    """The #1 card is actually about the org's topic (digital/youth/literacy),
    not just numerically highest — protects against a scorer that ranks noise."""
    cards = [u.data for u in run_search(youth_profile) if u.kind == "grant_card"]
    top_title = cards[0]["title"].lower()
    assert any(kw in top_title for kw in ("digital", "youth", "literacy", "computing")), top_title


def test_offtopic_profile_scores_near_zero(offtopic_profile):
    """An obviously off-mission profile (marine vet rescue) against the curated
    education grants must score low — the negative control for relevance."""
    cards = [u.data for u in run_search(offtopic_profile) if u.kind == "grant_card"]
    assert cards, "pipeline should still produce cards even for an off-topic org"
    top = cards[0]["fit_score"]
    # Curated grants share no focus/mission/workspace tokens with marine-vet work.
    assert top <= 20, f"off-topic top score should be near 0, got {top}"


def test_relevance_gap_between_on_and_off_topic(youth_profile, offtopic_profile):
    """On-mission must clearly out-score off-mission for the SAME grant set —
    the property the fit score exists to demonstrate."""
    on = [u.data for u in run_search(youth_profile) if u.kind == "grant_card"]
    off = [u.data for u in run_search(offtopic_profile) if u.kind == "grant_card"]
    assert on[0]["fit_score"] - off[0]["fit_score"] >= 40


# ==========================================================================
# 2. Bounded loop — anti-unbounded guardrail + always terminates.
# ==========================================================================
def test_max_iterations_caps_scored_cards(youth_profile):
    """max_iterations=2 must yield at most 2 scored cards and still terminate."""
    updates = run_search(youth_profile, max_iterations=2)
    cards = [u for u in updates if u.kind == "grant_card"]
    assert len(cards) <= 2, f"iteration cap breached: {len(cards)} cards"

    done = [u for u in updates if u.kind == "done"]
    assert done and done[-1] is updates[-1], "loop must end on a single final 'done'"
    assert done[-1].data["counts"]["iterations"] <= 2


def test_iteration_cap_is_floored_at_one(youth_profile):
    """A degenerate cap (0) is floored to 1 — never zero, never negative."""
    updates = run_search(youth_profile, max_iterations=0)
    cards = [u for u in updates if u.kind == "grant_card"]
    assert 1 <= len(cards) <= 1
    assert updates[-1].kind == "done"


def test_run_always_ends_with_done_event(youth_profile):
    """No matter the path, the final event is exactly one 'done' (render contract)."""
    for cap in (1, 3, 6):
        updates = run_search(youth_profile, max_iterations=cap)
        assert updates[-1].kind == "done", f"cap={cap} did not end on done"
        assert sum(u.kind == "done" for u in updates) == 1


# ==========================================================================
# 4. Graceful degradation — no key, no network, no crash.
# ==========================================================================
def test_pipeline_yields_stub_labelled_cards_without_api_key(youth_profile):
    """With no ANTHROPIC_API_KEY the cards still come through, scored by the
    clearly-labelled stub scorer (never crashes on a missing key)."""
    cards = [u.data for u in run_search(youth_profile) if u.kind == "grant_card"]
    assert cards
    assert all(isinstance(c["fit_score"], int) for c in cards)
    # The stub scorer self-identifies in the reason so the demo is honest.
    assert "stub scorer" in cards[0]["fit_reason"]


def test_draft_branch_yields_stub_draft_without_api_key(youth_profile):
    """The draft branch degrades to a labelled stub skeleton, not an exception."""
    from granthawk.agent import run_agent

    grant = {
        "title": "Rural Youth Digital Literacy & Coding Fund",
        "funder": "U.S. Department of Education",
        "amount": "$25,000 - $75,000",
        "ext_id": "ED-GRANTS-YDL-2026",
    }
    updates = list(run_agent(
        "draft application",
        {"intent": "draft", "profile": youth_profile, "grant": grant, "grant_id": None},
    ))
    drafts = [u for u in updates if u.kind == "draft"]
    assert len(drafts) == 1
    md = drafts[0].data["markdown"]
    assert "LLM disabled" in md  # stub self-label
    # All five required application sections are present.
    for section in ("## Summary", "## Organizational Fit", "## Project Plan",
                    "## Budget Justification", "## Expected Outcomes"):
        assert section in md, f"missing section {section}"
    assert updates[-1].kind == "done"


def test_discovery_failure_degrades_to_fixtures(monkeypatch, youth_profile):
    """Simulate a real network outage (not demo mode): if Grants.gov is
    unreachable, discovery must fall back to curated fixtures and still produce
    cards + a terminal 'done' — never crash the demo."""
    # Turn OFF demo mode so we exercise the LIVE discovery path...
    monkeypatch.delenv("GRANTHAWK_DEMO_MODE", raising=False)
    # ...then make every Grants.gov HTTP call fail like an offline machine would.
    import httpx
    from granthawk.tools import grant_sources_mcp

    def _boom(*args, **kwargs):
        raise httpx.ConnectError("simulated offline: name resolution failed")

    monkeypatch.setattr(grant_sources_mcp.httpx, "post", _boom)

    updates = run_search(youth_profile)
    cards = [u for u in updates if u.kind == "grant_card"]
    assert cards, "discovery outage should fall back to fixtures, not zero cards"
    assert updates[-1].kind == "done"
    # No 'error' event should surface — the fallback is transparent to the user.
    assert not any(u.kind == "error" for u in updates)


def test_rts_grounding_survives_offline(monkeypatch, youth_profile):
    """If the RTS live path were taken and failed, grounding falls back to the
    bundled workspace fixtures rather than raising. Here we assert the adapter
    itself never raises and always returns normalized hits."""
    from granthawk.tools import rts_search

    hits = rts_search.search_workspace_context("youth digital literacy rural")
    assert isinstance(hits, list) and hits
    # Every hit is normalized to the canonical shape.
    for h in hits:
        assert set(rts_search._HIT_KEYS).issubset(h.keys())
