"""Centralized model configuration, environment loading, and fallback chain."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[3]

# Ordered preference: latest Flash -> 3.5 Flash -> 3.5 Flash Lite
MODEL_FALLBACK_CHAIN: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
)

# Per-model attempt timeout (seconds) before falling back to the next model.
MODEL_ATTEMPT_TIMEOUT_SEC: int = 45

# Error substrings that trigger stepping down to the next model in the chain.
FALLBACK_ERROR_MARKERS: tuple[str, ...] = (
    "404",
    "NOT_FOUND",
    "503",
    "UNAVAILABLE",
    "429",
    "RESOURCE_EXHAUSTED",
)


def load_env() -> None:
    """Load environment variables from repo root .env if present."""
    env_path = REPO_ROOT / ".env"
    if env_path.is_file():
        load_dotenv(env_path, override=False)


def get_model_chain(preferred_model: str | None = None) -> list[str]:
    """Return the deduplicated ordered list of models to try.

    If `preferred_model` or the `TRIP_QUEST_MODEL` environment variable is set,
    it is placed at the front of the chain.
    """
    load_env()
    env_model = os.getenv("TRIP_QUEST_MODEL", "").strip()
    candidates: list[str] = []
    for item in (preferred_model, env_model, *MODEL_FALLBACK_CHAIN):
        if item and item not in candidates:
            candidates.append(item)
    return candidates


def is_fallback_error(exc: Exception) -> bool:
    """Return True if the exception indicates model unavailability or quota/overload."""
    msg = str(exc)
    return any(marker in msg for marker in FALLBACK_ERROR_MARKERS)
