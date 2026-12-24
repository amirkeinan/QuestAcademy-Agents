"""Async runner with model fallback & Pydantic validation for specialist agents.

Usage (from repository root):
    python -m trip_quest_team.runner
    python -m trip_quest_team.runner compliance_agent budget_agent
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import uuid
from pathlib import Path
from typing import Any, Callable, TypeVar

from google.adk.agents.llm_agent import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types
from pydantic import BaseModel, ValidationError

from .agents import (
    create_budget_agent,
    create_compliance_agent,
    create_itinerary_agent,
)
from .config import (
    MODEL_ATTEMPT_TIMEOUT_SEC,
    REPO_ROOT,
    get_model_chain,
    is_fallback_error,
    load_env,
)
from .schemas import BudgetReview, ComplianceReview, DraftPlan, EligibilityReport

TModel = TypeVar("TModel", bound=BaseModel)

APP_NAME = "trip_quest_stage3"
USER_ID = "stage3_runner"
STAGE3_DIR = REPO_ROOT / "your_solution" / "stage3-agents"


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract and parse a JSON object from plain text or fenced markdown."""
    stripped = raw_text.strip()
    if not stripped:
        raise ValueError("Agent returned empty response.")

    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", stripped)
    candidate = fence_match.group(1).strip() if fence_match else stripped

    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start_idx = candidate.find("{")
        end_idx = candidate.rfind("}")
        if start_idx == -1 or end_idx == -1 or end_idx <= start_idx:
            raise
        parsed = json.loads(candidate[start_idx : end_idx + 1])

    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object, got {type(parsed).__name__}.")
    return parsed


async def _run_once(
    agent: Agent,
    prompt_text: str,
    schema_cls: type[TModel],
    initial_state: dict[str, Any] | None = None,
) -> TModel:
    """Execute a single ADK Runner session with 1 automatic JSON-repair turn."""
    session_service = InMemorySessionService()
    session_id = f"sess_{agent.name}_{uuid.uuid4().hex[:8]}"
    await session_service.create_session(
        app_name=APP_NAME,
        user_id=USER_ID,
        session_id=session_id,
        state=initial_state or {},
    )

    runner = Runner(
        agent=agent,
        app_name=APP_NAME,
        session_service=session_service,
    )

    async def send_turn(text: str) -> str:
        message = types.Content(role="user", parts=[types.Part(text=text)])
        parts: list[str] = []
        async for event in runner.run_async(
            user_id=USER_ID,
            session_id=session_id,
            new_message=message,
        ):
            if event.is_final_response() and event.content and event.content.parts:
                for part in event.content.parts:
                    if part.text:
                        parts.append(part.text)
        return "\n".join(parts).strip()

    raw_response = await send_turn(prompt_text)
    try:
        parsed = extract_json_object(raw_response)
        return schema_cls.model_validate(parsed)
    except (json.JSONDecodeError, ValueError, ValidationError) as err:
        repair_prompt = (
            "Your previous response was not valid JSON matching the required schema. "
            f"Validation error: {err}\n"
            "Return ONLY the corrected raw JSON object with no extra text or markdown."
        )
        repaired_response = await send_turn(repair_prompt)
        parsed = extract_json_object(repaired_response)
        return schema_cls.model_validate(parsed)


async def invoke_specialist(
    agent_factory: Callable[[str | None], Agent],
    payload: dict[str, Any],
    schema_cls: type[TModel],
    preferred_model: str | None = None,
) -> tuple[TModel, str]:
    """Invoke a specialist ADK agent with automatic model fallback and Pydantic validation.

    Returns:
        Tuple of (validated_pydantic_output, model_name_used).
    """
    load_env()
    if not os.getenv("GOOGLE_API_KEY"):
        raise RuntimeError("GOOGLE_API_KEY is not set in environment or .env.")

    initial_state: dict[str, Any] = {}
    prompt_payload = dict(payload)
    if "draft_plan" in prompt_payload:
        initial_state["draft_plan"] = prompt_payload.pop("draft_plan")
        prompt_payload["draft_plan_loaded_in_session_state"] = True

    prompt_text = (
        "Process the following JSON input according to your instructions, "
        "call all required deterministic tools, and return ONLY valid JSON:\n"
        f"{json.dumps(prompt_payload, ensure_ascii=False, indent=2)}"
    )

    last_error: Exception | None = None
    for model_name in get_model_chain(preferred_model):
        agent = agent_factory(model_name)
        try:
            result = await asyncio.wait_for(
                _run_once(agent, prompt_text, schema_cls, initial_state=initial_state),
                timeout=MODEL_ATTEMPT_TIMEOUT_SEC,
            )
            return result, model_name
        except (asyncio.TimeoutError, TimeoutError) as exc:
            print(
                f"[fallback] Model '{model_name}' timed out after "
                f"{MODEL_ATTEMPT_TIMEOUT_SEC}s for {agent.name}; trying next model...",
                flush=True,
            )
            last_error = exc
            continue
        except Exception as exc:  # noqa: BLE001
            if is_fallback_error(exc):
                print(
                    f"[fallback] Model '{model_name}' unavailable for {agent.name} "
                    f"({type(exc).__name__}); trying next model...",
                    flush=True,
                )
                last_error = exc
                continue
            raise

    raise RuntimeError(
        f"All models in fallback chain failed. Last error: {last_error}"
    )


AGENT_REGISTRY: dict[str, tuple[Callable[[str | None], Agent], type[BaseModel]]] = {
    "itinerary_agent": (create_itinerary_agent, DraftPlan),
    "compliance_agent": (create_compliance_agent, ComplianceReview),
    "budget_agent": (create_budget_agent, BudgetReview),
}


async def run_stage3_deliverables(agent_names: list[str]) -> None:
    """Run each requested specialist on its Stage 3 test_input.json and save test_output.json."""
    for name in agent_names:
        if name not in AGENT_REGISTRY:
            raise SystemExit(f"Unknown specialist agent '{name}'.")

        agent_dir = STAGE3_DIR / name
        input_path = agent_dir / "test_input.json"
        output_path = agent_dir / "test_output.json"
        if not input_path.is_file():
            raise SystemExit(f"Missing test_input.json at {input_path}")

        payload = json.loads(input_path.read_text(encoding="utf-8"))
        factory, schema_cls = AGENT_REGISTRY[name]
        if name == "compliance_agent" and payload.get("mode") == "pre_check":
            schema_cls = EligibilityReport

        print(f"\n=== Running Stage 3 isolated test for: {name} ===")
        result, model_used = await invoke_specialist(factory, payload, schema_cls)
        output_json = json.dumps(result.model_dump(), ensure_ascii=False, indent=2)
        output_path.write_text(output_json + "\n", encoding="utf-8")
        print(f"[ok] {name} succeeded on model '{model_used}' -> {output_path}")


if __name__ == "__main__":
    requested = sys.argv[1:] or list(AGENT_REGISTRY.keys())
    asyncio.run(run_stage3_deliverables(requested))
