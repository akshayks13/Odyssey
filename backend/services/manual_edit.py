"""Validate and preview direct itinerary changes against a saved revision."""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, StringConstraints

from agents.critic_replanner import critic_replanner_node
from agents.itinerary_architect import itinerary_architect_node
from config import MAX_REPLAN_ITERATIONS
from models.errors import PlanningError
from models.schemas import Activity, EditDirective, EditLocks, ItineraryDay
from orchestration.state import TripState

PlaceId = Annotated[str, StringConstraints(min_length=1, max_length=180)]


class ManualEdit(BaseModel):
    revision: int = Field(ge=1)
    action: Literal["add", "move", "earlier", "later", "remove", "free"]
    day: int = Field(ge=1, le=30)
    activity_id: PlaceId | None = None
    target_day: int | None = Field(default=None, ge=1, le=30)
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] | None = None
    duration_minutes: int = Field(default=60, ge=15, le=360)


def _ids(day: ItineraryDay) -> list[str]:
    return [item.activity_id for item in day.items if item.kind == "activity"]


def preview_schedule(state: TripState, request: ManualEdit) -> TripState:
    itinerary = state["final_itinerary"]
    days = {day.day_number: day for day in itinerary.days}
    day = days.get(request.day)
    if day is None or day.kind == "travel":
        raise PlanningError("Choose a day with time for sightseeing.", "manual_day_unavailable")

    locks = (state.get("edit_locks") or EditLocks()).model_copy(deep=True)
    pins = locks.pinned_activities
    selected = _ids(day)
    schedules = {request.day: selected}
    candidates = {city: list(places) for city, places in state.get("candidate_activities", {}).items()}
    title = f"Day {request.day}"
    flexible_stop = None

    if request.action == "free":
        if any(pins.get(stop.activity_name) == request.day for stop in day.items if stop.kind == "activity"):
            raise PlanningError("Remove your must-visit pins for this day before making it a free day.", "manual_pin_conflict")
        selected.clear()
        summary = f"Kept {title.lower()} free."
    elif request.action == "add":
        city_places = candidates.setdefault(day.destination, [])
        existing_ids = {stop for current_day in days.values() for stop in _ids(current_day)}
        if request.activity_id:
            place = next((item for item in city_places if item.id == request.activity_id), None)
            if place is None or place.id in existing_ids:
                raise PlanningError("Choose an unscheduled place from this destination.", "manual_stop_unavailable")
        elif request.name:
            if any(place.name.casefold() == request.name.casefold() for place in city_places) or any(
                item.activity_name.casefold() == request.name.casefold()
                for current_day in days.values() for item in current_day.items
            ):
                raise PlanningError("That place is already in the trip or its saved alternatives.", "manual_duplicate")
            place = Activity(
                id=f"manual-{uuid4().hex}", name=request.name, destination=day.destination,
                duration_minutes=request.duration_minutes, opening_hour=0, closing_hour=24,
                opening_hours_known=False, cost_known=False, source="manual",
            )
            city_places.append(place)
        else:
            raise PlanningError("Choose an alternative or enter a place name.", "manual_stop_unavailable")
        selected.append(place.id)
        flexible_stop = place.id
        summary = f"Added {place.name} to {title.lower()}."
    else:
        stop = next((item for item in day.items if item.kind == "activity" and item.activity_id == request.activity_id), None)
        if stop is None:
            raise PlanningError("That stop is no longer on this day.", "manual_stop_unavailable")
        if request.action in {"move", "remove"} and pins.get(stop.activity_name) == request.day:
            raise PlanningError("Remove the must-visit pin before moving or removing this stop.", "manual_pin_conflict")

        index = selected.index(stop.activity_id)
        if request.action == "move":
            target = days.get(request.target_day)
            if target is None or target.kind == "travel" or target.destination != day.destination or target.day_number == request.day:
                raise PlanningError("Choose another day in the same destination.", "manual_day_unavailable")
            selected.remove(stop.activity_id)
            schedules[target.day_number] = [*_ids(target), stop.activity_id]
            flexible_stop = stop.activity_id
            summary = f"Moved {stop.activity_name} to day {target.day_number}."
        elif request.action == "remove":
            selected.remove(stop.activity_id)
            summary = f"Removed {stop.activity_name} from {title.lower()}."
        else:
            position = index + (-1 if request.action == "earlier" else 1)
            if not 0 <= position < len(selected):
                raise PlanningError("This stop is already at the edge of the day's schedule.", "manual_order_unavailable")
            selected[index], selected[position] = selected[position], selected[index]
            summary = f"Moved {stop.activity_name} {request.action} on {title.lower()}."

    for number, stops in schedules.items():
        if len(stops) > 12:
            raise PlanningError("A day can have up to 12 manually arranged stops.", "manual_day_full")
        if stops:
            locks.free_days = [value for value in locks.free_days if value != number]
        elif number not in locks.free_days:
            locks.free_days.append(number)

    updated: TripState = {
        **state,
        "candidate_activities": candidates,
        "edit_locks": locks,
        "edit_directive": EditDirective(entry="itinerary_architect", summary=summary),
        "assistant_reply": None,
        "iteration_count": MAX_REPLAN_ITERATIONS - 1,
        "replan_directives": [],
        "replan_attempts": [],
    }
    updated.update(itinerary_architect_node(updated, manual_days=schedules, flexible_stop=flexible_stop))
    updated.update(critic_replanner_node(updated))
    return updated
