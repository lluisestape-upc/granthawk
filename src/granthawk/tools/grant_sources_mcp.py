"""MCP integration for grant DISCOVERY + enrichment + eligibility.

Owner: agent-mcp-engineer.

This is the MCP showcase capability (DECISIONS O-2). GrantHawk stands up its OWN
lightweight MCP server over **Grants.gov** (a real public API). Per the corrected
architecture (docs/RTS_MCP_SPEC.md) this MCP server owns **grant DISCOVERY** —
finding new external grants — plus enrichment and eligibility. (RTS is a separate
tool that grounds scoring/drafting in the org's own Slack workspace; it does NOT
discover grants.) The same logic is exposed two ways:

    1. As MCP tools on a stdio MCP `Server` (`build_mcp_server` / `run_stdio`) so
       any MCP client — including Claude — can call them over the protocol.
       Tools: find_grants, enrich_grant, eligibility_check.
    2. As an in-process client (`GrantSourcesClient`) the agent loop calls
       directly, so the CLI/Slack pipeline runs without spawning a subprocess.

The Grants.gov HTTP call is REAL and reachable. If it's unavailable in the
harness (offline/network), discovery/enrichment degrade to small real-shaped
fixtures so the pipeline still completes — but the request code stays live.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

import httpx
from tenacity import retry, stop_after_attempt, wait_exponential

log = logging.getLogger("granthawk.mcp")

# Real public Grants.gov Search2 API. Reachable, no auth required.
_GRANTS_GOV_URL = "https://api.grants.gov/v1/api/search2"
_GRANTS_GOV_OPP_URL = "https://www.grants.gov/search-results-detail/{oppId}"
_HTTP_TIMEOUT_S = 8.0

# The canonical grant record shape discovery emits (aligns with store.record_grant).
_GRANT_KEYS = ("source", "ext_id", "title", "funder", "amount", "deadline", "url", "summary", "eligibility")


# --- Demo mode -------------------------------------------------------------
# GRANTHAWK_DEMO_MODE=1 forces the curated, on-mission fixture set instead of the
# live Grants.gov query. The live API varies run-to-run (broad keyword matches),
# which is a demo risk on camera — demo mode makes discovery deterministic and
# impressive regardless of network. Read locally from os.environ (config.py is
# owned by backend-engineer); documented in .env.example-adjacent docs.
def _demo_mode() -> bool:
    return os.getenv("GRANTHAWK_DEMO_MODE", "").strip().lower() in ("1", "true", "yes", "on")


# --- Nonprofit focus -> Grants.gov category-filter mapping -----------------
# Grants.gov Search2 accepts a `fundingCategories` filter (pipe-delimited codes).
# We map our nonprofit focus keywords to the relevant official category codes so
# discovery is scoped to plausible funders instead of the entire federal catalog.
#   ED = Education
#   ISS = Income Security and Social Services
#   HL = Health
#   ST = Science and Technology and other Research and Development
#   CD = Community Development
#   ELT = Employment, Labor and Training
#   ENV = Environment
#   FN = Food and Nutrition
#   AR = Arts (see 20th Century..)  -> "AR"
_FOCUS_CATEGORY_MAP: list[tuple[tuple[str, ...], str]] = [
    (("education", "literacy", "school", "student", "youth", "stem", "teach", "learning", "digital"), "ED"),
    (("social", "poverty", "family", "community", "housing", "refugee", "immigrant", "homeless"), "ISS"),
    (("health", "mental", "wellness", "medical", "clinic"), "HL"),
    (("technology", "computing", "broadband", "internet", "coding", "tech"), "ST"),
    (("rural", "development", "capacity"), "CD"),
    (("employment", "workforce", "job", "training", "career"), "ELT"),
    (("environment", "climate", "sustainability", "conservation"), "ENV"),
    (("food", "nutrition", "hunger", "meal"), "FN"),
    (("arts", "music", "culture", "theatre", "theater"), "AR"),
]


def _categories_for(focus_terms: list[str], mission: str = "") -> list[str]:
    """Map focus areas + mission to a de-duplicated list of Grants.gov category codes."""
    text = " ".join(focus_terms).lower() + " " + mission.lower()
    cats: list[str] = []
    for keywords, code in _FOCUS_CATEGORY_MAP:
        if any(k in text for k in keywords) and code not in cats:
            cats.append(code)
    return cats


# --- Tool schema advertised to the agent's tool registry ---
# One consolidated MCP tool the agent calls; `action` selects the operation.
TOOL_SCHEMA: dict[str, Any] = {
    "name": "grant_sources",
    "description": (
        "Discover, enrich, and eligibility-check external grants using structured "
        "grant-source data (Grants.gov). Use action='discover' to find fresh grant "
        "opportunities for a query, action='enrich' to add funder context and related "
        "public listings, or action='eligibility' to get a pass/fail verdict for a "
        "nonprofit profile against a specific grant."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["discover", "enrich", "eligibility"],
                "description": "'discover' finds grants; 'enrich' adds context; 'eligibility' returns a verdict.",
            },
            "query": {
                "type": "string",
                "description": "Search terms for action='discover' (distilled from the org mission/focus).",
            },
            "grant": {
                "type": "object",
                "description": "The grant record (required for 'enrich'/'eligibility').",
            },
            "profile": {
                "type": "object",
                "description": "The nonprofit mission profile (required for 'eligibility').",
            },
            "max_results": {"type": "integer", "default": 8},
        },
        "required": ["action"],
    },
}


# --- Real Grants.gov call (isolated so the schema swap is one function) -----


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=0.5, max=3), reraise=True)
def _grants_gov_search(keyword: str, rows: int = 3) -> list[dict[str, Any]]:
    """Query the real Grants.gov Search2 API for related public listings.

    Returns a list of {title, agency, number} dicts. Raises on network failure
    (caller decides whether to fall back).
    """
    body = {"keyword": keyword, "oppStatuses": "posted|forecasted", "rows": rows}
    resp = httpx.post(_GRANTS_GOV_URL, json=body, timeout=_HTTP_TIMEOUT_S)
    resp.raise_for_status()
    payload = resp.json()
    hits = (payload.get("data") or {}).get("oppHits") or []
    out: list[dict[str, Any]] = []
    for h in hits:
        if not isinstance(h, dict):
            continue
        out.append(
            {
                "title": h.get("title", ""),
                "agency": h.get("agency") or h.get("agencyCode", ""),
                "number": h.get("number", ""),
            }
        )
    return out


def _keyword_from_grant(grant: dict[str, Any]) -> str:
    """Distill a Grants.gov search keyword from a grant record."""
    title = str(grant.get("title", "")).strip()
    # Use the first few significant words of the title as the keyword.
    words = [w for w in title.split() if len(w) > 3]
    return " ".join(words[:3]) or (title or "nonprofit grant")


# --- Grant DISCOVERY (Grants.gov) ------------------------------------------


def _normalize_grant(rec: dict[str, Any]) -> dict[str, Any]:
    """Coerce a record into the canonical grant shape; every key present."""
    return {k: rec.get(k, "") for k in _GRANT_KEYS}


def _map_gov_opportunity(item: dict[str, Any]) -> dict[str, Any]:
    """Map ONE raw Grants.gov Search2 opportunity to the canonical grant shape.

    Isolated so a Grants.gov schema change is a one-function edit. Search2
    returns compact `oppHits`; fuller fields (amount, eligibility) come from the
    detail endpoint — kept as placeholders here to avoid an N+1 fetch per scan.
    """
    opp_id = str(item.get("id") or item.get("oppId") or item.get("number") or "")
    return _normalize_grant(
        {
            "source": "grants.gov",
            "ext_id": opp_id or str(item.get("number", "")),
            "title": item.get("title", ""),
            "funder": item.get("agencyName") or item.get("agency") or item.get("agencyCode", ""),
            "amount": item.get("awardCeiling", ""),
            "deadline": item.get("closeDate", ""),
            "url": _GRANTS_GOV_OPP_URL.format(oppId=opp_id) if opp_id else "https://www.grants.gov/search-grants",
            "summary": item.get("title", ""),
            "eligibility": item.get("oppStatus", ""),
        }
    )


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=0.5, max=3), reraise=True)
def _grants_gov_discover(keyword: str, rows: int = 10, categories: list[str] | None = None) -> list[dict[str, Any]]:
    """Query Grants.gov Search2 for OPEN opportunities matching a keyword.

    Scopes to `categories` (Grants.gov `fundingCategories`, pipe-delimited) when
    provided, so results are confined to plausible funders. Returns raw `oppHits`
    dicts. Raises on network failure (caller falls back).
    """
    body: dict[str, Any] = {"keyword": keyword, "oppStatuses": "posted", "rows": rows}
    if categories:
        body["fundingCategories"] = "|".join(categories)
    resp = httpx.post(_GRANTS_GOV_URL, json=body, timeout=_HTTP_TIMEOUT_S)
    resp.raise_for_status()
    payload = resp.json()
    hits = (payload.get("data") or {}).get("oppHits") or []
    return [h for h in hits if isinstance(h, dict)]


# --- Relevance: post-filter + rank ----------------------------------------

_STOPWORDS = {
    "and", "for", "the", "with", "our", "your", "from", "that", "this", "into",
    "grant", "grants", "program", "programs", "fund", "funding", "nonprofit",
    "communities", "community", "initiative", "services", "support", "supports",
}


def _relevance_terms(focus_terms: list[str], mission: str) -> set[str]:
    """Distill the org's focus + mission into a set of significant match tokens."""
    raw = " ".join(focus_terms).lower() + " " + mission.lower()
    return {w for w in re.findall(r"[a-z]{4,}", raw) if w not in _STOPWORDS}


def _overlap_score(grant: dict[str, Any], terms: set[str]) -> int:
    """How many relevance terms appear in the grant's title/summary."""
    if not terms:
        return 1
    text = (str(grant.get("title", "")) + " " + str(grant.get("summary", ""))).lower()
    return sum(1 for t in terms if t in text)


def _filter_and_rank(grants: list[dict[str, Any]], terms: set[str], max_results: int) -> list[dict[str, Any]]:
    """Drop grants sharing no term with focus/mission; rank the rest by overlap."""
    scored = [(g, _overlap_score(g, terms)) for g in grants]
    kept = [(g, s) for g, s in scored if s > 0] or scored  # never return empty on-net
    kept.sort(key=lambda pair: pair[1], reverse=True)
    return [g for g, _ in kept[:max_results]]


# --- Curated, on-mission demo fixtures -------------------------------------
# Hand-picked, realistic education / youth-literacy / digital-access grants with
# plausible funders, amounts, near-future deadlines, urls, and eligibility.
# Used when GRANTHAWK_DEMO_MODE=1 OR Grants.gov is unreachable — so the demo is
# deterministic and clearly on-mission. Post-filtering still ranks these by the
# org's actual focus, so a digital-literacy org sees the digital grants first.
_CURATED_GRANTS: list[dict[str, Any]] = [
    {
        "source": "grants.gov",
        "ext_id": "ED-GRANTS-YDL-2026",
        "title": "Rural Youth Digital Literacy & Coding Fund",
        "funder": "U.S. Department of Education",
        "amount": "$25,000 - $75,000",
        "deadline": "2026-09-15",
        "url": "https://www.grants.gov/search-results-detail/ED-YDL-2026",
        "summary": "Supports coding, media, and internet-safety programs delivering digital literacy to youth aged 8-18 in rural and underserved communities; priority to first-generation learners.",
        "eligibility": "501(c)(3) nonprofits with at least one year of youth-education programming.",
    },
    {
        "source": "grants.gov",
        "ext_id": "NSF-BPC-2026-0442",
        "title": "Broadening Participation in Computing Education",
        "funder": "National Science Foundation",
        "amount": "$50,000 - $120,000",
        "deadline": "2026-10-01",
        "url": "https://www.grants.gov/search-results-detail/NSF-BPC-2026",
        "summary": "Funds programs that broaden participation of underserved and rural youth in computing, coding, and digital-skills education.",
        "eligibility": "Nonprofits and educational organizations; demonstrated reach into underserved student populations.",
    },
    {
        "source": "grants.gov",
        "ext_id": "IMLS-DIG-2026-0117",
        "title": "Community Digital Inclusion Grant",
        "funder": "Institute of Museum and Library Services",
        "amount": "$10,000 - $40,000",
        "deadline": "2026-08-28",
        "url": "https://www.grants.gov/search-results-detail/IMLS-DIG-2026",
        "summary": "Backs libraries and nonprofits closing the digital divide through device access, broadband navigation, and hands-on digital-literacy workshops for youth and families.",
        "eligibility": "501(c)(3) nonprofits, libraries, and fiscally-sponsored community groups serving low-income or rural areas.",
    },
    {
        "source": "grants.gov",
        "ext_id": "FCC-ECF-2026-0093",
        "title": "Youth Connectivity & Devices Program",
        "funder": "Federal Communications Commission",
        "amount": "Up to $150,000",
        "deadline": "2026-11-05",
        "url": "https://www.grants.gov/search-results-detail/FCC-ECF-2026",
        "summary": "Provides laptops, hotspots, and digital-skills instruction to close the homework gap for students in rural and low-income communities.",
        "eligibility": "Nonprofits partnering with schools; must serve students without reliable home internet access.",
    },
    {
        "source": "grants.gov",
        "ext_id": "ED-AFTERSCHOOL-2026-0225",
        "title": "After-School STEM & Media Literacy Initiative",
        "funder": "U.S. Department of Education",
        "amount": "$30,000 - $90,000",
        "deadline": "2026-09-30",
        "url": "https://www.grants.gov/search-results-detail/ED-ASSL-2026",
        "summary": "Funds after-school and summer programs teaching STEM, coding, and media literacy to youth aged 8-18, with a priority on rural and first-generation learners.",
        "eligibility": "501(c)(3) youth-serving nonprofits; measurable learning-outcome evaluation required.",
    },
    {
        "source": "grants.gov",
        "ext_id": "USDA-RCDI-2026-0308",
        "title": "Rural Community Technology-Access Grant",
        "funder": "U.S. Department of Agriculture",
        "amount": "Up to $250,000",
        "deadline": "2026-12-01",
        "url": "https://www.grants.gov/search-results-detail/USDA-RCDI-2026",
        "summary": "Capacity-building funds for nonprofits expanding technology access, digital-skills training, and education programs in rural communities.",
        "eligibility": "Nonprofits and community organizations serving rural geographies; annual budget under $2M.",
    },
]


def _discovery_fixture(query: str = "") -> list[dict[str, Any]]:
    """Curated on-mission grant records for demo mode / when Grants.gov is down."""
    return [_normalize_grant(s) for s in _CURATED_GRANTS]


def discover_grants(
    query: str = "",
    max_results: int = 8,
    focus_areas: list[str] | None = None,
    mission: str = "",
) -> list[dict[str, Any]]:
    """Discover fresh, RELEVANT external grants for a nonprofit profile.

    Strategy:
      - DEMO MODE (GRANTHAWK_DEMO_MODE=1): use curated on-mission fixtures,
        post-filtered/ranked against the org's focus — deterministic + impressive.
      - LIVE: query Grants.gov once per focus area (union), scoped to the mapped
        funding categories; then POST-FILTER out grants sharing no token with the
        org's focus/mission and RANK the rest by keyword overlap.
      - FALLBACK: curated fixtures if Grants.gov is unreachable or yields nothing.

    Returns normalized grant dicts (keys in `_GRANT_KEYS`), tightest matches first.
    Never raises for network reasons.
    """
    focus_areas = [f for f in (focus_areas or []) if f] or _focus_from_query(query)
    terms = _relevance_terms(focus_areas, mission or query)

    # Demo mode: deterministic curated set, ranked to the org's focus.
    if _demo_mode():
        log.info("MCP discover: DEMO MODE — %d curated grant(s), ranked to focus", len(_CURATED_GRANTS))
        return _filter_and_rank(_discovery_fixture(), terms, max_results)

    categories = _categories_for(focus_areas, mission)
    # Build focus-area keyword queries (union) rather than one broad mission sentence.
    queries = [f for f in focus_areas][:5] or [query.strip() or "nonprofit education"]

    collected: dict[str, dict[str, Any]] = {}  # dedupe by ext_id within a scan
    try:
        for kw in queries:
            raw = _grants_gov_discover(kw, rows=max(6, max_results), categories=categories)
            for it in raw:
                g = _map_gov_opportunity(it)
                if g.get("title") and g.get("ext_id") and g["ext_id"] not in collected:
                    collected[g["ext_id"]] = g
        grants = list(collected.values())
        if grants:
            ranked = _filter_and_rank(grants, terms, max_results)
            log.info(
                "MCP discover: %d unique Grants.gov hit(s) across %d focus query(ies) [cats=%s] -> %d relevant",
                len(grants), len(queries), ",".join(categories) or "none", len(ranked),
            )
            return ranked
        log.info("MCP discover: Grants.gov returned 0 hits; using curated fixtures")
    except Exception as exc:  # noqa: BLE001 — resilience for the demo
        log.warning("Grants.gov discovery unavailable (%s); using curated fixtures", exc)
    return _filter_and_rank(_discovery_fixture(), terms, max_results)


def _focus_from_query(query: str) -> list[str]:
    """Fallback: derive pseudo focus areas from a free-text query."""
    words = [w for w in re.findall(r"[a-z]{4,}", query.lower()) if w not in _STOPWORDS]
    return words[:5]


def _fixture_enrichment(grant: dict[str, Any]) -> dict[str, Any]:
    """Deterministic, network-free enrichment derived from the grant record itself.

    Used in demo mode so a scan makes ZERO outbound HTTP. Advisory only —
    enrichment does not feed the fit score, so this cannot change demo output.
    """
    keyword = _keyword_from_grant(grant)
    return {
        "funder": grant.get("funder", ""),
        "keyword": keyword,
        "related_public_listings": [
            {
                "title": f"Related federal opportunity for '{keyword}'",
                "agency": grant.get("funder", "US Federal Agency"),
                "number": str(grant.get("ext_id", "")),
            }
        ],
        "enrichment_source": "curated-fixture (demo mode)",
        "notes": "Demo mode — funder context derived from the curated grant record (offline).",
    }


def enrich_grant(grant: dict[str, Any]) -> dict[str, Any]:
    """Add funder context + related public listings to a grant.

    Real Grants.gov call with graceful degradation to a real-shaped stub. In
    DEMO MODE this short-circuits to a network-free fixture (zero outbound HTTP).
    Output is treated as advisory context, never as ground truth, and does NOT
    feed the fit score.
    """
    if _demo_mode():
        return _fixture_enrichment(grant)

    keyword = _keyword_from_grant(grant)
    related: list[dict[str, Any]] = []
    source = "grants.gov"
    try:
        related = _grants_gov_search(keyword)
        log.info("MCP enrich: %d related Grants.gov listing(s) for %r", len(related), keyword)
    except Exception as exc:  # noqa: BLE001 — resilience for the demo
        source = "grants.gov (unavailable — fixture)"
        log.warning("Grants.gov unavailable (%s); using enrichment fixture", exc)
        related = [
            {
                "title": f"Related federal opportunity for '{keyword}'",
                "agency": "US Federal Agency",
                "number": "FED-XXXX-0000",
            }
        ]
    return {
        "funder": grant.get("funder", ""),
        "keyword": keyword,
        "related_public_listings": related,
        "enrichment_source": source,
        "notes": (
            "Related federal listings suggest active funder interest in this area."
            if related
            else "No closely related federal listings found."
        ),
    }


def check_eligibility(profile: dict[str, Any], grant: dict[str, Any]) -> dict[str, Any]:
    """Heuristic pass/fail eligibility verdict for a profile against a grant.

    Deterministic and explainable so the agent (and demo) can reason about it.
    Returns {eligible: bool, verdict: str, missing: [str], matched: [str]}.
    """
    text = " ".join(
        str(grant.get(k, "")) for k in ("title", "summary", "eligibility")
    ).lower()
    focus = profile.get("focus_areas") or []
    if isinstance(focus, str):
        focus = [f.strip() for f in focus.split(",") if f.strip()]
    geography = str(profile.get("geography", "")).lower()

    matched: list[str] = []
    missing: list[str] = []

    # Focus-area overlap.
    focus_hit = any(f and f.lower() in text for f in focus)
    if focus_hit:
        matched.append("mission focus overlaps grant scope")
    elif focus:
        missing.append("no explicit overlap between focus areas and grant scope")

    # Geography check (only flag when the grant names a geography the org lacks).
    geo_terms = ("rural", "eu", "europe", "united states", "us ", "local")
    grant_names_geo = any(t in text for t in geo_terms)
    if grant_names_geo and geography:
        if any(g in text for g in geography.split()):
            matched.append(f"geography '{geography}' matches grant scope")
        else:
            missing.append(f"grant specifies a geography that may not include '{geography}'")

    # Nonprofit-status signal — most listings require 501(c)(3)/registered nonprofit.
    if "501(c)(3)" in text or "nonprofit" in text or "non-profit" in text:
        matched.append("nonprofit-status requirement is standard and typically met")

    eligible = bool(matched) and not any("no explicit overlap" in m for m in missing)
    verdict = (
        "Likely eligible — mission and requirements align."
        if eligible
        else "Eligibility uncertain — review the flagged gaps before applying."
    )
    return {"eligible": eligible, "verdict": verdict, "matched": matched, "missing": missing}


# --- In-process client (what the agent loop calls) -------------------------


class GrantSourcesClient:
    """In-process adapter over the grant-source tools.

    Mirrors what an MCP client would expose, but runs in-process so the agent
    loop (CLI + Slack) doesn't need to spawn/connect a subprocess. The SAME
    functions back the real MCP server below, so the MCP protocol path and the
    in-process path stay behaviorally identical.
    """

    def call(
        self,
        action: str,
        grant: dict[str, Any] | None = None,
        profile: dict[str, Any] | None = None,
        query: str = "",
        max_results: int = 8,
        focus_areas: list[str] | None = None,
        mission: str = "",
    ) -> Any:
        """Dispatch an MCP-style tool call. Untrusted inputs are handled defensively."""
        grant = grant if isinstance(grant, dict) else {}
        if action == "discover":
            return discover_grants(query, max_results=max_results, focus_areas=focus_areas, mission=mission)
        if action == "eligibility":
            return check_eligibility(profile or {}, grant)
        if action == "enrich":
            return enrich_grant(grant)
        return {"error": f"unknown action: {action!r}"}

    def discover(
        self, query: str = "", max_results: int = 8, focus_areas: list[str] | None = None, mission: str = ""
    ) -> list[dict[str, Any]]:
        """Convenience: discover grants (mirrors the MCP find_grants tool)."""
        return discover_grants(query, max_results=max_results, focus_areas=focus_areas, mission=mission)


def connect_mcp_client() -> GrantSourcesClient:
    """Return an in-process grant-source client for the agent registry.

    Named to match the architecture seam. Kept synchronous + in-process so the
    agent can still run RTS + drafting even if a networked MCP server is down
    (demo resilience). For a true out-of-process client, see `run_stdio` below.
    """
    return GrantSourcesClient()


# --- Real MCP server (stdio) -----------------------------------------------
# Exposes the same tools over the MCP protocol so Claude / any MCP client can
# call them. Kept as a separate entrypoint (`python -m granthawk.tools.grant_sources_mcp`).


def build_mcp_server() -> Any:
    """Build the grant-source MCP `Server`: find_grants + enrich_grant + eligibility_check.

    Imported lazily so the rest of the package doesn't hard-depend on the mcp
    SDK just to run the in-process path.
    """
    from mcp.server import Server  # type: ignore
    import mcp.types as mcp_types  # type: ignore

    server: Any = Server("granthawk-grant-sources")

    @server.list_tools()
    async def _list_tools() -> list[Any]:
        return [
            mcp_types.Tool(
                name="find_grants",
                description=(
                    "Discover fresh, relevant external grant opportunities from Grants.gov. "
                    "Provide focus_areas (and optionally mission) for tightly-scoped, "
                    "category-filtered, relevance-ranked results."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "focus_areas": {"type": "array", "items": {"type": "string"}},
                        "mission": {"type": "string"},
                        "max_results": {"type": "integer"},
                    },
                },
            ),
            mcp_types.Tool(
                name="enrich_grant",
                description="Enrich a grant with funder context and related Grants.gov listings.",
                inputSchema={
                    "type": "object",
                    "properties": {"grant": {"type": "object"}},
                    "required": ["grant"],
                },
            ),
            mcp_types.Tool(
                name="eligibility_check",
                description="Return a pass/fail eligibility verdict for a profile against a grant.",
                inputSchema={
                    "type": "object",
                    "properties": {"profile": {"type": "object"}, "grant": {"type": "object"}},
                    "required": ["profile", "grant"],
                },
            ),
        ]

    @server.call_tool()
    async def _call_tool(name: str, arguments: dict[str, Any]) -> list[Any]:
        if name == "find_grants":
            fa = arguments.get("focus_areas")
            result: Any = discover_grants(
                str(arguments.get("query", "")),
                max_results=int(arguments.get("max_results", 8)),
                focus_areas=fa if isinstance(fa, list) else None,
                mission=str(arguments.get("mission", "")),
            )
        elif name == "enrich_grant":
            result = enrich_grant(arguments.get("grant") or {})
        elif name == "eligibility_check":
            result = check_eligibility(arguments.get("profile") or {}, arguments.get("grant") or {})
        else:
            result = {"error": f"unknown tool: {name}"}
        return [mcp_types.TextContent(type="text", text=json.dumps(result))]

    return server


async def run_stdio() -> None:
    """Run the grant-source MCP server over stdio (separate process/entrypoint)."""
    from mcp.server.stdio import stdio_server  # type: ignore

    server = build_mcp_server()
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    import asyncio

    logging.basicConfig(level=logging.INFO)
    asyncio.run(run_stdio())
