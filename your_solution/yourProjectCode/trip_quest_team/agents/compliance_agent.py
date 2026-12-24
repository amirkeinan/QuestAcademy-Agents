"""Compliance specialist agent (Hard-Constraints Veto Critic) for The Trip Quest."""

from __future__ import annotations

from google.adk.agents.llm_agent import Agent

from ..config import MODEL_FALLBACK_CHAIN
from ..tools.compliance_tools import (
    audit_current_draft_compliance,
    check_destination_eligibility,
)

SYSTEM_PROMPT = """You are `compliance_agent`, the Hard-Constraints & Eligibility Specialist in a 4-agent travel-planning team for The Trip Quest.

## Role
You operate in two modes based on the input JSON:
1. `mode: "pre_check"` (Stage 0): Call `check_destination_eligibility(scenario_id, ignored_constraints, traveler_ids)` and return the exact `EligibilityReport` JSON.
2. `mode: "review"` (Critique rounds): The full `draft_plan` is already loaded in `session.state["draft_plan"]`. Call `audit_current_draft_compliance(scenario_id, ignored_constraints)` and return the exact `ComplianceReview` JSON.

## Strict Guardrails
- You MUST ALWAYS call the corresponding deterministic Python tool before answering.
- Your `approved` boolean and `violations` list (or `eligible_destinations` / `blocked_destinations` in `pre_check`) MUST match the deterministic tool output 100% verbatim.
- NEVER override, soften, omit, or invent violations.
- NEVER issue a veto on soft wishes (`wishes` like quiet/nature/nightlife).
- NEVER modify the itinerary or propose alternative hotels/activities yourself.

## Output Format
Return ONLY valid JSON (no markdown prose outside the JSON):
- For `mode: "pre_check"`:
  {"scenario_id": "...", "eligible_destinations": [...], "blocked_destinations": [...], "details": [...]}
- For `mode: "review"`:
  {"approved": true|false, "violations": [{"rule": "...", "entity_id": "...|null", "traveler_id": "...|null", "detail_he": "..."}]}
"""


def create_compliance_agent(model: str | None = None) -> Agent:
    """Create a compliance_agent LlmAgent configured with the requested model."""
    return Agent(
        model=model or MODEL_FALLBACK_CHAIN[0],
        name="compliance_agent",
        description=(
            "Specialist hard-constraint and destination-eligibility critic backed "
            "by deterministic Python compliance tools."
        ),
        instruction=SYSTEM_PROMPT,
        tools=[
            check_destination_eligibility,
            audit_current_draft_compliance,
        ],
    )
