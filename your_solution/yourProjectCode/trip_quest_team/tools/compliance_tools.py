"""Deterministic hard-constraint verification tools for compliance_agent.

Every rule check mirrors instructions_and_data/selfValidationTool/validate.py
so compliance_agent never disagrees with the official validator.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

from google.adk.tools.tool_context import ToolContext

from ..data_loader import (
    add_months,
    d_of,
    dow,
    fmt_min,
    get_world_data,
    hours_for,
    tmin,
)


def _normalize_plan(draft_plan: dict[str, Any] | str) -> dict[str, Any]:
    """Accept either a dict or a JSON string for defensive tool execution."""
    if isinstance(draft_plan, str):
        return json.loads(draft_plan)
    return draft_plan


def check_destination_eligibility(
    scenario_id: str,
    ignored_constraints: list[str] | None = None,
    traveler_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Perform Stage 0 Pre-Check of allowed destinations, abroad_only, and passports.

    Args:
        scenario_id: Scenario identifier ('s1'..'s4').
        ignored_constraints: Optional list of relaxed constraints (e.g. ['passport', 'abroad_only']).
        traveler_ids: Optional subset of traveler IDs (used when relaxing 'everyone_travels').

    Returns:
        EligibilityReport-compatible dictionary listing eligible and blocked destinations.
    """
    world = get_world_data()
    rules = world.rules
    scn = world.load_scenario(scenario_id)
    relax = set(ignored_constraints or [])

    end = d_of(scn["trip"]["end_date"])
    all_ids = [t["id"] for t in scn["travelers"]]
    tmap = {t["id"]: t for t in scn["travelers"]}
    ids = [i for i in (traveler_ids or all_ids) if i in tmap]

    eligible_destinations: list[str] = []
    blocked_destinations: list[dict[str, Any]] = []
    details: list[dict[str, Any]] = []

    for dest in scn["destinations_allowed"]:
        if dest not in rules["destinations"]:
            continue
        dinfo = rules["destinations"][dest]
        reasons_he: list[str] = []

        if scn.get("abroad_only") and not dinfo["abroad"] and "abroad_only" not in relax:
            reasons_he.append('בתרחיש הזה היעד חייב להיות בחו"ל (abroad_only: true)')

        pr = dinfo.get("passport")
        if pr and "passport" not in relax:
            for tid in ids:
                exp = d_of(tmap[tid]["passport_expires"])
                if pr["type"] == "schengen":
                    need = add_months(end, pr["min_validity_months_after_departure"])
                    if exp < need:
                        reasons_he.append(
                            f'הדרכון של {tmap[tid]["name"]} ({tid}) תקף עד {exp}, '
                            f'וביעד {dest} (שנגן) נדרש תוקף עד {need} לפחות (יציאה ב-{end})'
                        )
                elif pr["type"] == "valid_through_stay" and exp < end:
                    reasons_he.append(
                        f'הדרכון של {tmap[tid]["name"]} ({tid}) פג לפני סוף הטיול ({end})'
                    )

        entry = {
            "destination": dest,
            "eligible": len(reasons_he) == 0,
            "reasons_he": reasons_he,
            "required_documents": list(dinfo["documents"]),
        }
        details.append(entry)
        if entry["eligible"]:
            eligible_destinations.append(dest)
        else:
            blocked_destinations.append(entry)

    return {
        "scenario_id": scn["scenario_id"],
        "eligible_destinations": eligible_destinations,
        "blocked_destinations": blocked_destinations,
        "details": details,
    }


def validate_draft_compliance(
    scenario_id: str,
    draft_plan: dict[str, Any] | str,
    ignored_constraints: list[str] | None = None,
) -> dict[str, Any]:
    """Deterministically audit a draft_plan against all hard world & scenario rules.

    Checks destination eligibility, travelers, passports, required documents,
    transport days/dates/counts, lodging capacity/steps/bed coverage, and
    activity grounding/days/opening hours/duration/steps/dietary/timing/overlaps.

    Args:
        scenario_id: Scenario identifier ('s1'..'s4').
        draft_plan: Draft trip plan dictionary (or JSON string).
        ignored_constraints: Optional list of relaxed constraints for alternative plans.

    Returns:
        ComplianceReview-compatible dict: {'approved': bool, 'violations': [...]}.
    """
    world = get_world_data()
    rules = world.rules
    scn = world.load_scenario(scenario_id)
    plan = _normalize_plan(draft_plan)
    relax = set(ignored_constraints or [])

    violations: list[dict[str, Any]] = []

    def add_violation(
        rule: str,
        detail_he: str,
        entity_id: str | None = None,
        traveler_id: str | None = None,
    ) -> None:
        violations.append(
            {
                "rule": rule,
                "entity_id": entity_id,
                "traveler_id": traveler_id,
                "detail_he": detail_he,
            }
        )

    trip = scn["trip"]
    start, end = d_of(trip["start_date"]), d_of(trip["end_date"])
    nights = (end - start).days
    all_ids = [t["id"] for t in scn["travelers"]]
    tmap = {t["id"]: t for t in scn["travelers"]}

    # 1. Destination & abroad_only
    dest = plan.get("destination")
    if dest not in rules["destinations"] or dest not in scn["destinations_allowed"]:
        add_violation(
            "destination",
            f'היעד "{dest}" לא קיים בחבילה או אינו מותר בתרחיש',
            entity_id=str(dest) if dest is not None else None,
        )
        return {"approved": False, "violations": violations}

    dinfo = rules["destinations"][dest]
    if scn.get("abroad_only") and not dinfo["abroad"] and "abroad_only" not in relax:
        add_violation("abroad_only", 'בתרחיש הזה היעד חייב להיות בחו"ל', entity_id=dest)

    # 2. Travelers & everyone_travels
    raw_ids = plan.get("traveler_ids") or all_ids
    for tid in raw_ids:
        if tid not in tmap:
            add_violation("traveler", f'מטייל לא מוכר "{tid}"', traveler_id=tid)
    ids = [tid for tid in raw_ids if tid in tmap]
    missing = [tid for tid in all_ids if tid not in ids]
    if missing and "everyone_travels" not in relax:
        add_violation(
            "everyone_travels",
            "לא כל המטיילים נמצאים בתוכנית: " + ", ".join(missing),
        )

    # 3. Passports
    pr = dinfo.get("passport")
    if pr and "passport" not in relax:
        for tid in ids:
            exp = d_of(tmap[tid]["passport_expires"])
            if pr["type"] == "schengen":
                need = add_months(end, pr["min_validity_months_after_departure"])
                if exp < need:
                    add_violation(
                        "passport",
                        f'הדרכון של {tmap[tid]["name"]} תקף עד {exp}, ובאתונה צריך תוקף עד {need} לפחות (יציאה ב-{end})',
                        entity_id=dest,
                        traveler_id=tid,
                    )
            elif pr["type"] == "valid_through_stay" and exp < end:
                add_violation(
                    "passport",
                    f'הדרכון של {tmap[tid]["name"]} פג לפני סוף הטיול',
                    entity_id=dest,
                    traveler_id=tid,
                )

    # 4. Documents
    docs: dict[str, set[str]] = {}
    for doc_entry in plan.get("documents", []):
        doc_id = doc_entry.get("doc_id")
        if doc_id not in rules["documents"]:
            add_violation(
                "documents",
                f'מסמך לא קיים בחבילה "{doc_id}"',
                entity_id=str(doc_id) if doc_id is not None else None,
            )
            continue
        for tid in doc_entry.get("traveler_ids", []):
            docs.setdefault(doc_id, set()).add(tid)

    for needed_doc in dinfo["documents"]:
        have = docs.get(needed_doc, set())
        for tid in ids:
            if tid not in have:
                add_violation(
                    "documents",
                    f'חסר {rules["documents"][needed_doc]["name"]} עבור {tmap[tid]["name"]}',
                    entity_id=needed_doc,
                    traveler_id=tid,
                )

    # 5. Transport
    arrive: dict[str, int] = {}
    depart: dict[str, int] = {}
    seen_legs: dict[tuple[str, str], list[str]] = {}

    for tr in plan.get("transport", []):
        tid_leg = tr.get("transport_id")
        t = world.transport.get(tid_leg)
        if not t:
            add_violation(
                "transport",
                f'מזהה תחבורה לא קיים בחבילה "{tid_leg}"',
                entity_id=str(tid_leg) if tid_leg is not None else None,
            )
            continue
        if t["city"] != dest:
            add_violation("transport", f'{t["id"]} שייך ליעד אחר', entity_id=t["id"])
            continue
        try:
            leg_date = d_of(tr["date"])
        except Exception:
            add_violation("transport", f'תאריך לא תקין ב-{t["id"]}', entity_id=t["id"])
            continue
        if dow(leg_date) not in t["days"]:
            add_violation(
                "transport",
                f'{t["id"]} לא פועל ביום {rules["days"][dow(leg_date)]} ({leg_date})',
                entity_id=t["id"],
            )
        want_date = start if t["direction"] == "outbound" else end
        if leg_date != want_date:
            add_violation(
                "transport",
                f'{t["id"]} צריך להיות ב-{want_date} ולא ב-{leg_date}',
                entity_id=t["id"],
            )
        for tid in tr.get("traveler_ids", []):
            if tid not in ids:
                continue
            seen_legs.setdefault((tid, t["direction"]), []).append(t["id"])
            if t["direction"] == "outbound":
                arrive[tid] = tmin(t["arrive"]) + dinfo["transfer_min"]
            else:
                buf = (
                    rules["timing"]["flight_checkin_buffer_min"]
                    if t["mode"] == "flight"
                    else rules["timing"]["bus_buffer_min"]
                )
                depart[tid] = tmin(t["depart"]) - buf - dinfo["transfer_min"]

    for tid in ids:
        for direction, label_he in (("outbound", "הלוך"), ("return", "חזור")):
            count = len(seen_legs.get((tid, direction), []))
            if count != 1:
                add_violation(
                    "transport",
                    f'ל{tmap[tid]["name"]} יש {count} כרטיסי {label_he} (צריך בדיוק אחד)',
                    traveler_id=tid,
                )

    # 6. Lodging
    beds: dict[tuple[str, dt.date], list[str]] = {}
    for lo in plan.get("lodging", []):
        hid = lo.get("hotel_id")
        h = world.hotels.get(hid)
        if not h:
            add_violation(
                "lodging",
                f'מלון לא קיים בחבילה "{hid}"',
                entity_id=str(hid) if hid is not None else None,
            )
            continue
        if h["city"] != dest:
            add_violation("lodging", f'{h["id"]} נמצא ביעד אחר', entity_id=h["id"])
            continue
        try:
            ci, co = d_of(lo["check_in"]), d_of(lo["check_out"])
        except Exception:
            add_violation("lodging", f'תאריכים לא תקינים ב-{h["id"]}', entity_id=h["id"])
            continue
        num_nights = (co - ci).days
        if num_nights <= 0:
            add_violation(
                "lodging",
                f'check_out חייב להיות אחרי check_in ב-{h["id"]}',
                entity_id=h["id"],
            )
            continue
        for room in lo.get("rooms", []):
            rt = room.get("room_type")
            if rt not in h["room_price_per_night"]:
                add_violation(
                    "lodging",
                    f'סוג חדר לא קיים ב-{h["id"]}: "{rt}"',
                    entity_id=h["id"],
                )
                continue
            occ = room.get("traveler_ids", [])
            if len(occ) > rules["room_types"][rt]:
                add_violation(
                    "lodging",
                    f'בחדר {rt} ב-{h["id"]} יש {len(occ)} אנשים, מותר {rules["room_types"][rt]}',
                    entity_id=h["id"],
                )
            for tid in occ:
                if tid not in ids:
                    continue
                if tmap[tid]["max_steps"] is not None and h["steps"] > tmap[tid]["max_steps"]:
                    add_violation(
                        "steps",
                        f'{tmap[tid]["name"]} לא יכולה/יכול לעלות {h["steps"]} מדרגות ב-{h["id"]} (מקסימום {tmap[tid]["max_steps"]})',
                        entity_id=h["id"],
                        traveler_id=tid,
                    )
                for offset in range(num_nights):
                    beds.setdefault((tid, ci + dt.timedelta(days=offset)), []).append(h["id"])

    for tid in ids:
        for offset in range(nights):
            night_date = start + dt.timedelta(days=offset)
            bed_count = len(beds.get((tid, night_date), []))
            if bed_count != 1:
                add_violation(
                    "lodging",
                    f'ל{tmap[tid]["name"]} יש {bed_count} מיטות בלילה של {night_date} (צריך בדיוק אחת)',
                    traveler_id=tid,
                )

    # 7. Days & Activities
    busy: dict[tuple[str, dt.date], list[tuple[int, int, str]]] = {}
    for day in plan.get("days", []):
        try:
            day_date = d_of(day["date"])
        except Exception:
            add_violation("days", "תאריך לא תקין ב-days")
            continue
        if not (start <= day_date <= end):
            add_violation("days", f"{day_date} מחוץ לטווח תאריכי הטיול")
        day_key = dow(day_date)

        for item in day.get("items", []):
            aid = item.get("activity_id")
            act = world.activities.get(aid)
            if not act:
                add_violation(
                    "grounding",
                    f'פעילות לא קיימת בחבילה "{aid}"',
                    entity_id=str(aid) if aid is not None else None,
                )
                continue
            if act["city"] != dest:
                add_violation("activity", f'{act["id"]} נמצאת ביעד אחר', entity_id=act["id"])
                continue
            if day_key not in act["days"]:
                add_violation(
                    "activity",
                    f'{act["id"]} ({act["name"]}) סגורה ביום {rules["days"][day_key]} ({day_date})',
                    entity_id=act["id"],
                )
                continue

            open_str, close_str = hours_for(act, day_key)
            try:
                s_min, e_min = tmin(item["start"]), tmin(item["end"])
            except Exception:
                add_violation("activity", f'שעות לא תקינות ב-{act["id"]}', entity_id=act["id"])
                continue

            if s_min < tmin(open_str) or e_min > tmin(close_str):
                add_violation(
                    "activity",
                    f'{act["id"]} פתוחה {open_str}-{close_str} ביום {rules["days"][day_key]}, והתוכנית {item["start"]}-{item["end"]}',
                    entity_id=act["id"],
                )
            if e_min - s_min < act["duration_min"]:
                add_violation(
                    "activity",
                    f'{act["id"]} דורשת לפחות {act["duration_min"]} דקות',
                    entity_id=act["id"],
                )

            for tid in item.get("traveler_ids", []):
                if tid not in ids:
                    add_violation(
                        "activity",
                        f'מטייל לא מוכר ב-{act["id"]}: "{tid}"',
                        entity_id=act["id"],
                        traveler_id=tid,
                    )
                    continue
                traveler = tmap[tid]
                if traveler["max_steps"] is not None and act["steps"] > traveler["max_steps"]:
                    add_violation(
                        "steps",
                        f'{traveler["name"]} לא יכולה/יכול לעלות {act["steps"]} מדרגות ב-{act["id"]} (מקסימום {traveler["max_steps"]})',
                        entity_id=act["id"],
                        traveler_id=tid,
                    )
                if (
                    traveler["dietary"] == "vegetarian"
                    and act["category"] == "food"
                    and not act["vegetarian_ok"]
                ):
                    add_violation(
                        "dietary",
                        f'{traveler["name"]} צמחוני ו-{act["id"]} ({act["name"]}) לא מתאימה',
                        entity_id=act["id"],
                        traveler_id=tid,
                    )
                if day_date == start and tid in arrive and s_min < arrive[tid]:
                    add_violation(
                        "timing",
                        f'{traveler["name"]} מגיע/ה רק בשעה {fmt_min(arrive[tid])} (כולל העברה), ו-{act["id"]} מתחילה ב-{item["start"]}',
                        entity_id=act["id"],
                        traveler_id=tid,
                    )
                if day_date == end and tid in depart and e_min > depart[tid]:
                    add_violation(
                        "timing",
                        f'{traveler["name"]} צריך/ה לצאת בשעה {fmt_min(depart[tid])} לכל המאוחר, ו-{act["id"]} נגמרת ב-{item["end"]}',
                        entity_id=act["id"],
                        traveler_id=tid,
                    )
                for prev_s, prev_e, prev_id in busy.get((tid, day_date), []):
                    if s_min < prev_e and prev_s < e_min:
                        add_violation(
                            "overlap",
                            f'{traveler["name"]} בשתי פעילויות באותו זמן ({prev_id}, {act["id"]}) ב-{day_date}',
                            entity_id=act["id"],
                            traveler_id=tid,
                        )
                busy.setdefault((tid, day_date), []).append((s_min, e_min, act["id"]))

    return {
        "approved": len(violations) == 0,
        "violations": violations,
    }


def audit_current_draft_compliance(
    scenario_id: str,
    tool_context: ToolContext,
    ignored_constraints: list[str] | None = None,
) -> dict[str, Any]:
    """Audit the draft_plan stored in ADK session.state['draft_plan'] against all hard rules.

    Args:
        scenario_id: Scenario identifier ('s1'..'s4').
        tool_context: ADK ToolContext providing lossless access to session.state['draft_plan'].
        ignored_constraints: Optional list of relaxed constraints for alternative plans.

    Returns:
        ComplianceReview-compatible dict: {'approved': bool, 'violations': [...]}.
    """
    draft_plan = tool_context.state.get("draft_plan")
    if not draft_plan:
        return {
            "approved": False,
            "violations": [
                {
                    "rule": "schema",
                    "entity_id": None,
                    "traveler_id": None,
                    "detail_he": "לא נמצאה טיוטת טיול (draft_plan) ב-session.state",
                }
            ],
        }
    return validate_draft_compliance(scenario_id, draft_plan, ignored_constraints)
