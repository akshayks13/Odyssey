"""Compare and preview one transfer without changing the rest of the trip."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from agents.critic_replanner import critic_replanner_node
from agents.itinerary_architect import itinerary_architect_node, journey_hours
from agents.mobility_agent import leg_key, priced_leg
from algorithms.planning import TRAVEL_DAY_HOURS, plan_stays
from config import MAX_REPLAN_ITERATIONS
from llm import ModelBudget, model_budget
from models.errors import PlanningError
from models.schemas import BudgetLineItem, DisruptionType, EditDirective, EditLocks, RouteLeg, TransportMode
from orchestration.state import TripState
from tools import pmap
from tools.cache import ExpiringCache
from tools.mapbox_api import get_directions
from tools.travel_market import search_public_transport

Side = Literal["arrival", "departure"]
_options_cache = ExpiringCache(120)
LABELS = {"road": "road", "rail": "train", "air": "flight"}


class TransportPreview(BaseModel):
    action: Literal["transport"]
    revision: int = Field(ge=1)
    day: int = Field(ge=1, le=30)
    side: Side
    mode: TransportMode


def saved_transfer(state: TripState, day: int, side: Side) -> RouteLeg:
    itinerary = state.get("final_itinerary")
    route = state.get("route")
    entry = next((item for item in itinerary.days if item.day_number == day), None) if itinerary else None
    leg = (entry.travel_leg if side == "arrival" else entry.departure_leg) if entry else None
    if route is None or leg is None:
        raise PlanningError("This itinerary has no transfer at that point.", "transfer_missing")
    if leg.available and leg.duration_hours < 2 and leg.mode == TransportMode.ROAD:
        raise PlanningError("Comparisons are available for longer transfers, trains and flights.", "transfer_short")
    return leg if leg.date else leg.model_copy(update={"date": entry.date})


def _quotes(state: TripState, leg: RouteLeg, day: int) -> list[RouteLeg]:
    if any(event.type == DisruptionType.TRANSPORT and event.day in (None, day)
           and event.target.casefold() in {leg.origin.casefold(), leg.destination.casefold()}
           for event in state.get("disruptions", [])):
        return []
    travellers = state["trip_spec"].travellers
    cache_key = (leg.model_dump_json(), travellers)
    if (cached := _options_cache.get(cache_key)) is not None:
        return cached

    def lookup(mode: TransportMode):
        if mode == TransportMode.ROAD:
            args = {"origin": leg.origin, "destination": leg.destination}
            for endpoint in ("origin", "destination"):
                if point := getattr(leg, f"{endpoint}_coordinates"):
                    args[f"{endpoint}_coordinates"] = point.model_dump()
            quote = get_directions.invoke(args)
            available = quote.get("source") not in (None, "unavailable") and quote.get("duration_hours", 0) > 0
        else:
            quote = search_public_transport.invoke({
                "origin": leg.origin, "destination": leg.destination, "mode": mode.value, "date": leg.date or "",
            })
            available = bool(quote.get("available"))
        if not available:
            return None
        return priced_leg(leg.origin, leg.destination, quote, mode.value, travellers, vehicle="taxi").model_copy(update={
            "date": leg.date, "origin_coordinates": leg.origin_coordinates, "destination_coordinates": leg.destination_coordinates,
        })

    token = model_budget.set(ModelBudget(18, calls=4))
    try:
        alternatives = [option for option in pmap(lookup, [mode for mode in TransportMode if mode != leg.mode], workers=2)
                        if option is not None]
    finally:
        model_budget.reset(token)
    _options_cache[cache_key] = alternatives
    return alternatives


def compare_transport(state: TripState, day: int, side: Side) -> dict:
    current = saved_transfer(state, day, side)

    def row(leg: RouteLeg) -> dict:
        return {**leg.model_dump(mode="json"), "journey_hours": journey_hours(leg) if leg.available else None}

    return {"current": row(current), "alternatives": [row(leg) for leg in _quotes(state, current, day)]}


def preview_transport(state: TripState, request: TransportPreview) -> TripState:
    previous = saved_transfer(state, request.day, request.side)
    replacement = next((leg for leg in _quotes(state, previous, request.day) if leg.mode == request.mode), None)
    if replacement is None:
        raise PlanningError("No usable estimate for that option. Compare the transfer again.", "transport_option_unavailable")
    route = state["route"]
    legs = route.legs
    return_leg = route.return_leg
    if request.side == "arrival":
        match = next((index for index, leg in enumerate(legs)
                      if (leg.origin, leg.destination) == (previous.origin, previous.destination)), None)
        if match is None:
            raise PlanningError("This transfer is no longer in the route.", "transfer_missing")
        legs = list(legs)
        legs[match] = replacement
    else:
        return_leg = replacement
    all_legs = [*legs, *([return_leg] if return_leg else [])]
    updated_route = route.model_copy(update={
        "legs": legs, "return_leg": return_leg,
        "total_distance_km": round(sum(leg.distance_km for leg in all_legs), 1),
        "total_duration_hours": round(sum(leg.duration_hours for leg in all_legs), 2),
        "total_cost_inr": round(sum(leg.cost_inr for leg in all_legs), 2),
    })
    stays = state.get("stay_plan") or plan_stays(
        route.ordered_destinations, state["trip_spec"].duration_days,
        {leg.destination: leg.duration_hours for leg in route.legs},
        {city: len(activities) for city, activities in state.get("candidate_activities", {}).items()},
    )
    if request.side == "arrival":
        stays = [block.model_copy(update={"travel_day": replacement.duration_hours >= TRAVEL_DAY_HOURS})
                 if block.destination == replacement.destination else block for block in stays]

    locks = (state.get("edit_locks") or EditLocks()).model_copy(deep=True)
    locks.leg_modes[leg_key(previous.origin, previous.destination)] = request.mode
    updated: TripState = {
        **state, "route": updated_route, "stay_plan": stays, "edit_locks": locks,
        "edit_directive": EditDirective(entry="itinerary_architect",
                                      summary=f"Changed {previous.origin} → {previous.destination} to {LABELS[request.mode.value]}."),
        "assistant_reply": None, "iteration_count": MAX_REPLAN_ITERATIONS - 1,
        "replan_directives": [], "replan_attempts": [],
    }
    if budget := state.get("budget_breakdown"):
        local = max(0.0, budget.transport_inr - route.total_cost_inr)
        transport = round(updated_route.total_cost_inr + local, 2)
        total = round(budget.total_inr + transport - budget.transport_inr, 2)
        updated["budget_breakdown"] = budget.model_copy(update={
            "transport_inr": transport, "total_inr": total, "over_budget_by_inr": max(0, total - budget.ceiling_inr),
            "line_items": [item for item in budget.line_items if item.category.casefold() != "transport"]
            + [BudgetLineItem(category="transport", amount_inr=transport,
                              notes=f"Between cities ₹{updated_route.total_cost_inr:,.0f} + local ₹{local:,.0f}")],
            "unpriced_items": [item for item in budget.unpriced_items
                               if item != f"Transport from {previous.origin} to {previous.destination}"],
            "tradeoff_suggestions": [],
        })
    updated.update(itinerary_architect_node(updated, transfer_day=request.day))
    updated.update(critic_replanner_node(updated))
    return updated
