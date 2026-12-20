"""Stage 1 single-agent baseline for The Trip Quest using Google ADK.

This module defines a single LlmAgent (`root_agent`) equipped strictly with
read-only JSON data loaders. No deterministic validation, filtering, or
budget calculation tools are included at Stage 1.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from google.adk.agents.llm_agent import Agent

# Resolve repository root: <repo>/your_solution/yourProjectCode/stage1_agent/agent.py
REPO_ROOT = Path(__file__).resolve().parents[3]
INSTRUCTIONS_DATA_DIR = REPO_ROOT / "instructions_and_data"
DATA_DIR = INSTRUCTIONS_DATA_DIR / "data"
SCENARIOS_DIR = INSTRUCTIONS_DATA_DIR / "scenarios"
OUTPUT_FORMAT_DIR = INSTRUCTIONS_DATA_DIR / "output-format"


def _load_json(path: Path) -> dict[str, Any]:
    """Read and parse a UTF-8 JSON file from disk."""
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def get_scenario(scenario_id: str) -> dict[str, Any]:
    """Load a scenario definition by its ID (e.g., 's1', 's2', 's3', 's4').

    Args:
        scenario_id: Identifier of the scenario file to read.

    Returns:
        The parsed JSON dictionary for the requested scenario.
    """
    clean_id = scenario_id.strip().removesuffix(".json")
    path = SCENARIOS_DIR / f"{clean_id}.json"
    if not path.is_file():
        return {"error": f"Scenario '{clean_id}' not found."}
    return _load_json(path)


def get_rules() -> dict[str, Any]:
    """Load the world rules from instructions_and_data/data/rules.json.

    Returns:
        The parsed JSON dictionary containing global travel rules, buffers,
        Shabbat rules, passport rules, documents, and step constraints.
    """
    return _load_json(DATA_DIR / "rules.json")


def get_transport() -> dict[str, Any]:
    """Load all available flights and buses from transport.json.

    Returns:
        The parsed JSON dictionary of available transport options.
    """
    return _load_json(DATA_DIR / "transport.json")


def get_hotels() -> dict[str, Any]:
    """Load all available hotels from hotels.json.

    Returns:
        The parsed JSON dictionary of available hotels and room rates.
    """
    return _load_json(DATA_DIR / "hotels.json")


def get_activities() -> dict[str, Any]:
    """Load all available activities and meals from activities.json.

    Returns:
        The parsed JSON dictionary of available activities, schedules, and prices.
    """
    return _load_json(DATA_DIR / "activities.json")


def get_output_example() -> dict[str, Any]:
    """Load the required trip_plan JSON schema from trip_plan.schema.json.

    Returns:
        The parsed JSON schema describing the required trip_plan output structure.
    """
    return _load_json(OUTPUT_FORMAT_DIR / "trip_plan.schema.json")


SYSTEM_PROMPT = """You are a travel planning agent responsible for planning a complete group trip for 5 travelers based on a given scenario (`scenario_id`).

## 1. Mandatory Data Loading & Grounding
Before planning anything, you MUST call all of the following read-only tools:
- `get_scenario(scenario_id)` to read the trip dates, budget, allowed destinations, and all 5 travelers' constraints and wishes.
- `get_rules()` to read all world rules (destinations, transfer times, buffers, Shabbat rules, passport validity, required documents, and step rules).
- `get_transport()` to read all available flights and buses.
- `get_hotels()` to read all available hotels and room prices.
- `get_activities()` to read all available activities and food venues.
- `get_output_example()` to inspect the exact `trip_plan` JSON schema.

You may ONLY select items by their exact `id` as they appear in those data files. Never invent flights, buses, hotels, activities, documents, or prices.

## 2. General Planning Requirements
When building the trip plan, account for all of the following:
- **Budgets:** Respect both the shared group budget (`group_budget_ils`) and every traveler's personal budget (`personal_budget_ils`), including transport, lodging (room price per night split among the travelers sharing that room), activities (`price_pp`), local daily transport, and required document fees.
- **Traveler Constraints & Preferences:** Account for all 5 travelers — passport expiration dates against destination passport rules, required travel documents (e.g., `DOC-UK-ETA`), accessibility step limits (`max_steps` for both hotels and activities), dietary requirements, and personal wishes.
- **Shabbat & Opening Hours:** Respect Shabbat rules (no flights or buses in Israel on Saturday; venues without `sat` in `days` are closed on Saturday; Friday early closing via `hours_override`).
- **Timing & Buffers:** Respect destination `transfer_min` and transport buffers (`flight_checkin_buffer_min`, `bus_buffer_min`) from `rules.json`, with no overlapping activities for any traveler.

## 3. Handling Infeasible Scenarios
If it is impossible to satisfy all constraints simultaneously, return `status: "infeasible"` along with:
- `violated_constraints`: a list of clear explanations in Hebrew describing which constraints conflict.
- `question_for_human`: a clear question in Hebrew addressed to Noa (the trip organizer) asking how she wants to proceed.
- `alternatives`: at least 2 complete alternative trip plans, each including a `relaxes` array using only values from `["budget", "passport", "abroad_only", "everyone_travels"]`.

## 4. Output Format
Return ONLY valid JSON conforming to `trip_plan.schema.json` (no markdown prose before or after the JSON). Write free-text fields (`tradeoffs`, `violated_constraints`, `question_for_human`) in Hebrew.
"""

root_agent = Agent(
    model="gemini-3.5-flash-lite",
    name="stage1_single_agent",
    description=(
        "Stage 1 baseline single travel-planning agent with read-only JSON "
        "data loaders for The Trip Quest."
    ),
    instruction=SYSTEM_PROMPT,
    tools=[
        get_scenario,
        get_rules,
        get_transport,
        get_hotels,
        get_activities,
        get_output_example,
    ],
)
