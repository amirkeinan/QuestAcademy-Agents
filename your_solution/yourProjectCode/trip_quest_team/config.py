"""Centralized model configuration, timeouts, pricing, and fallback chain."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[3]

# Strict paid-tier preference: Helium -> Hydrogen (no silent drop to flash-lite).
MODEL_FALLBACK_CHAIN: tuple[str, ...] = (
    "gemini-4-helium",
    "gemini-4-hydrogen",
)

# Per-agent attempt timeouts (seconds) before falling back to the next model.
PLANNER_TIMEOUT_SEC: int = int(os.getenv("TRIP_QUEST_PLANNER_TIMEOUT_SEC", "120"))
CRITIC_TIMEOUT_SEC: int = int(os.getenv("TRIP_QUEST_CRITIC_TIMEOUT_SEC", "90"))
MODEL_ATTEMPT_TIMEOUT_SEC: int = CRITIC_TIMEOUT_SEC

# Estimated Gemini API pricing in USD per 1,000,000 tokens (input, output+thoughts).
# Values reflect flagship Pro-tier pricing and can be updated if Google changes rates.
MODEL_PRICING_PER_1M_USD: dict[str, tuple[float, float]] = {
    "gemini-4-helium": (2.00, 12.00),
    "gemini-helium": (2.00, 12.00),
    "gemini-4-hydrogen": (1.25, 10.00),
    "gemini-3.8-flash": (0.30, 2.50),
    "gemini-3.5-flash": (0.30, 2.50),
    "gemini-3.5-flash-lite": (0.10, 0.40),
}
DEFAULT_PRICING_PER_1M_USD: tuple[float, float] = (1.25, 10.00)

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
    """Load environment variables from yourProjectCode/.env or repo root .env."""
    project_code_env = REPO_ROOT / "your_solution" / "yourProjectCode" / ".env"
    root_env = REPO_ROOT / ".env"
    for env_path in (project_code_env, root_env):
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


def estimate_cost_usd(
    model_name: str,
    prompt_tokens: int,
    output_tokens: int,
    thought_tokens: int = 0,
) -> float:
    """Estimate USD cost for a single LLM call based on token counts."""
    in_rate, out_rate = MODEL_PRICING_PER_1M_USD.get(
        model_name, DEFAULT_PRICING_PER_1M_USD
    )
    billable_output = output_tokens + thought_tokens
    return (prompt_tokens / 1_000_000.0) * in_rate + (
        billable_output / 1_000_000.0
    ) * out_rate


def is_fallback_error(exc: Exception) -> bool:
    """Return True if the exception indicates model unavailability or quota/overload."""
    msg = str(exc)
    return any(marker in msg for marker in FALLBACK_ERROR_MARKERS)
