"""Pydantic v2 schemas for inter-agent contracts in The Trip Quest."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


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
    destination: Literal["ETH", "ATH", "LON"]
    traveler_ids: list[str]
    transport: list[TransportBooking]
    lodging: list[LodgingBooking]
    days: list[DayPlan]
    documents: list[DocumentEntry] = Field(default_factory=list)
    tradeoffs: list[TradeoffEntry] = Field(default_factory=list)


class DestinationEligibility(BaseModel):
    """Eligibility verdict for a single destination during Stage 0 Pre-Check."""

    destination: Literal["ETH", "ATH", "LON"]
    eligible: bool
    reasons_he: list[str] = Field(default_factory=list)
    required_documents: list[str] = Field(default_factory=list)


class EligibilityReport(BaseModel):
    """Pre-Check output produced by compliance_agent before Round 1."""

    scenario_id: str
    eligible_destinations: list[Literal["ETH", "ATH", "LON"]]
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
