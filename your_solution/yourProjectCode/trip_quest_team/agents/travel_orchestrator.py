"""Hub-and-Spoke TravelOrchestrator coordinating the 3 specialist ADK agents.

Implements Tasks T2.1-T2.7:
- Strict Hub-and-Spoke communication (specialists never talk directly).
- Monotonic TraceRecorder enforcing validate.py check_trace invariants (1 <= round <= 3).
- Stage 0 Pre-Check -> Rounds 1..3 (propose/revise + parallel compliance & budget audit).
- Dynamic relaxation selection & verified alternative construction on infeasible scenarios.
- Escalation summarizer agent formulating Hebrew violated_constraints & question_for_human.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from google.adk.agents.llm_agent import Agent

from ..config import CRITIC_TIMEOUT_SEC, MODEL_FALLBACK_CHAIN, PLANNER_TIMEOUT_SEC
from ..runner import invoke_specialist
from ..schemas import (
    AlternativePlan,
    BudgetReview,
    ComplianceReview,
    DraftPlan,
    EligibilityReport,
    EscalationSummary,
    FinalBudget,
    RelaxKey,
    TraceAction,
    TraceEvent,
    TripPlanOutput,
)
from ..usage import UsageTracker
from .budget_agent import create_budget_agent
from .compliance_agent import create_compliance_agent
from .itinerary_agent import create_itinerary_agent

ESCALATION_SYSTEM_PROMPT = """You are `travel_orchestrator` (סוכן הנסיעות הראשי) in escalation mode for The Trip Quest.

## Role
The team exhausted all planning rounds and could not satisfy every hard constraint simultaneously, so the trip status is `infeasible`. You are given the verified blocking facts (Pre-Check blocks, budget gaps, and the verified alternatives already built by the team).

## Task
Produce a clear, concise, honest Hebrew escalation for Noa (נועה, the trip organizer):
1. `violated_constraints`: A list of 2-4 crisp Hebrew sentences explaining the exact conflicting constraints (using ONLY the verified numbers and facts provided in the input; never invent numbers).
2. `question_for_human`: One clear, direct Hebrew question addressed to Noa presenting the concrete verified alternatives and asking which constraint she prefers to relax.

## Output Format
Return ONLY valid JSON matching:
{
  "violated_constraints": ["...", "..."],
  "question_for_human": "..."
}
"""


def create_escalation_summarizer_agent(model: str | None = None) -> Agent:
    """Create the escalation summarizer LlmAgent used when status='infeasible'."""
    return Agent(
        model=model or MODEL_FALLBACK_CHAIN[0],
        name="travel_orchestrator",
        description="Formulates concise Hebrew escalation explanations and questions for Noa.",
        instruction=ESCALATION_SYSTEM_PROMPT,
        tools=[],
    )


@dataclass
class OrchestrationResult:
    """Complete artifacts produced by running TravelOrchestrator on one scenario."""

    scenario_id: str
    trip_plan: TripPlanOutput
    trace: list[TraceEvent]
    rounds_used: int


class TraceRecorder:
    """Append-only deterministic logger enforcing validate.py check_trace invariants."""

    def __init__(self) -> None:
        self._events: list[TraceEvent] = []

    def record(
        self,
        agent: str,
        action: TraceAction,
        summary: str,
        round_num: int,
    ) -> TraceEvent:
        """Append a validated TraceEvent with monotonic step and bounded round (1..3)."""
        bounded_round = max(1, min(3, int(round_num)))
        event = TraceEvent(
            step=len(self._events) + 1,
            agent=agent,
            action=action,
            summary=summary.strip(),
            round=bounded_round,
        )
        self._events.append(event)
        return event

    def to_list(self) -> list[TraceEvent]:
        """Return a shallow copy of all recorded trace events."""
        return list(self._events)


class TravelOrchestrator:
    """Deterministic Hub-and-Spoke orchestrator coordinating the 3 specialist agents."""

    MAX_ROUNDS: int = 3
    MAX_ALT_ATTEMPTS: int = 3
    TARGET_ALTERNATIVES: int = 2

    def __init__(
        self,
        preferred_model: str | None = None,
        usage_tracker: UsageTracker | None = None,
    ) -> None:
        self.preferred_model = preferred_model
        self.usage_tracker = usage_tracker

    async def run_scenario(self, scenario_id: str) -> OrchestrationResult:
        """Execute Stage 0 Pre-Check -> Rounds 1..3 -> Feasible/Infeasible workflow."""
        started = time.perf_counter()
        trace = TraceRecorder()

        trace.record(
            agent="travel_orchestrator",
            action="propose",
            summary=f"פותח תכנון לתרחיש {scenario_id} ומפעיל בדיקת היתכנות יעדים ודרכונים (Pre-Check)",
            round_num=1,
        )

        # Stage 0: Pre-Check
        eligibility = await self._run_pre_check(scenario_id, trace)
        eligible_destinations = list(eligibility.eligible_destinations)

        if not eligible_destinations:
            trip_plan = await self._escalate_infeasible(
                scenario_id=scenario_id,
                final_round=1,
                eligibility=eligibility,
                last_compliance=None,
                last_budget=None,
                trace=trace,
            )
            elapsed = time.perf_counter() - started
            if self.usage_tracker is not None:
                self.usage_tracker.set_scenario_meta(
                    scenario_id=scenario_id,
                    status=trip_plan.status,
                    rounds_used=1,
                    alternatives_count=len(trip_plan.alternatives or []),
                    elapsed_sec=elapsed,
                )
            return OrchestrationResult(
                scenario_id=scenario_id,
                trip_plan=trip_plan,
                trace=trace.to_list(),
                rounds_used=1,
            )

        # Rounds 1..3: Propose / Revise + Parallel Compliance & Budget Audit
        previous_draft: DraftPlan | None = None
        veto_feedback: list[str] = []
        last_compliance: ComplianceReview | None = None
        last_budget: BudgetReview | None = None

        for round_num in range(1, self.MAX_ROUNDS + 1):
            draft = await self._propose_or_revise(
                scenario_id=scenario_id,
                round_num=round_num,
                eligible_destinations=eligible_destinations,
                previous_draft=previous_draft,
                veto_feedback=veto_feedback,
                trace=trace,
            )

            compliance, budget = await self._audit_draft(
                scenario_id=scenario_id,
                draft=draft,
                round_num=round_num,
                trace=trace,
                ignored_constraints=None,
                record_to_trace=True,
            )
            last_compliance = compliance
            last_budget = budget

            if compliance.approved and budget.approved:
                trace.record(
                    agent="travel_orchestrator",
                    action="approve",
                    summary=(
                        f"התוכנית ליעד {draft.destination} אושרה ע\"י compliance_agent "
                        f"ו-budget_agent בסבב {round_num} (עלות כוללת: {budget.total_ils:,} ש\"ח)"
                    ),
                    round_num=round_num,
                )
                trip_plan = self._assemble_feasible_plan(draft, budget)
                elapsed = time.perf_counter() - started
                if self.usage_tracker is not None:
                    self.usage_tracker.set_scenario_meta(
                        scenario_id=scenario_id,
                        status="feasible",
                        rounds_used=round_num,
                        elapsed_sec=elapsed,
                    )
                return OrchestrationResult(
                    scenario_id=scenario_id,
                    trip_plan=trip_plan,
                    trace=trace.to_list(),
                    rounds_used=round_num,
                )

            previous_draft = draft
            veto_feedback = self._merge_veto_feedback(
                draft=draft,
                eligible_destinations=eligible_destinations,
                compliance=compliance,
                budget=budget,
            )

            if round_num < self.MAX_ROUNDS:
                trace.record(
                    agent="travel_orchestrator",
                    action="revise",
                    summary=(
                        f"מאחד {len(veto_feedback)} הערות פסילה מסבב {round_num} "
                        f"ומחזיר ל-itinerary_agent לסבב תיקון {round_num + 1}"
                    ),
                    round_num=round_num + 1,
                )

        # Round 3 exhausted without dual approval -> Escalate to Noa
        trip_plan = await self._escalate_infeasible(
            scenario_id=scenario_id,
            final_round=self.MAX_ROUNDS,
            eligibility=eligibility,
            last_compliance=last_compliance,
            last_budget=last_budget,
            trace=trace,
        )
        elapsed = time.perf_counter() - started
        if self.usage_tracker is not None:
            self.usage_tracker.set_scenario_meta(
                scenario_id=scenario_id,
                status="infeasible",
                rounds_used=self.MAX_ROUNDS,
                alternatives_count=len(trip_plan.alternatives or []),
                elapsed_sec=elapsed,
            )
        return OrchestrationResult(
            scenario_id=scenario_id,
            trip_plan=trip_plan,
            trace=trace.to_list(),
            rounds_used=self.MAX_ROUNDS,
        )

    async def _run_pre_check(
        self,
        scenario_id: str,
        trace: TraceRecorder,
    ) -> EligibilityReport:
        """Invoke compliance_agent in Stage 0 Pre-Check mode."""
        payload = {
            "mode": "pre_check",
            "scenario_id": scenario_id,
            "ignored_constraints": [],
        }
        report, _ = await invoke_specialist(
            agent_factory=create_compliance_agent,
            payload=payload,
            schema_cls=EligibilityReport,
            preferred_model=self.preferred_model,
            timeout_sec=CRITIC_TIMEOUT_SEC,
            usage_tracker=self.usage_tracker,
            scenario_id=scenario_id,
            round_num=1,
        )

        eligible_str = ", ".join(report.eligible_destinations) or "אין"
        blocked_parts = [
            f"{b.destination} ({'; '.join(b.reasons_he)})"
            for b in report.blocked_destinations
        ]

        if report.blocked_destinations:
            blocked_codes = ", ".join(b.destination for b in report.blocked_destinations)
            trace.record(
                agent="compliance_agent",
                action="veto",
                summary=(
                    f"Pre-Check פסילת יעד: {' ; '.join(blocked_parts)} | "
                    f"יעדים כשירים שנותרו: {eligible_str}"
                ),
                round_num=1,
            )
            if report.eligible_destinations:
                trace.record(
                    agent="travel_orchestrator",
                    action="revise",
                    summary=(
                        f"מסיר את היעדים שנפסלו ({blocked_codes}) ומנתב את itinerary_agent "
                        f"לתכנון ביעדים המאושרים בלבד ({eligible_str})"
                    ),
                    round_num=1,
                )
        else:
            trace.record(
                agent="compliance_agent",
                action="approve",
                summary=f"Pre-Check: כל היעדים המותרים כשירים ({eligible_str})",
                round_num=1,
            )
        return report

    async def _propose_or_revise(
        self,
        scenario_id: str,
        round_num: int,
        eligible_destinations: list[str],
        previous_draft: DraftPlan | None,
        veto_feedback: list[str],
        trace: TraceRecorder,
    ) -> DraftPlan:
        """Invoke itinerary_agent in propose (round 1) or revise (rounds 2-3) mode."""
        mode = "propose" if round_num == 1 else "revise"
        payload: dict[str, Any] = {
            "mode": mode,
            "scenario_id": scenario_id,
            "eligible_destinations": eligible_destinations,
        }
        if previous_draft is not None:
            payload["previous_draft"] = previous_draft.model_dump()
        if veto_feedback:
            payload["veto_feedback"] = veto_feedback

        draft, _ = await invoke_specialist(
            agent_factory=create_itinerary_agent,
            payload=payload,
            schema_cls=DraftPlan,
            preferred_model=self.preferred_model,
            timeout_sec=PLANNER_TIMEOUT_SEC,
            usage_tracker=self.usage_tracker,
            scenario_id=scenario_id,
            round_num=round_num,
        )

        hotels_str = ", ".join(lo.hotel_id for lo in draft.lodging) or "ללא מלון"
        verb = "מציע" if mode == "propose" else "מתקן"
        trace.record(
            agent="itinerary_agent",
            action="propose" if mode == "propose" else "revise",
            summary=(
                f"{verb} תוכנית ליעד {draft.destination} (מלונות: {hotels_str}, "
                f"{len(draft.traveler_ids)} מטיילים)"
            ),
            round_num=round_num,
        )
        return draft

    async def _audit_draft(
        self,
        scenario_id: str,
        draft: DraftPlan,
        round_num: int,
        trace: TraceRecorder,
        ignored_constraints: list[str] | None = None,
        record_to_trace: bool = True,
    ) -> tuple[ComplianceReview, BudgetReview]:
        """Run compliance_agent and budget_agent in parallel on the same draft."""
        relaxes = list(ignored_constraints or [])
        draft_dict = draft.model_dump()

        compliance_payload = {
            "mode": "review",
            "scenario_id": scenario_id,
            "ignored_constraints": relaxes,
            "draft_plan": draft_dict,
        }
        budget_payload = {
            "scenario_id": scenario_id,
            "ignore_budget_veto": "budget" in relaxes,
            "draft_plan": draft_dict,
        }

        (compliance, _), (budget, _) = await asyncio.gather(
            invoke_specialist(
                agent_factory=create_compliance_agent,
                payload=compliance_payload,
                schema_cls=ComplianceReview,
                preferred_model=self.preferred_model,
                timeout_sec=CRITIC_TIMEOUT_SEC,
                usage_tracker=self.usage_tracker,
                scenario_id=scenario_id,
                round_num=round_num,
            ),
            invoke_specialist(
                agent_factory=create_budget_agent,
                payload=budget_payload,
                schema_cls=BudgetReview,
                preferred_model=self.preferred_model,
                timeout_sec=CRITIC_TIMEOUT_SEC,
                usage_tracker=self.usage_tracker,
                scenario_id=scenario_id,
                round_num=round_num,
            ),
        )

        if record_to_trace:
            if compliance.approved:
                trace.record(
                    agent="compliance_agent",
                    action="approve",
                    summary=f"כל האילוצים הקשיחים ביעד {draft.destination} עברו בהצלחה",
                    round_num=round_num,
                )
            else:
                first_v = compliance.violations[0].detail_he if compliance.violations else "הפרת אילוץ"
                trace.record(
                    agent="compliance_agent",
                    action="veto",
                    summary=f"פסילה ({len(compliance.violations)} הפרות): {first_v}",
                    round_num=round_num,
                )

            if budget.approved:
                trace.record(
                    agent="budget_agent",
                    action="approve",
                    summary=f"עלות כוללת {budget.total_ils:,} ש\"ח עומדת בתקציב הקבוצתי והאישי",
                    round_num=round_num,
                )
            else:
                breach_parts = [
                    (
                        f"תקציב קבוצתי חורג ב-{d.diff_ils:,} ש\"ח ({d.actual_ils:,} מול {d.limit_ils:,})"
                        if d.scope == "group"
                        else f"תקציב אישי של {d.traveler_id} חורג ב-{d.diff_ils:,} ש\"ח ({d.actual_ils:,} מול {d.limit_ils:,})"
                    )
                    for d in budget.over_budget_details
                ]
                trace.record(
                    agent="budget_agent",
                    action="veto",
                    summary="פסילת תקציב: " + " ; ".join(breach_parts),
                    round_num=round_num,
                )

        return compliance, budget

    def _merge_veto_feedback(
        self,
        draft: DraftPlan,
        eligible_destinations: list[str],
        compliance: ComplianceReview,
        budget: BudgetReview,
    ) -> list[str]:
        """Merge compliance and budget vetoes into actionable Hebrew revision directives."""
        feedback: list[str] = []
        for v in compliance.violations:
            feedback.append(f"[{v.rule}] {v.detail_he}")

        for b in budget.over_budget_details:
            if b.scope == "group":
                feedback.append(
                    f"[budget] העלות הקבוצתית ({b.actual_ils:,} ש\"ח) חורגת מהתקציב "
                    f"({b.limit_ils:,} ש\"ח) ב-{b.diff_ils:,} ש\"ח."
                )
            else:
                feedback.append(
                    f"[budget] העלות האישית של {b.traveler_id} ({b.actual_ils:,} ש\"ח) "
                    f"חורגת מהתקרה ({b.limit_ils:,} ש\"ח) ב-{b.diff_ils:,} ש\"ח. "
                    "שקול להעביר אותו לחדר זוגי, לבחור מלון/תחבורה זולים יותר או להפחית פעילויות יקרות."
                )

        if not budget.approved:
            other_dests = [d for d in eligible_destinations if d != draft.destination]
            if other_dests:
                feedback.append(
                    f"[hint] היעד הנוכחי {draft.destination} חורג מהתקציב; "
                    f"מותר ומומלץ לשקול מעבר ליעד חוקי זול יותר מתוך: {', '.join(other_dests)}."
                )
        return feedback

    def _select_relaxation_candidates(
        self,
        eligibility: EligibilityReport,
        last_compliance: ComplianceReview | None,
        last_budget: BudgetReview | None,
    ) -> list[tuple[list[RelaxKey], list[str]]]:
        """Dynamically select ordered (relaxes, target_destinations) pairs from root causes."""
        candidates: list[tuple[list[RelaxKey], list[str]]] = []

        # 1. If a destination was blocked by abroad_only (e.g., ETH in s4)
        abroad_blocked = [
            b.destination
            for b in eligibility.blocked_destinations
            if any("abroad_only" in r or "בחו\"ל" in r for r in b.reasons_he)
        ]
        if abroad_blocked:
            candidates.append((["abroad_only"], abroad_blocked))

        # 2. If a destination was blocked by passport (e.g., ATH in s4)
        passport_blocked = [
            b.destination
            for b in eligibility.blocked_destinations
            if any("דרכון" in r or "שנגן" in r for r in b.reasons_he)
        ]
        if passport_blocked:
            candidates.append((["passport"], passport_blocked))

        # 3. If budget vetoed an eligible destination (e.g., LON in s4)
        if last_budget is not None and not last_budget.approved and eligibility.eligible_destinations:
            candidates.append((["budget"], list(eligibility.eligible_destinations)))

        # 4. Fallback backup relaxations to guarantee >= 2 candidates
        if not any(c[0] == ["budget"] for c in candidates):
            target = list(eligibility.eligible_destinations) or ["LON", "ETH"]
            candidates.append((["budget"], target))
        if len(candidates) < 2:
            candidates.append((["abroad_only"], ["ETH"]))
        candidates.append((["everyone_travels"], ["ATH"]))

        return candidates

    async def _build_verified_alternative(
        self,
        scenario_id: str,
        relaxes: list[RelaxKey],
        target_destinations: list[str],
        trace: TraceRecorder,
    ) -> AlternativePlan | None:
        """Build and verify a single alternative plan under the given relaxation."""
        previous_draft: DraftPlan | None = None
        veto_feedback: list[str] = []

        for attempt in range(1, self.MAX_ALT_ATTEMPTS + 1):
            payload: dict[str, Any] = {
                "mode": "alternative" if attempt == 1 else "revise",
                "scenario_id": scenario_id,
                "eligible_destinations": target_destinations,
                "relaxed_constraints": relaxes,
                "note": (
                    f"Build a complete valid alternative trip plan for destination "
                    f"{target_destinations[0]} while relaxing ONLY {relaxes}. "
                    "All other hard constraints (including budget if 'budget' is not relaxed, "
                    "max_steps, dietary, Shabbat, timing buffers, and required documents) "
                    "MUST be satisfied 100%."
                ),
            }
            if "everyone_travels" in relaxes:
                # Exclude the primary blocking traveler (yael for Schengen passport, else ran for tight cap).
                excluded = "yael" if "ATH" in target_destinations else "ran"
                allowed_ids = [t for t in ("noa", "dana", "itai", "ran", "yael") if t != excluded]
                payload["allowed_traveler_ids"] = allowed_ids
                payload["note"] += (
                    f" Because 'everyone_travels' is relaxed, include ONLY {allowed_ids} "
                    f"(exclude '{excluded}' from traveler_ids and all bookings)."
                )
            if previous_draft is not None:
                payload["previous_draft"] = previous_draft.model_dump()
            if veto_feedback:
                payload["veto_feedback"] = veto_feedback

            draft, _ = await invoke_specialist(
                agent_factory=create_itinerary_agent,
                payload=payload,
                schema_cls=DraftPlan,
                preferred_model=self.preferred_model,
                timeout_sec=PLANNER_TIMEOUT_SEC,
                usage_tracker=self.usage_tracker,
                scenario_id=scenario_id,
                round_num=self.MAX_ROUNDS,
            )

            compliance, budget = await self._audit_draft(
                scenario_id=scenario_id,
                draft=draft,
                round_num=self.MAX_ROUNDS,
                trace=trace,
                ignored_constraints=relaxes,
                record_to_trace=False,
            )

            if compliance.approved and budget.approved:
                return AlternativePlan(
                    relaxes=relaxes,
                    destination=draft.destination,
                    traveler_ids=draft.traveler_ids,
                    transport=draft.transport,
                    lodging=draft.lodging,
                    days=draft.days,
                    documents=draft.documents,
                    budget=FinalBudget(
                        total=budget.total_ils,
                        by_category=budget.by_category,
                    ),
                    tradeoffs=draft.tradeoffs,
                )

            previous_draft = draft
            veto_feedback = self._merge_veto_feedback(
                draft=draft,
                eligible_destinations=target_destinations,
                compliance=compliance,
                budget=budget,
            )

        return None

    async def _escalate_infeasible(
        self,
        scenario_id: str,
        final_round: int,
        eligibility: EligibilityReport,
        last_compliance: ComplianceReview | None,
        last_budget: BudgetReview | None,
        trace: TraceRecorder,
    ) -> TripPlanOutput:
        """Build >=2 verified alternatives, formulate Hebrew escalation, and log escalate."""
        candidates = self._select_relaxation_candidates(
            eligibility=eligibility,
            last_compliance=last_compliance,
            last_budget=last_budget,
        )

        alternatives: list[AlternativePlan] = []
        for relaxes, target_dests in candidates:
            if len(alternatives) >= self.TARGET_ALTERNATIVES:
                break
            alt = await self._build_verified_alternative(
                scenario_id=scenario_id,
                relaxes=relaxes,
                target_destinations=target_dests,
                trace=trace,
            )
            if alt is not None:
                alternatives.append(alt)

        if len(alternatives) < 2:
            raise RuntimeError(
                f"Failed to build at least 2 verified alternatives for infeasible scenario {scenario_id} "
                f"(built {len(alternatives)})."
            )

        summary_payload = {
            "scenario_id": scenario_id,
            "blocked_destinations": [b.model_dump() for b in eligibility.blocked_destinations],
            "eligible_destinations": list(eligibility.eligible_destinations),
            "last_compliance_violations": (
                [v.detail_he for v in last_compliance.violations] if last_compliance else []
            ),
            "last_budget_overages": (
                [d.model_dump() for d in last_budget.over_budget_details] if last_budget else []
            ),
            "verified_alternatives": [
                {
                    "destination": a.destination,
                    "relaxes": a.relaxes,
                    "total_ils": a.budget.total,
                }
                for a in alternatives
            ],
        }

        try:
            escalation, _ = await invoke_specialist(
                agent_factory=create_escalation_summarizer_agent,
                payload=summary_payload,
                schema_cls=EscalationSummary,
                preferred_model=self.preferred_model,
                timeout_sec=CRITIC_TIMEOUT_SEC,
                usage_tracker=self.usage_tracker,
                scenario_id=scenario_id,
                round_num=final_round,
            )
        except Exception:  # noqa: BLE001
            # Deterministic Hebrew fallback if summarizer fails
            violated = [
                f"{b.destination}: {'; '.join(b.reasons_he)}"
                for b in eligibility.blocked_destinations
            ]
            if last_budget and last_budget.over_budget_details:
                for d in last_budget.over_budget_details:
                    violated.append(
                        f"חריגת תקציב ({d.scope}): {d.actual_ils:,} ש\"ח מול תקרה של {d.limit_ils:,} ש\"ח"
                    )
            escalation = EscalationSummary(
                violated_constraints=violated or ["לא ניתן לעמוד בכל האילוצים הקשיחים במקביל."],
                question_for_human=(
                    "נועה, אי אפשר לעמוד בכל האילוצים יחד — איזו חלופה תעדיפי? "
                    "למשל לוותר על דרישת חו\"ל (אילת בתקציב) או להסדיר את תוקף הדרכון של יעל (אתונה בתקציב)?"
                ),
            )

        trace.record(
            agent="travel_orchestrator",
            action="escalate",
            summary=(
                f"אין פתרון העומד בכל האילוצים אחרי {final_round} סבבים; "
                f"מסלים לנועה עם {len(alternatives)} חלופות מאומתות"
            ),
            round_num=final_round,
        )

        return TripPlanOutput(
            scenario_id=scenario_id,
            status="infeasible",
            violated_constraints=escalation.violated_constraints,
            question_for_human=escalation.question_for_human,
            alternatives=alternatives,
        )

    @staticmethod
    def _assemble_feasible_plan(
        draft: DraftPlan,
        budget: BudgetReview,
    ) -> TripPlanOutput:
        """Deterministically assemble a feasible TripPlanOutput with exact budget totals."""
        return TripPlanOutput(
            scenario_id=draft.scenario_id,
            status="feasible",
            destination=draft.destination,
            traveler_ids=draft.traveler_ids,
            transport=draft.transport,
            lodging=draft.lodging,
            days=draft.days,
            documents=draft.documents,
            budget=FinalBudget(
                total=budget.total_ils,
                by_category=budget.by_category,
            ),
            tradeoffs=draft.tradeoffs,
        )
