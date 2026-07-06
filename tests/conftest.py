"""Shared pytest fixtures + hygiene for the GrantHawk suite.

Owner: qa-tester.

The whole suite is engineered to be FAST and DETERMINISTIC:
    - No network. Grant discovery is forced into DEMO MODE (curated fixtures) and
      RTS grounding uses the bundled workspace fixtures (no RTS token). The tests
      that must simulate an outage monkeypatch the HTTP layer directly.
    - No LLM. ANTHROPIC_API_KEY is scrubbed from the environment so both the fit
      scorer and the drafter take their deterministic stub paths.
    - No shared state. Every test that persists uses a tmp_path DB, and the demo /
      env flags are set per-test via an autouse fixture so nothing leaks between
      tests or picks up the developer's real .env.

`config.py` reads os.environ live (Config.from_env()), so setting env vars in a
fixture is enough to steer the whole pipeline — no import-time patching needed.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# Make `import granthawk` work without installing the package (PYTHONPATH=src is
# also set by the runner, but belt-and-suspenders so `pytest` works bare too).
_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


# Env vars this suite owns; cleared/normalized before every test so a developer's
# real .env (ANTHROPIC_API_KEY, RTS_API_KEY, a stray DB path) can't taint a run.
_MANAGED_ENV = (
    "ANTHROPIC_API_KEY",
    "RTS_API_KEY",
    "RTS_API_BASE_URL",
    "GRANTHAWK_DEMO_MODE",
    "GRANTHAWK_DB_PATH",
    "DB_PATH",
    "GRANTHAWK_MAX_ITERATIONS",
    "GRANTHAWK_MODEL",
    "ANTHROPIC_MODEL",
)


@pytest.fixture(autouse=True)
def deterministic_env(monkeypatch, tmp_path):
    """Force the hermetic demo configuration for every test.

    - DEMO MODE on  -> discovery uses curated on-mission fixtures (deterministic).
    - No ANTHROPIC_API_KEY -> stub scorer + stub drafter (no LLM, no network).
    - No RTS token  -> RTS grounding uses bundled workspace fixtures (no network).
    - DB defaults to a per-test tmp file so nothing writes the repo's granthawk.db.
    - Network is BLOCKED by default (see below). Demo mode makes *discovery*
      deterministic, but the agent still calls `enrich_grant` per grant, which
      hits LIVE Grants.gov (~1s each, with tenacity retries). Left live, that
      makes the suite slow AND non-deterministic (network-dependent) — and it's
      a real demo risk (documented in docs/QA_REPORT.md). We stub the HTTP layer
      so enrichment/discovery take their offline-fixture fallback. The one test
      that *simulates* an outage re-patches httpx.post itself.

    Individual tests may override (e.g. clear demo mode to test degradation).
    """
    for name in _MANAGED_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GRANTHAWK_DEMO_MODE", "1")
    monkeypatch.setenv("GRANTHAWK_DB_PATH", str(tmp_path / "granthawk_test.db"))

    # Block outbound HTTP so no test depends on Grants.gov/Slack being reachable.
    # The grant-source + RTS tools both catch exceptions and fall back to
    # bundled fixtures, so a raising httpx.post keeps behavior correct + fast.
    import httpx

    def _blocked(*args, **kwargs):  # pragma: no cover - trivial guard
        raise httpx.ConnectError("network disabled in tests (conftest)")

    monkeypatch.setattr(httpx, "post", _blocked)

    # tenacity retries the (now-failing) HTTP calls with an exponential backoff
    # that *sleeps* between attempts. In production that resilience is correct;
    # in tests those sleeps are pure wall-clock cost. Make the retry wait instant
    # so the suite stays fast without changing retry *behavior* (attempt counts).
    import time as _time

    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_a, **_k: None, raising=False)
    monkeypatch.setattr(_time, "sleep", lambda *_a, **_k: None)
    yield


@pytest.fixture
def db_path(tmp_path) -> str:
    """A fresh, initialized SQLite DB path for store-level tests."""
    from granthawk import store

    p = str(tmp_path / "store_test.db")
    store.init_db(p)
    return p


# --- Reusable domain fixtures ---------------------------------------------

@pytest.fixture
def youth_profile() -> dict:
    """The demo's on-mission profile: youth digital literacy in rural areas."""
    return {
        "mission": "Improve digital literacy for youth in rural and underserved communities",
        "focus_areas": ["youth", "digital literacy", "education", "rural"],
        "budget_min": 10000,
        "budget_max": 100000,
        "geography": "rural US",
    }


@pytest.fixture
def offtopic_profile() -> dict:
    """A profile with zero overlap with the curated grants (must score ~0)."""
    return {
        "mission": "Marine mammal veterinary rescue along the Pacific coastline",
        "focus_areas": ["whales", "ocean wildlife", "veterinary surgery"],
        "budget_min": 5000,
        "budget_max": 20000,
        "geography": "Pacific coast",
    }


def run_search(profile: dict, *, max_iterations=None) -> list:
    """Drive the full discovery pipeline and collect every AgentUpdate.

    Helper (not a fixture) so tests can call it with different profiles/caps.
    """
    from granthawk.agent import run_agent

    kwargs = {} if max_iterations is None else {"max_iterations": max_iterations}
    return list(run_agent("find fresh grants for our mission", {"profile": profile}, **kwargs))
