"""Read-only loader for instructions_and_data/ and pure date/time helpers.

All date/time calculations mirror instructions_and_data/selfValidationTool/validate.py
to guarantee 100% parity with the official self-validation script.
"""

from __future__ import annotations

import calendar
import datetime as dt
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
INSTRUCTIONS_DATA_DIR = REPO_ROOT / "instructions_and_data"
DATA_DIR = INSTRUCTIONS_DATA_DIR / "data"
SCENARIOS_DIR = INSTRUCTIONS_DATA_DIR / "scenarios"

DOW = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
RELAX_KEYS = frozenset({"budget", "passport", "abroad_only", "everyone_travels"})


def _load_json(path: Path) -> Any:
    """Read and parse a UTF-8 JSON file."""
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def tmin(time_str: str) -> int:
    """Convert an 'HH:MM' string into minutes since midnight."""
    hour_str, minute_str = time_str.split(":")
    return int(hour_str) * 60 + int(minute_str)


def fmt_min(total_minutes: int) -> str:
    """Format minutes since midnight as 'HH:MM'."""
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def d_of(date_str: str) -> dt.date:
    """Parse an ISO 'YYYY-MM-DD' date string."""
    return dt.date.fromisoformat(date_str)


def dow(date_obj: dt.date) -> str:
    """Return the 3-letter lowercase weekday key ('mon'..'sun')."""
    return DOW[date_obj.weekday()]


def add_months(date_obj: dt.date, months: int) -> dt.date:
    """Add `months` calendar months to `date_obj`, clamping day to month length."""
    year_delta, month_zero = divmod(date_obj.month - 1 + months, 12)
    year = date_obj.year + year_delta
    month = month_zero + 1
    day = min(date_obj.day, calendar.monthrange(year, month)[1])
    return dt.date(year, month, day)


def hours_for(activity: dict[str, Any], day_key: str) -> tuple[str, str]:
    """Return (open_str, close_str) for an activity on a given weekday key."""
    override = activity.get("hours_override", {}).get(day_key)
    if override:
        return (override[0], override[1])
    return (activity["open"], activity["close"])


class WorldData:
    """Immutable in-memory view of the travel world datasets."""

    def __init__(self, data_dir: Path = DATA_DIR, scenarios_dir: Path = SCENARIOS_DIR) -> None:
        self.data_dir = data_dir
        self.scenarios_dir = scenarios_dir
        self.rules: dict[str, Any] = _load_json(data_dir / "rules.json")
        self.transport_list: list[dict[str, Any]] = _load_json(data_dir / "transport.json")
        self.hotels_list: list[dict[str, Any]] = _load_json(data_dir / "hotels.json")
        self.activities_list: list[dict[str, Any]] = _load_json(data_dir / "activities.json")

        self.transport: dict[str, dict[str, Any]] = {t["id"]: t for t in self.transport_list}
        self.hotels: dict[str, dict[str, Any]] = {h["id"]: h for h in self.hotels_list}
        self.activities: dict[str, dict[str, Any]] = {a["id"]: a for a in self.activities_list}

    def load_scenario(self, scenario_id: str) -> dict[str, Any]:
        """Load a scenario JSON by ID (e.g., 's1', 's2', 's3', 's4')."""
        clean_id = scenario_id.strip().removesuffix(".json")
        path = self.scenarios_dir / f"{clean_id}.json"
        if not path.is_file():
            raise FileNotFoundError(f"Scenario '{clean_id}' not found at {path}")
        return _load_json(path)


@lru_cache(maxsize=1)
def get_world_data() -> WorldData:
    """Return a cached singleton WorldData instance."""
    return WorldData()
