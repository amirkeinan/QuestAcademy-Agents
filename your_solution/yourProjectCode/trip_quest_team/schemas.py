"""Pydantic v2 schemas for inter-agent contracts and Stage 4 final outputs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

TraceAction = Literal["propose", "veto", "revise", "approve", "escalate"]
RelaxKey = Literal["budget", "passport", "abroad_only", "everyone_travels"]
DestinationCode = Literal["ETH", "ATH", "LON"]


class TransportBooking(BaseModel):
    """A single outbound or return transport leg for a group of travelers."""

    transport_id: str
    date: str
    traveler_ids: list[str]


class RoomAssignment(BaseModel):
    """A single hotel room assignment."""

    room_type: Literal["single", "double"]
    traveler_ids: list[str]


class LodgingBooking(BaseModel):
    """Hotel booking with room assignments for the stay."""

    hotel_id: str
    check_in: str
    check_out: str
    rooms: list[RoomAssignment]


class ActivityItem(BaseModel):
    """A scheduled activity or meal on a given day."""

    activity_id: str
    start: str
    end: str
    traveler_ids: list[str]


class DayPlan(BaseModel):
    """Schedule for a single date of the trip."""

    date: str
    items: list[ActivityItem] = Field(default_factory=list)


class DocumentEntry(BaseModel):
    """Required travel document entry for specific travelers."""

    doc_id: str
    traveler_ids: list[str]


class TradeoffEntry(BaseModel):
    """Explanation of a soft-preference compromise made during planning."""

    issue: str
    decision: str
    reason: str
    traveler_id: str | None = None


class DraftPlan(BaseModel):
    """Structured output produced by itinerary_agent."""

    scenario_id: str
    destination: DestinationCode
    traveler_ids: list[str]
    transport: list[TransportBooking]
    lodging: list[LodgingBooking]
    days: list[DayPlan]
    documents: list[DocumentEntry] = Field(default_factory=list)
    tradeoffs: list[TradeoffEntry] = Field(default_factory=list)


class DestinationEligibility(BaseModel):
    """Eligibility verdict for a single destination during Stage 0 Pre-Check."""

    destination: DestinationCode
    eligible: bool
    reasons_he: list[str] = Field(default_factory=list)
    required_documents: list[str] = Field(default_factory=list)


class EligibilityReport(BaseModel):
    """Pre-Check output produced by compliance_agent before Round 1."""

    scenario_id: str
    eligible_destinations: list[DestinationCode]
    blocked_destinations: list[DestinationEligibility]
    details: list[DestinationEligibility]


class ComplianceViolation(BaseModel):
    """A single hard-constraint violation reported by compliance_agent."""

    rule: str
    entity_id: str | None = None
    traveler_id: str | None = None
    detail_he: str


class ComplianceReview(BaseModel):
    """Hard-constraint audit output produced by compliance_agent."""

    approved: bool
    violations: list[ComplianceViolation] = Field(default_factory=list)


class OverBudgetDetail(BaseModel):
    """A single group or personal budget breach reported by budget_agent."""

    scope: str
    traveler_id: str | None = None
    limit_ils: int
    actual_ils: int
    diff_ils: int


class BudgetReview(BaseModel):
    """Deterministic budget audit output produced by budget_agent."""

    approved: bool
    total_ils: int
    by_category: dict[str, int]
    per_traveler_ils: dict[str, int]
    over_budget_details: list[OverBudgetDetail] = Field(default_factory=list)


class FinalBudget(BaseModel):
    """Final budget block serialized into trip_plan_<id>.json."""

    total: int
    by_category: dict[str, int]


class TraceEvent(BaseModel):
    """Single event entry in trace_<id>.json complying with validate.py."""

    step: int = Field(ge=1)
    agent: str
    action: TraceAction
    summary: str
    round: int = Field(ge=1, le=3)


class AlternativePlan(BaseModel):
    """Complete verified alternative trip plan included when status='infeasible'."""

    relaxes: list[RelaxKey]
    destination: DestinationCode
    traveler_ids: list[str]
    transport: list[TransportBooking]
    lodging: list[LodgingBooking]
    days: list[DayPlan]
    documents: list[DocumentEntry] = Field(default_factory=list)
    budget: FinalBudget
    tradeoffs: list[TradeoffEntry] = Field(default_factory=list)


class EscalationSummary(BaseModel):
    """Hebrew escalation summary produced for Noa when status='infeasible'."""

    violated_constraints: list[str]
    question_for_human: str


class TripPlanOutput(BaseModel):
    """Final trip_plan_<id>.json schema conforming to trip_plan.schema.json."""

    scenario_id: str
    status: Literal["feasible", "infeasible"]
    destination: DestinationCode | None = None
    traveler_ids: list[str] | None = None
    transport: list[TransportBooking] | None = None
    lodging: list[LodgingBooking] | None = None
    days: list[DayPlan] | None = None
    documents: list[DocumentEntry] | None = None
    budget: FinalBudget | None = None
    tradeoffs: list[TradeoffEntry] | None = None
    violated_constraints: list[str] | None = None
    question_for_human: str | None = None
    alternatives: list[AlternativePlan] | None = None
