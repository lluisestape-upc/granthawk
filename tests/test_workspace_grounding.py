"""Workspace grounding — the core differentiator (RTS evidence in scoring + drafts).

Owner: qa-tester.

Item 6: assert the RTS workspace-context evidence actually surfaces in the
fit_reason AND the draft markdown. This is what makes GrantHawk score and write
in the org's REAL voice instead of generic boilerplate — the thing the demo
sells. If this regressed, the pipeline would still "work" but lose its edge, so
it gets its own guard.
"""

from __future__ import annotations

import pytest

from granthawk.tools import rts_search
from tests.conftest import run_search


def test_workspace_fixtures_present_and_normalized():
    """The bundled workspace fixtures load and normalize to the canonical hit shape
    (the offline grounding source when no RTS token is configured)."""
    hits = rts_search.search_workspace_context("youth digital literacy rural coding")
    assert hits, "workspace grounding fixtures must be available offline"
    for h in hits:
        assert set(rts_search._HIT_KEYS).issubset(h.keys())
    # The fixtures contain the org's real evidence (impact numbers / program names).
    joined = " ".join(h["text"] for h in hits).lower()
    assert "code club" in joined or "digital divide" in joined


def test_fit_reason_carries_workspace_evidence(youth_profile):
    """Each scored card's fit_reason cites workspace grounding — the evidence and
    the overlap count both appear (proof RTS context fed the score)."""
    cards = [u.data for u in run_search(youth_profile) if u.kind == "grant_card"]
    assert cards
    top_reason = cards[0]["fit_reason"]
    # Stub scorer format embeds workspace-history overlap + an evidence snippet.
    assert "workspace-history overlap" in top_reason
    assert "workspace evidence" in top_reason
    # The card also reports how many workspace hits grounded it.
    assert cards[0]["workspace_hits"] >= 1


def test_grounding_query_targets_the_grant_topic(youth_profile):
    """The RTS grounding query is built from the grant title + focus areas, so it
    pulls topically-relevant workspace history (not a generic query)."""
    from granthawk.agent import _grounding_query

    grant = {"title": "Rural Youth Digital Literacy & Coding Fund"}
    q = _grounding_query(grant, youth_profile)
    assert "Digital Literacy" in q
    assert "youth" in q  # focus areas folded in


def test_draft_markdown_reuses_real_workspace_outcomes(youth_profile):
    """The stub draft injects the org's REAL Slack history (impact numbers, prior
    program names) so the application reads in the org's authentic voice."""
    from granthawk.agent import run_agent

    grant = {
        "title": "Rural Youth Digital Literacy & Coding Fund",
        "funder": "U.S. Department of Education",
        "ext_id": "ED-GRANTS-YDL-2026",
    }
    updates = list(run_agent("draft application",
                             {"intent": "draft", "profile": youth_profile,
                              "grant": grant, "grant_id": None}))
    md = [u for u in updates if u.kind == "draft"][0].data["markdown"]

    # Real evidence from the workspace fixtures must appear in the draft body.
    lowered = md.lower()
    grounded_signals = ["code club", "240", "digital divide", "brightpath", "1,900", "1,120"]
    assert any(sig in lowered for sig in grounded_signals), (
        "draft did not reuse any real workspace evidence — grounding regressed"
    )
    # And it exposes the grounding under the org-fit section explicitly.
    assert "workspace history" in lowered


def test_grounding_evidence_snippet_is_nonempty():
    """context_evidence_snippet returns a real quoted phrase for the fit_reason."""
    hits = rts_search.search_workspace_context("digital literacy youth")
    snippet = rts_search.context_evidence_snippet(hits)
    assert snippet.startswith("workspace evidence:")
    assert snippet != 'workspace evidence: "..."'
