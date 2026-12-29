"""Deterministic helper tools for itinerary_agent."""

from __future__ import annotations

import datetime as dt
from typing import Any

from ..data_loader import d_of, dow, fmt_min, get_world_data, tmin


def get_scenario_details(scenario_id: str) -> dict[str, Any]:
    """Load the full scenario definition including trip dates, budgets, and travelers.

    Args:
        scenario_id: Scenario identifier (e.g., 's1', 's2', 's3', 's4').

    Returns:
        Scenario dictionary enriched with weekday keys for every trip date.
    """
    world = get_world_data()
    scenario = world.load_scenario(scenario_id)
    start = d_of(scenario["trip"]["start_date"])
    end = d_of(scenario["trip"]["end_date"])
    trip_dates = []
    current = start
    while current <= end:
        day_key = dow(current)
        trip_dates.append(
            {
                "date": current.isoformat(),
                "day_key": day_key,
                "day_he": world.rules["days"][day_key],
            }
        )
        current += dt.timedelta(days=1)

    return {
        **scenario,
        "nights": (end - start).days,
        "total_days": (end - start).days + 1,
        "trip_dates": trip_dates,
    }


def get_destination_catalog(destination: str, scenario_id: str) -> dict[str, Any]:
    """Return destination-filtered transport, hotels, activities, and rules.

    Annotates hotels and activities with traveler accessibility (`max_steps`)
    and vegetarian compatibility so the planner can respect hard constraints
    without inventing IDs or prices.

    Args:
        destination: Destination code ('ETH', 'ATH', or 'LON').
        scenario_id: Scenario identifier to compute traveler compatibility flags.

    Returns:
        Dictionary containing destination rules, transport, hotels, and activities.
    """
    world = get_world_data()
    dest = destination.strip().upper()
    if dest not in world.rules["destinations"]:
        return {"error": f"Unknown destination '{dest}'."}

    scenario = world.load_scenario(scenario_id)
    travelers = scenario["travelers"]
    step_limits = [
        (t["id"], t["max_steps"])
        for t in travelers
        if t.get("max_steps") is not None
    ]
    strictest_max_steps = min((limit for _, limit in step_limits), default=None)

    transport = [t for t in world.transport_list if t["city"] == dest]

    hotels = []
    for hotel in world.hotels_list:
        if hotel["city"] != dest:
            continue
        inaccessible_for = [
            tid for tid, limit in step_limits if hotel["steps"] > limit
        ]
        hotels.append(
            {
                **hotel,
                "accessible_for_all": (
                    strictest_max_steps is None
                    or hotel["steps"] <= strictest_max_steps
                ),
                "inaccessible_for_travelers": inaccessible_for,
            }
        )

    activities = []
    for act in world.activities_list:
        if act["city"] != dest:
            continue
        inaccessible_for = [
            tid for tid, limit in step_limits if act["steps"] > limit
        ]
        activities.append(
            {
                **act,
                "accessible_for_all": (
                    strictest_max_steps is None
                    or act["steps"] <= strictest_max_steps
                ),
                "inaccessible_for_travelers": inaccessible_for,
            }
        )

    dest_rules = world.rules["destinations"][dest]
    required_docs = [
        {"doc_id": doc_id, **world.rules["documents"][doc_id]}
        for doc_id in dest_rules["documents"]
    ]

    return {
        "destination": dest,
        "destination_rules": dest_rules,
        "required_documents": required_docs,
        "timing_rules": world.rules["timing"],
        "room_types": world.rules["room_types"],
        "transport": transport,
        "hotels": hotels,
        "activities": activities,
    }


def compute_day_windows(
    destination: str,
    outbound_transport_id: str,
    return_transport_id: str,
) -> dict[str, Any]:
    """Deterministically compute valid activity time windows on arrival and departure days.

    Args:
        destination: Destination code ('ETH', 'ATH', or 'LON').
        outbound_transport_id: Transport ID for the outbound leg.
        return_transport_id: Transport ID for the return leg.

    Returns:
        Dictionary with earliest arrival-day start time, latest return-day end time,
        and operating days for both transport legs.
    """
    world = get_world_data()
    dest = destination.strip().upper()
    if dest not in world.rules["destinations"]:
        return {"error": f"Unknown destination '{dest}'."}

    out_t = world.transport.get(outbound_transport_id)
    ret_t = world.transport.get(return_transport_id)
    if not out_t:
        return {"error": f"Unknown outbound_transport_id '{outbound_transport_id}'."}
    if not ret_t:
        return {"error": f"Unknown return_transport_id '{return_transport_id}'."}
    if out_t["city"] != dest or out_t["direction"] != "outbound":
        return {"error": f"'{outbound_transport_id}' is not an outbound leg for '{dest}'."}
    if ret_t["city"] != dest or ret_t["direction"] != "return":
        return {"error": f"'{return_transport_id}' is not a return leg for '{dest}'."}

    dinfo = world.rules["destinations"][dest]
    timing = world.rules["timing"]
    transfer_min = dinfo["transfer_min"]

    earliest_start_min = tmin(out_t["arrive"]) + transfer_min
    ret_buffer = (
        timing["flight_checkin_buffer_min"]
        if ret_t["mode"] == "flight"
        else timing["bus_buffer_min"]
    )
    latest_end_min = tmin(ret_t["depart"]) - ret_buffer - transfer_min

    return {
        "destination": dest,
        "transfer_min": transfer_min,
        "outbound": {
            "transport_id": out_t["id"],
            "mode": out_t["mode"],
            "depart": out_t["depart"],
            "arrive": out_t["arrive"],
            "days": out_t["days"],
            "earliest_activity_start": fmt_min(earliest_start_min),
        },
        "return": {
            "transport_id": ret_t["id"],
            "mode": ret_t["mode"],
            "depart": ret_t["depart"],
            "arrive": ret_t["arrive"],
            "days": ret_t["days"],
            "buffer_min": ret_buffer,
            "latest_activity_end": fmt_min(latest_end_min),
        },
    }
