"""Deterministic budget calculation and veto tool for budget_agent.

Mirrors the exact cost breakdown of instructions_and_data/selfValidationTool/validate.py:
- transport: price_pp per traveler per leg
- lodging: room_price_per_night[room_type] * nights, split equally among occupants
- activities: price_pp per participating traveler
- documents: fee_pp_ils per listed traveler
- local_transport: local_transport_pp_per_day * (nights + 1) per traveler
"""

from __future__ import annotations

import json
from typing import Any

from google.adk.tools.tool_context import ToolContext

from ..data_loader import d_of, get_world_data


def _normalize_plan(draft_plan: dict[str, Any] | str) -> dict[str, Any]:
    """Accept either a dict or a JSON string for defensive tool execution."""
    if isinstance(draft_plan, str):
        return json.loads(draft_plan)
    return draft_plan


def calculate_trip_budget(
    scenario_id: str,
    draft_plan: dict[str, Any] | str,
    ignore_budget_veto: bool = False,
) -> dict[str, Any]:
    """Deterministically calculate group and per-traveler trip costs in ILS.

    Args:
        scenario_id: Scenario identifier ('s1'..'s4').
        draft_plan: Draft trip plan dictionary (or JSON string).
        ignore_budget_veto: If True (e.g., when evaluating a budget-relaxed alternative),
            compute exact totals and over-budget details without issuing a veto.

    Returns:
        BudgetReview-compatible dictionary with exact ILS totals and veto decision.
    """
    world = get_world_data()
    rules = world.rules
    scn = world.load_scenario(scenario_id)
    plan = _normalize_plan(draft_plan)

    trip = scn["trip"]
    start, end = d_of(trip["start_date"]), d_of(trip["end_date"])
    nights = (end - start).days
    ndays = nights + 1

    all_ids = [t["id"] for t in scn["travelers"]]
    tmap = {t["id"]: t for t in scn["travelers"]}
    raw_ids = plan.get("traveler_ids") or all_ids
    ids = [tid for tid in raw_ids if tid in tmap]

    cost: dict[str, float] = {tid: 0.0 for tid in ids}
    cat: dict[str, float] = {
        "transport": 0.0,
        "lodging": 0.0,
        "activities": 0.0,
        "documents": 0.0,
        "local_transport": 0.0,
    }

    dest = plan.get("destination")
    dinfo = rules["destinations"].get(dest)

    # 1. Documents (deduplicated per doc_id & traveler, matching validate.py)
    docs: dict[str, set[str]] = {}
    for doc_entry in plan.get("documents", []):
        doc_id = doc_entry.get("doc_id")
        if doc_id not in rules["documents"]:
            continue
        for tid in doc_entry.get("traveler_ids", []):
            docs.setdefault(doc_id, set()).add(tid)

    for doc_id, who in docs.items():
        fee = rules["documents"][doc_id]["fee_pp_ils"]
        for tid in who:
            if tid in cost:
                cost[tid] += fee
                cat["documents"] += fee

    # 2. Transport
    for tr in plan.get("transport", []):
        t = world.transport.get(tr.get("transport_id"))
        if not t or (dinfo and t["city"] != dest):
            continue
        for tid in tr.get("traveler_ids", []):
            if tid in cost:
                cost[tid] += t["price_pp"]
                cat["transport"] += t["price_pp"]

    # 3. Lodging
    for lo in plan.get("lodging", []):
        h = world.hotels.get(lo.get("hotel_id"))
        if not h or (dinfo and h["city"] != dest):
            continue
        try:
            ci, co = d_of(lo["check_in"]), d_of(lo["check_out"])
        except Exception:
            continue
        n = (co - ci).days
        if n <= 0:
            continue
        for room in lo.get("rooms", []):
            rt = room.get("room_type")
            if rt not in h["room_price_per_night"]:
                continue
            occ = room.get("traveler_ids", [])
            room_total = h["room_price_per_night"][rt] * n
            cat["lodging"] += room_total
            share = room_total / max(len(occ), 1)
            for tid in occ:
                if tid in cost:
                    cost[tid] += share

    # 4. Activities
    for day in plan.get("days", []):
        for item in day.get("items", []):
            act = world.activities.get(item.get("activity_id"))
            if not act or (dinfo and act["city"] != dest):
                continue
            for tid in item.get("traveler_ids", []):
                if tid in cost:
                    cost[tid] += act["price_pp"]
                    cat["activities"] += act["price_pp"]

    # 5. Local transport
    if dinfo:
        lt_per_traveler = dinfo["local_transport_pp_per_day"] * ndays
        for tid in ids:
            cost[tid] += lt_per_traveler
            cat["local_transport"] += lt_per_traveler

    total_float = sum(cat.values())
    total_ils = round(total_float)
    by_category = {k: round(v) for k, v in cat.items()}
    per_traveler_ils = {k: round(v) for k, v in cost.items()}

    over_budget_details: list[dict[str, Any]] = []
    group_limit = scn["group_budget_ils"]
    if total_float > group_limit:
        over_budget_details.append(
            {
                "scope": "group",
                "traveler_id": None,
                "limit_ils": group_limit,
                "actual_ils": total_ils,
                "diff_ils": round(total_float - group_limit),
            }
        )

    for tid in ids:
        cap = tmap[tid]["personal_budget_ils"]
        if cap is not None and cost[tid] > cap:
            over_budget_details.append(
                {
                    "scope": "personal",
                    "traveler_id": tid,
                    "limit_ils": cap,
                    "actual_ils": round(cost[tid]),
                    "diff_ils": round(cost[tid] - cap),
                }
            )

    approved = True if ignore_budget_veto else (len(over_budget_details) == 0)

    return {
        "approved": approved,
        "total_ils": total_ils,
        "by_category": by_category,
        "per_traveler_ils": per_traveler_ils,
        "over_budget_details": over_budget_details,
    }


def audit_current_draft_budget(
    scenario_id: str,
    tool_context: ToolContext,
    ignore_budget_veto: bool = False,
) -> dict[str, Any]:
    """Calculate the exact ILS budget for the draft_plan stored in ADK session.state['draft_plan'].

    Args:
        scenario_id: Scenario identifier ('s1'..'s4').
        tool_context: ADK ToolContext providing lossless access to session.state['draft_plan'].
        ignore_budget_veto: If True, compute exact totals without issuing a veto.

    Returns:
        BudgetReview-compatible dictionary with exact ILS totals and veto decision.
    """
    draft_plan = tool_context.state.get("draft_plan")
    if not draft_plan:
        return {
            "approved": False,
            "total_ils": 0,
            "by_category": {
                "transport": 0,
                "lodging": 0,
                "activities": 0,
                "documents": 0,
                "local_transport": 0,
            },
            "per_traveler_ils": {},
            "over_budget_details": [],
        }
    return calculate_trip_budget(scenario_id, draft_plan, ignore_budget_veto)
