"""Public result and event shapes for the Odyssey frontend."""

from __future__ import annotations

import asyncio
import time

from algorithms.planning import activity_is_excluded
from services.job_store import read_events


def _assumptions(spec) -> list[str]:
    if not spec:
        return []
    values = {
        "duration": f"trip length: {spec.duration_days} days",
        "travellers": f"travellers: {spec.travellers}",
        "budget": f"budget: ₹{spec.budget_inr:,.0f}",
        "start_date": f"start date: {spec.start_date}",
    }
    return [values[name] for name in spec.needs_clarification if name in values]


def serialize_final_state(values: dict) -> dict:
    itinerary = values.get("final_itinerary")
    budget = values.get("budget_breakdown")
    route = values.get("route")
    validation = values.get("validation_report")
    spec = values.get("trip_spec")
    directive = values.get("edit_directive")
    def dump(model):
        return model.model_dump(mode="json") if model else None

    scheduled = {item.activity_id for day in itinerary.days for item in day.items} if itinerary else set()
    covered = {label for day in itinerary.days for item in day.items for label in item.matches_interests} if itinerary else set()
    locks = values.get("edit_locks")
    excluded_ids = set(values.get("excluded_activity_ids") or [])
    alternates = [dump(activity) for activities in values.get("candidate_activities", {}).values()
                  for activity in activities if activity.id not in scheduled and not activity.is_closed
                  and not activity_is_excluded(activity.name, locks)
                  and activity.id not in excluded_ids]
    return {
        "itinerary": dump(itinerary),
        "budget": dump(budget),
        "route": dump(route),
        "valid": validation.valid if validation else None,
        "issues": [dump(issue) for issue in validation.issues] if validation else [],
        "score": itinerary.optimization_score if itinerary else None,
        "iteration_count": values.get("iteration_count", 0),
        "selected_destinations": [dump(d) for d in values.get("selected_destinations", [])],
        "accommodation_options": [dump(h) for h in values.get("accommodation_options", [])],
        "alternative_activities": alternates,
        "pinned_activities": locks.pinned_activities if locks else {},
        "unscheduled_interests": [label for label in spec.interests if label not in covered] if spec and itinerary else [],
        "trip": {"duration_days": spec.duration_days, "start_date": spec.start_date, "travellers": spec.travellers} if spec else None,
        "assumptions": _assumptions(spec),
        "reply": values.get("assistant_reply"),
        "summary": directive.summary if directive and directive.intent == "modify" else None,
        "reran_from": directive.entry if directive and directive.intent == "modify" else None,
    }


async def stream_events(job_id: str, after: int):
    heartbeat = time.monotonic() + 10
    while True:
        events, finished = await asyncio.to_thread(read_events, job_id, after)
        for after, payload in events:
            yield f"id: {after}\ndata: {payload}\n\n"
        if finished:
            return
        if time.monotonic() >= heartbeat:
            yield ": keepalive\n\n"
            heartbeat = time.monotonic() + 10
        if len(events) < 100:
            await asyncio.sleep(0.25)
