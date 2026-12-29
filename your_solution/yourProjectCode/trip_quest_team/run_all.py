"""Production CLI entrypoint for running The Trip Quest multi-agent team (Stage 4).

Implements Tasks T2.8-T2.12:
- CLI flags (--scenarios, --output-dir, --model, --skip-validate, --save-usage-json).
- Pre-flight env & scenario validation.
- Atomic UTF-8 JSON persistence of trip_plan_<id>.json and trace_<id>.json.
- Integrated official validate.py gate with standard exit codes (0/1/2).
- Detailed per-scenario token and estimated USD cost telemetry report.

Usage (from repository root):
    python -m trip_quest_team.run_all
    python -m trip_quest_team.run_all --scenarios s1 s2 s3 s4
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

from .agents.travel_orchestrator import TravelOrchestrator
from .config import REPO_ROOT, get_model_chain, load_env
from .data_loader import DATA_DIR, get_world_data
from .usage import UsageTracker

DEFAULT_SCENARIOS = ["s1", "s2", "s3", "s4"]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "your_solution" / "outputs"
OFFICIAL_VALIDATOR_PATH = (
    REPO_ROOT / "instructions_and_data" / "selfValidationTool" / "validate.py"
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for batch execution."""
    parser = argparse.ArgumentParser(
        description="Run The Trip Quest 4-agent team across scenarios s1-s4."
    )
    parser.add_argument(
        "--scenarios",
        nargs="+",
        default=DEFAULT_SCENARIOS,
        help="Scenario IDs to execute (default: s1 s2 s3 s4).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Target directory for trip_plan_<id>.json and trace_<id>.json.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Optional preferred model ID placed at head of the fallback chain.",
    )
    parser.add_argument(
        "--skip-validate",
        action="store_true",
        help="Skip running the post-run official validate.py check.",
    )
    parser.add_argument(
        "--save-usage-json",
        type=Path,
        default=None,
        help="Optional local file path to persist token & USD cost telemetry JSON.",
    )
    return parser.parse_args(argv)


def write_json_atomic(target_path: Path, payload: Any) -> None:
    """Atomically write UTF-8 indented JSON via a sibling .tmp file."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(target_path.suffix + ".tmp")
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    tmp_path.write_text(serialized, encoding="utf-8")
    os.replace(tmp_path, target_path)


def _load_official_validator():
    """Dynamically import instructions_and_data/selfValidationTool/validate.py."""
    spec = importlib.util.spec_from_file_location(
        "official_validate", OFFICIAL_VALIDATOR_PATH
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load official validator from {OFFICIAL_VALIDATOR_PATH}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_official_validation(
    output_dir: Path,
    scenarios: list[str],
) -> tuple[bool, list[str]]:
    """Run official validate.py checks on the generated scenario files."""
    validator = _load_official_validator()
    official_world = validator.World(str(DATA_DIR))
    world = get_world_data()

    all_errors: list[str] = []
    for sid in scenarios:
        scn = world.load_scenario(sid)
        plan_path = output_dir / f"trip_plan_{sid}.json"
        trace_path = output_dir / f"trace_{sid}.json"

        if not plan_path.is_file():
            all_errors.append(f"{sid}: missing {plan_path}")
            continue
        if not trace_path.is_file():
            all_errors.append(f"{sid}: missing {trace_path}")
            continue

        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        trace = json.loads(trace_path.read_text(encoding="utf-8"))

        fails, warns = validator.check_trip_plan(official_world, scn, plan)
        trace_fails, trace_warns = validator.check_trace(trace, scn, plan.get("status"))
        fails.extend(trace_fails)
        warns.extend(trace_warns)

        if fails:
            for item in fails:
                all_errors.append(f"{sid}: {item}")
            print(f"[validate] FAIL {sid}: {len(fails)} error(s)", flush=True)
            for item in fails:
                print(f"  ✗ {item}", flush=True)
        else:
            print(f"[validate] PASS {sid}", flush=True)
        for w in warns:
            print(f"  ! ({sid}) {w}", flush=True)

    return len(all_errors) == 0, all_errors


async def execute_batch(args: argparse.Namespace) -> int:
    """Run TravelOrchestrator across requested scenarios, save outputs, validate, and report cost."""
    load_env()
    if not os.getenv("GOOGLE_API_KEY"):
        print(
            "[error] GOOGLE_API_KEY is not set. Add it to .env before running.",
            file=sys.stderr,
        )
        return 2

    world = get_world_data()
    for sid in args.scenarios:
        try:
            world.load_scenario(sid)
        except FileNotFoundError as exc:
            print(f"[error] {exc}", file=sys.stderr)
            return 2

    model_chain = get_model_chain(args.model)
    print(f"Model chain: {model_chain}", flush=True)
    print(f"Scenarios:   {args.scenarios}", flush=True)
    print(f"Output dir:  {args.output_dir}", flush=True)

    tracker = UsageTracker()
    orchestrator = TravelOrchestrator(
        preferred_model=args.model,
        usage_tracker=tracker,
    )

    try:
        for sid in args.scenarios:
            print(f"\n=== Running scenario: {sid} ===", flush=True)
            result = await orchestrator.run_scenario(sid)

            plan_path = args.output_dir / f"trip_plan_{sid}.json"
            trace_path = args.output_dir / f"trace_{sid}.json"

            write_json_atomic(
                plan_path,
                result.trip_plan.model_dump(exclude_none=True),
            )
            write_json_atomic(
                trace_path,
                [ev.model_dump() for ev in result.trace],
            )
            print(
                f"[saved] {sid}: status={result.trip_plan.status}, "
                f"rounds={result.rounds_used}, trace_steps={len(result.trace)} -> {plan_path.name}",
                flush=True,
            )
    except Exception as exc:  # noqa: BLE001
        print(f"\n[fatal] Orchestration halted: {exc}", file=sys.stderr, flush=True)
        if tracker.records:
            print("\n" + tracker.format_usage_report(), flush=True)
        return 2

    print("\n" + tracker.format_usage_report(), flush=True)

    if args.save_usage_json is not None:
        write_json_atomic(args.save_usage_json, tracker.to_dict())
        print(f"[saved] Telemetry JSON -> {args.save_usage_json}", flush=True)

    if not args.skip_validate:
        print("\n=== Running Official Validation Gate (validate.py) ===", flush=True)
        passed, _ = run_official_validation(args.output_dir, args.scenarios)
        if not passed:
            return 1

    return 0


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint."""
    args = parse_args(argv)
    exit_code = asyncio.run(execute_batch(args))
    raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
