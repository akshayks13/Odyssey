"""Pydantic models shared by agents and tools."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat


# ---------------------------------------------------------------------------
# Trip Analyst outputs
# ---------------------------------------------------------------------------

class TravelModel(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)


class PreferenceWeights(TravelModel):
    """User preference profile, each score in [0, 1]."""

    nature: float = 0.5
    adventure: float = 0.5
    food: float = 0.5
    nightlife: float = 0.2
    relaxation: float = 0.5
    culture: float = 0.5
    shopping: float = 0.2

    def as_dict(self) -> dict[str, float]:
        return self.model_dump()


class TripConstraints(TravelModel):
    max_daily_travel_hours: float = 4.0
    max_destinations: int = 4
    pace: str = "moderate"  # relaxed | moderate | packed
    fixed_base: str | None = Field(default=None, max_length=160)


class TripSpec(TravelModel):
    """Structured trip specification produced by the Trip Analyst Agent."""

    destination_region: str = Field(default="", description="Broad region/state/country, e.g. 'Goa, India'. Empty when the user did not say.")
    duration_days: int = Field(..., ge=1, le=30)
    travellers: int = Field(default=1, ge=1, le=80)
    budget_inr: float = Field(..., gt=0, le=100_000_000)
    preferences: PreferenceWeights = Field(default_factory=PreferenceWeights)
    constraints: TripConstraints = Field(default_factory=TripConstraints)
    interests: list[str] = Field(default_factory=list, max_length=6)
    start_date: Optional[str] = None  # ISO date, optional
    origin_city: Optional[str] = None
    end_city: str | None = Field(default=None, max_length=160)
    return_to_origin: bool = True
    needs_clarification: list[str] = Field(default_factory=list)
    clarifying_question: Optional[str] = None  # set when the request cannot be planned yet
    raw_input: str = ""


# ---------------------------------------------------------------------------
# Destination Discovery outputs
# ---------------------------------------------------------------------------

class Coordinates(TravelModel):
    lat: FiniteFloat = Field(ge=-90, le=90)
    lng: FiniteFloat = Field(ge=-180, le=180)


class Activity(TravelModel):
    id: str
    name: str
    destination: str
    category: str = "general"
    duration_minutes: int = 120
    cost_inr: float = 0.0
    rating: float = 4.0
    opening_hour: int = 9   # 24h clock, hour only for simplicity
    closing_hour: int = 18
    preference_score: float = 0.5
    coordinates: Optional[Coordinates] = None
    cost_known: bool = True
    opening_hours_known: bool = True
    is_closed: bool = False  # set true by disruption injection
    source: str = ""  # "foursquare" | "seed" | llm provider name
    matches_interests: list[str] = Field(default_factory=list)


class Destination(TravelModel):
    name: str
    region: str = ""
    coordinates: Coordinates
    preference_score: float = 0.5
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    weather_summary: Optional[str] = None
    weather_risk: bool = False
    source: str = ""


# ---------------------------------------------------------------------------
# Mobility & Routing outputs
# ---------------------------------------------------------------------------

class TransportMode(str, Enum):
    ROAD = "road"
    RAIL = "rail"
    AIR = "air"


class RouteLeg(TravelModel):
    origin: str
    destination: str
    mode: TransportMode = TransportMode.ROAD
    distance_km: float = 0.0
    duration_hours: float = 0.0
    cost_inr: float = 0.0
    available: bool = True
    summary: Optional[str] = None
    airline: Optional[str] = None  # operator: airline or railway
    vehicle: Optional[str] = None  # for a road hop: own_car, taxi, tempo_traveller or bus
    source: Optional[str] = None
    reason: Optional[str] = None
    date: Optional[str] = None
    origin_coordinates: Optional[Coordinates] = None
    destination_coordinates: Optional[Coordinates] = None


class Route(TravelModel):
    ordered_destinations: list[str]
    legs: list[RouteLeg] = Field(default_factory=list)
    total_distance_km: float = 0.0
    total_duration_hours: float = 0.0
    total_cost_inr: float = 0.0
    search_algorithm: str = "weighted_astar"
    nodes_expanded: int = 0
    return_leg: Optional[RouteLeg] = None  # last stop -> origin_city, when an origin was named


# ---------------------------------------------------------------------------
# Budget Optimization outputs
# ---------------------------------------------------------------------------

class Hotel(TravelModel):
    name: str
    destination: str
    price_per_night_inr: float
    rating: float = 4.0
    source: str = "seed"  # "gemini" | "seed" | "generated"


class BudgetLineItem(TravelModel):
    category: str
    amount_inr: float
    notes: str = ""


class BudgetBreakdown(TravelModel):
    hotels_inr: float = 0.0
    food_inr: float = 0.0
    activities_inr: float = 0.0
    transport_inr: float = 0.0
    misc_inr: float = 0.0
    total_inr: float = 0.0
    ceiling_inr: float = 0.0
    over_budget_by_inr: float = 0.0
    selected_hotels: list[Hotel] = Field(default_factory=list)
    line_items: list[BudgetLineItem] = Field(default_factory=list)
    tradeoff_suggestions: list[str] = Field(default_factory=list)
    unpriced_items: list[str] = Field(default_factory=list)

    @property
    def is_within_budget(self) -> bool:
        return self.total_inr <= self.ceiling_inr


# ---------------------------------------------------------------------------
# Itinerary Architect outputs
# ---------------------------------------------------------------------------

class ScheduledItem(TravelModel):
    activity_id: str
    activity_name: str
    destination: str
    start_hour: float  # decimal hour, e.g. 9.5 = 09:30
    end_hour: float
    category: str = "general"
    kind: str = "activity"  # activity | meal
    cost_inr: float = 0.0  # per person
    cost_known: bool = True
    opening_hours_known: bool = True
    source: str = ""
    coordinates: Coordinates | None = None
    matches_interests: list[str] = Field(default_factory=list)
    travel_minutes: int | None = None


class StayBlock(TravelModel):
    """Days and nights spent in one city. Shared by Budget (hotel bill) and Architect (schedule)."""

    destination: str
    days: int
    nights: int
    travel_day: bool = False  # first day is consumed by a long transfer


class DayWeather(TravelModel):
    summary: str = ""
    condition: str = ""
    tmin: Optional[float] = None
    tmax: Optional[float] = None
    rain_mm: float = 0.0
    rain_chance: Optional[int] = None
    rainy: bool = False
    source: str = "forecast"  # forecast | last year


class ItineraryDay(TravelModel):
    day_number: int
    destination: str
    date: Optional[str] = None  # ISO date
    kind: str = "sightseeing"  # sightseeing | travel | leisure
    note: Optional[str] = None
    weather: Optional[DayWeather] = None
    items: list[ScheduledItem] = Field(default_factory=list)
    travel_leg: Optional[RouteLeg] = None
    departure_leg: Optional[RouteLeg] = None
    overnight_hotel: Optional[Hotel] = None


class Itinerary(TravelModel):
    days: list[ItineraryDay] = Field(default_factory=list)
    total_cost_inr: float = 0.0
    optimization_score: float = 0.0
    score_breakdown: dict[str, float] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Critic & Replanner outputs
# ---------------------------------------------------------------------------

class IssueSeverity(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ValidationIssue(TravelModel):
    type: str  # BUDGET | SCHEDULE_CONFLICT | WEATHER | CLOSURE | TRANSPORT | TRAVEL_OVERLOAD
    day: Optional[int] = None
    severity: IssueSeverity = IssueSeverity.MEDIUM
    message: str = ""
    target_agent: Optional[str] = None  # which agent should fix this
    avoid: list[str] = Field(default_factory=list)  # places the fix must not use again


class ValidationReport(TravelModel):
    valid: bool = True
    issues: list[ValidationIssue] = Field(default_factory=list)  # blocking; drive replans
    score: float = 0.0


class ReplanDirective(TravelModel):
    target_agent: str
    reason: str
    constraints: dict = Field(default_factory=dict)


class AgentConflict(TravelModel):
    subject: str  # e.g. destination name
    claims: dict[str, str]  # agent_name -> claim/complaint
    resolution: Optional[str] = None


# ---------------------------------------------------------------------------
# Disruption events (dynamic re-planning)
# ---------------------------------------------------------------------------

class DisruptionType(str, Enum):
    WEATHER = "weather"
    CLOSURE = "closure"
    TRANSPORT = "transport"
    BUDGET_CUT = "budget_cut"


class Disruption(TravelModel):
    type: DisruptionType
    target: str  # destination or activity name affected
    description: str
    day: Optional[int] = None
    new_budget_inr: Optional[float] = Field(default=None, gt=0, le=100_000_000)


# ---------------------------------------------------------------------------
# Prompt-based editing
# ---------------------------------------------------------------------------

class EditLocks(TravelModel):
    """What the user has asked for so far. Every specialist reads these, so a later replan does not undo an edit."""

    pinned_cities: list[str] = Field(default_factory=list)
    excluded_cities: list[str] = Field(default_factory=list)
    preferred_mode: Optional[str] = None  # road | rail | air
    leg_modes: dict[str, TransportMode] = Field(default_factory=dict)
    hotel_prefs: dict[str, str] = Field(default_factory=dict)  # city (lowercase) or "*" -> cheapest | best | hotel name
    excluded_activities: list[str] = Field(default_factory=list)
    pinned_activities: dict[str, int] = Field(default_factory=dict)  # activity name -> day number
    free_days: list[int] = Field(default_factory=list)
    light_days: list[int] = Field(default_factory=list)
    pace: Optional[str] = None  # relaxed | moderate | packed
    day_start_hour: Optional[float] = None

    def describe(self) -> list[str]:
        out = []
        if self.pinned_cities:
            out.append("cities: " + ", ".join(self.pinned_cities))
        if self.excluded_cities:
            out.append("avoid: " + ", ".join(self.excluded_cities))
        if self.preferred_mode:
            out.append(f"travel by {self.preferred_mode}")
        out += [f"hotel ({city}): {pref}" for city, pref in self.hotel_prefs.items()]
        if self.excluded_activities:
            out.append("skip: " + ", ".join(self.excluded_activities))
        out += [f"{name} on day {day}" for name, day in self.pinned_activities.items()]
        if self.free_days:
            out.append(f"free days: {self.free_days}")
        if self.light_days:
            out.append(f"light days: {self.light_days}")
        if self.pace:
            out.append(f"pace: {self.pace}")
        if self.day_start_hour is not None:
            minutes = round(self.day_start_hour * 60)
            out.append(f"start at {minutes // 60:02}:{minutes % 60:02}")
        return out


class EditDirective(TravelModel):
    """What the Edit Router decided a user message means."""

    intent: str = "modify"  # modify | answer
    summary: str = ""
    reply: Optional[str] = None  # the answer, for a question
    spec_patch: dict = Field(default_factory=dict)  # TripSpec fields to change
    add_cities: list[str] = Field(default_factory=list)
    remove_cities: list[str] = Field(default_factory=list)
    lock_updates: EditLocks = Field(default_factory=EditLocks)
    unpin_activity: str | None = None
    swap_out_id: str | None = None
    keep_activities: dict[str, int] = Field(default_factory=dict)
    disruptions: list[Disruption] = Field(default_factory=list)
    entry: str = "answer"  # agent to re-run from, or "answer"
