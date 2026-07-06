"""Central configuration for GrantHawk.

Owner: backend-engineer.

All secrets and tunables come from environment variables (loaded from `.env`
in local dev via python-dotenv). NOTHING secret is hardcoded here — this module
only reads env and exposes typed constants the rest of the app imports.

Public surface (stable — other modules depend on these):
    Config                      immutable dataclass snapshot of runtime config
    Config.from_env()           build a Config from the current environment
    Config.validate()           -> list[str] of missing required vars (empty = ok)
    Config.require()            raise ConfigError if any required var is missing
    load_config(*, require)     convenience builder used by app entrypoints
    DEFAULT_MODEL, DEFAULT_MODEL_HEAVY, DEFAULT_MAX_ITERATIONS, MAX_OUTPUT_TOKENS
"""

from __future__ import annotations

import os
from dataclasses import dataclass, fields

from dotenv import load_dotenv

# Load .env once on import for local dev. In production the env is already set.
# override=False so a real (already-exported) environment always wins over .env.
load_dotenv(override=False)


# --- Constants (safe to hardcode; not secret) ---
# Verify exact model IDs against the claude-api reference before shipping.
DEFAULT_MODEL = "claude-sonnet-5"
DEFAULT_MODEL_HEAVY = "claude-opus-4-8"

# Default on-disk location for the demo SQLite file.
DEFAULT_DB_PATH = "./granthawk.db"

# Hard cap on agent tool-call iterations — the anti-unbounded-loop guardrail.
DEFAULT_MAX_ITERATIONS = 6

# Per-call token ceiling for the agent loop (tune per Anthropic limits).
MAX_OUTPUT_TOKENS = 2048


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


def _require(name: str) -> str:
    """Return an env var or raise a clear error. Use for hard-required secrets."""
    val = os.getenv(name)
    if not val:
        raise ConfigError(f"Missing required environment variable: {name}")
    return val


@dataclass(frozen=True)
class Config:
    """Immutable snapshot of runtime config. Build via `Config.from_env()`.

    Field names are the lowercase Python view of the UPPERCASE env vars they
    come from (e.g. ``slack_bot_token`` <- ``SLACK_BOT_TOKEN``). See
    ``_ENV_KEYS`` for the mapping used by validation.
    """

    # Slack
    slack_bot_token: str
    slack_app_token: str
    slack_signing_secret: str
    channel_id: str

    # Anthropic
    anthropic_api_key: str
    model: str
    model_heavy: str

    # RTS (Real-Time Search API)
    rts_api_key: str
    rts_base_url: str

    # Storage
    db_path: str

    # Agent-loop safety
    max_iterations: int

    @classmethod
    def from_env(cls) -> "Config":
        """Build a Config from the current environment.

        Reads env only; never raises for missing values. Call ``validate()`` or
        ``require()`` afterwards to enforce which vars must be present for the
        run mode (the Bolt app needs Slack vars; the CLI harness does not).
        """
        return cls(
            slack_bot_token=os.getenv("SLACK_BOT_TOKEN", ""),
            slack_app_token=os.getenv("SLACK_APP_TOKEN", ""),
            slack_signing_secret=os.getenv("SLACK_SIGNING_SECRET", ""),
            channel_id=os.getenv("GRANTHAWK_CHANNEL_ID", ""),
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
            model=os.getenv("ANTHROPIC_MODEL") or os.getenv("GRANTHAWK_MODEL") or DEFAULT_MODEL,
            model_heavy=os.getenv("GRANTHAWK_MODEL_HEAVY", DEFAULT_MODEL_HEAVY),
            rts_api_key=os.getenv("RTS_API_KEY", ""),
            rts_base_url=os.getenv("RTS_API_BASE_URL", ""),
            db_path=os.getenv("GRANTHAWK_DB_PATH") or os.getenv("DB_PATH") or DEFAULT_DB_PATH,
            max_iterations=_int_env("GRANTHAWK_MAX_ITERATIONS", DEFAULT_MAX_ITERATIONS),
        )

    # --- Validation ------------------------------------------------------

    def validate(self, *, require_slack: bool = True) -> list[str]:
        """Return a list of missing required env var names (empty == valid).

        ``require_slack=False`` relaxes the Slack vars so the CLI harness can
        run against just Anthropic + RTS. RTS_API_BASE_URL is intentionally
        NOT required (may be blank until the provider is confirmed).
        """
        required = ["ANTHROPIC_API_KEY", "RTS_API_KEY"]
        if require_slack:
            required = [
                "SLACK_BOT_TOKEN",
                "SLACK_APP_TOKEN",
                "SLACK_SIGNING_SECRET",
                *required,
            ]

        missing: list[str] = []
        for env_name in required:
            attr = _ENV_KEYS[env_name]
            if not getattr(self, attr):
                missing.append(env_name)
        return missing

    def require(self, *, require_slack: bool = True) -> "Config":
        """Validate and return self, or raise ConfigError listing what's missing."""
        missing = self.validate(require_slack=require_slack)
        if missing:
            raise ConfigError(
                "Missing required environment variable(s): "
                + ", ".join(missing)
                + ". Copy .env.example to .env and fill these in."
            )
        return self


def _int_env(name: str, default: int) -> int:
    """Parse an int env var, falling back to ``default`` on empty/invalid input."""
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


# Mapping: ENV VAR NAME -> Config attribute. Kept in sync with the dataclass so
# validation can report the *environment* name users actually set.
_ENV_KEYS: dict[str, str] = {
    "SLACK_BOT_TOKEN": "slack_bot_token",
    "SLACK_APP_TOKEN": "slack_app_token",
    "SLACK_SIGNING_SECRET": "slack_signing_secret",
    "GRANTHAWK_CHANNEL_ID": "channel_id",
    "ANTHROPIC_API_KEY": "anthropic_api_key",
    "ANTHROPIC_MODEL": "model",
    "GRANTHAWK_MODEL_HEAVY": "model_heavy",
    "RTS_API_KEY": "rts_api_key",
    "RTS_API_BASE_URL": "rts_base_url",
    "DB_PATH": "db_path",
    "GRANTHAWK_MAX_ITERATIONS": "max_iterations",
}


def load_config(*, require: bool = False, require_slack: bool = True) -> Config:
    """Build a Config; if ``require`` is set, enforce required vars up front.

    Entrypoints call ``load_config(require=True)`` (Bolt app) or
    ``load_config(require=True, require_slack=False)`` (CLI harness) to fail
    fast with a clear message instead of a confusing downstream error.
    """
    cfg = Config.from_env()
    if require:
        cfg.require(require_slack=require_slack)
    return cfg


if __name__ == "__main__":  # tiny self-check, no secrets printed
    cfg = Config.from_env()
    present = {f.name: bool(getattr(cfg, f.name)) for f in fields(cfg)}
    print("Config loaded. Fields present:", present)
    print("Missing (app mode):", cfg.validate(require_slack=True))
    print("Missing (CLI mode):", cfg.validate(require_slack=False))
    print("db_path:", cfg.db_path, "| model:", cfg.model)
    print("OK")
