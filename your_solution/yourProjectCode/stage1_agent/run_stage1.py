"""Runner script for executing the Stage 1 single agent on s2 and s3.

Usage:
    python your_solution/yourProjectCode/stage1_agent/run_stage1.py
    python your_solution/yourProjectCode/stage1_agent/run_stage1.py s2 s3
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
from pathlib import Path

from dotenv import load_dotenv
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

# Ensure the parent directory (yourProjectCode) is on sys.path for package imports.
STAGE1_DIR = Path(__file__).resolve().parent
PROJECT_CODE_DIR = STAGE1_DIR.parent
REPO_ROOT = STAGE1_DIR.parents[2]
if str(PROJECT_CODE_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_CODE_DIR))

from stage1_agent.agent import root_agent  # noqa: E402

APP_NAME = "trip_quest_stage1"
USER_ID = "stage1_runner"
OUTPUTS_DIR = STAGE1_DIR / "outputs"


def _load_env() -> None:
    """Load environment variables from stage1_agent/.env, yourProjectCode/.env, or repo root .env."""
    for candidate in (STAGE1_DIR / ".env", PROJECT_CODE_DIR / ".env", REPO_ROOT / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)


def _extract_json_text(raw_text: str) -> str | None:
    """Extract raw JSON from plain text or a fenced ```json code block."""
    stripped = raw_text.strip()
    if not stripped:
        return None

    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", stripped)
    candidate = fence_match.group(1).strip() if fence_match else stripped

    try:
        json.loads(candidate)
        return candidate
    except json.JSONDecodeError:
        return None


async def run_scenario(scenario_id: str) -> None:
    """Run the Stage 1 agent on a single scenario and persist its raw output."""
    session_service = InMemorySessionService()
    session_id = f"session_{scenario_id}"
    await session_service.create_session(
        app_name=APP_NAME,
        user_id=USER_ID,
        session_id=session_id,
    )

    runner = Runner(
        agent=root_agent,
        app_name=APP_NAME,
        session_service=session_service,
    )

    user_message = types.Content(
        role="user",
        parts=[
            types.Part(
                text=(
                    f"Plan the group trip for scenario_id='{scenario_id}'. "
                    "Follow all instructions, load all required data files first, "
                    "and return only the final trip_plan JSON."
                )
            )
        ],
    )

    print(f"\n=== Running Stage 1 agent on scenario: {scenario_id} ===")
    final_response_parts: list[str] = []

    async for event in runner.run_async(
        user_id=USER_ID,
        session_id=session_id,
        new_message=user_message,
    ):
        if event.is_final_response() and event.content and event.content.parts:
            for part in event.content.parts:
                if part.text:
                    final_response_parts.append(part.text)

    raw_output = "\n".join(final_response_parts).strip()
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)

    raw_path = OUTPUTS_DIR / f"{scenario_id}_raw.txt"
    raw_path.write_text(raw_output, encoding="utf-8")
    print(f"Saved raw output to: {raw_path}")

    json_text = _extract_json_text(raw_output)
    if json_text is not None:
        json_path = OUTPUTS_DIR / f"{scenario_id}_plan.json"
        json_path.write_text(json_text, encoding="utf-8")
        print(f"Saved parsed JSON to: {json_path}")
    else:
        print(
            f"Warning: Output for {scenario_id} was not valid JSON. "
            f"Inspect {raw_path} directly."
        )


async def main(scenarios: list[str]) -> None:
    """Execute the Stage 1 agent sequentially for each requested scenario."""
    _load_env()
    if not os.getenv("GOOGLE_API_KEY"):
        raise SystemExit(
            "GOOGLE_API_KEY is not set. Add it to .env (see .env.example) "
            "or export it in your environment before running."
        )

    for scenario_id in scenarios:
        await run_scenario(scenario_id)


if __name__ == "__main__":
    requested_scenarios = sys.argv[1:] or ["s2", "s3"]
    asyncio.run(main(requested_scenarios))
