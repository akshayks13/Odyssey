"""Edit Router — reads a change request for an existing plan and picks the agent to re-run from.

Role: front door for changes. The Critic only reacts to problems it can detect (over budget,
overlaps, a closure); "make day 2 lighter" breaks no rule, so it needs its own agent. The
router inspects the plan with tools, records what the user asked for as `EditLocks` (which every
specialist reads, so later replans keep the edit), and re-enters the graph at `route_to`.
The Critic then validates the result as usual.

Decides (LLM): what changed, whether it is only a question, and which agent to re-run.

Computes: checks names against the real plan, applies the change to the spec and locks, and
enforces one rule: the entry point may not be later than the earliest agent whose inputs
changed. Re-running more is fine; skipping an agent whose inputs moved would leave stale data.

Needs a language model; without one it leaves the plan alone and says so.
Tools: `get_plan_day`, `find_in_plan`, `list_alternative_cities`, `geocode_location`.
"""
from __future__ import annotations

import json
import math
from datetime import date

from langchain_core.tools import tool

from algorithms.planning import PACE_CAPS, activity_is_excluded, city_key
from llm import agent_trace, get_llm, llm_decide
from models.errors import PlanningError
from models.schemas import Disruption, DisruptionType, EditDirective, EditLocks, TripConstraints, TripSpec
from orchestration.state import TripState
from tools.mapbox_api import geocode_location

# Earliest agent first. Re-running from an earlier one is always safe.
ENTRY_ORDER = ["destination_agent", "mobility_agent", "budget_agent", "itinerary_architect", "critic_replanner"]

SYSTEM_PROMPT = """You are Odyssey's Edit Router. A traveller already has a plan and wants to change it. Read their message, look at the plan (CONTEXT and tools), and decide what changed and which agent should re-run. You never build or rewrite the plan.

Choose route_to = the EARLIEST agent whose inputs the change touches:
- destination_agent: which cities/sights are offered; interest weights (nature, food...); adding/removing a city; the arrival city, final stop, or region.
- mobility_agent: how they travel (road/rail/air) and what it costs; number of travellers; trip start date; whether to return to the origin.
- budget_agent: hotels, trip length, budget.
- itinerary_architect: the day-by-day schedule: pace, a packed day, free days, a later start, skipping a sight, moving a sight to another day.
- critic_replanner: a real-world event (road closed, strike, storm) hit the plan.
- answer: only a question, or the request is unclear.

Reply ONLY with JSON:
{"intent": "modify" | "answer", "route_to": "<agent or answer>", "summary": "one short sentence",
 "reply": "for intent=answer: the answer from the plan, or ONE clarifying question",
 "spec_patch": {"duration_days": int, "budget_inr": number, "travellers": int, "start_date": "YYYY-MM-DD", "origin_city": str,
                "end_city": str, "return_to_origin": bool,
                "destination_region": str, "pace": "relaxed|moderate|packed", "preferences": {"nature|adventure|food|nightlife|relaxation|culture|shopping": 0..1}},
 "add_cities": [str], "remove_cities": [str],
 "lock_updates": {"preferred_mode": "road|rail|air", "hotel_prefs": {"<city lowercase or *>": "cheapest|best|<hotel name>"},
                  "excluded_activities": [str], "pinned_activities": {"<activity name>": day_number},
                  "free_days": [int], "light_days": [int], "pace": "relaxed|moderate|packed", "day_start_hour": number},
 "disruptions": [{"type": "weather|closure|transport|budget_cut", "target": "<city>", "description": str, "new_budget_inr": number}]}

Include only what the user changed; leave everything else out. Use end_city to finish in a named city away from the origin. Set return_to_origin to true to return home and clear the previous final stop. Use names exactly as in CONTEXT or tool results (call find_in_plan / get_plan_day if unsure). To add a place not in the plan, check it exists with geocode_location. preferences are the new absolute weights (0-1). A disruption is a real-world event on a whole city; something they just don't want to do is a lock. Today's date is """


def _selected_names(state: TripState) -> list[str]:
    return [d.name for d in state.get("selected_destinations", [])]


def _all_activity_names(state: TripState) -> list[str]:
    return [a.name for acts in (state.get("candidate_activities") or {}).values() for a in acts]


def _norm(text: str) -> str:
    return " ".join("".join(ch if ch.isalnum() else " " for ch in text.lower()).split())


def _match(name: str, options: list[str]) -> str | None:
    """`name` as one of `options`: exact, then containment either way."""
    n = _norm(name)
    if not n:
        return None
    for o in options:
        if _norm(o) == n:
            return o
    for o in options:
        if n in _norm(o) or _norm(o) in n:
            return o
    return None


def _context(state: TripState) -> dict:
    spec: TripSpec = state["trip_spec"]
    itinerary = state.get("final_itinerary") or state.get("draft_itinerary")
    budget = state.get("budget_breakdown")
    route = state.get("route")
    return {
        "trip": {
            "region": spec.destination_region,
            "origin": spec.origin_city,
            "end_city": spec.end_city,
            "return_to_origin": spec.return_to_origin and not spec.end_city,
            "days": spec.duration_days,
            "travellers": spec.travellers,
            "budget_inr": spec.budget_inr,
            "start_date": spec.start_date,
            "pace": spec.constraints.pace,
            "preferences": spec.preferences.as_dict(),
        },
        "cities": _selected_names(state),
        "route": [f"{l.origin}->{l.destination} {l.mode.value} {l.duration_hours:.1f}h ₹{l.cost_inr:.0f}" for l in (route.legs if route else [])],
        "budget": (
            {
                "total": budget.total_inr,
                "ceiling": budget.ceiling_inr,
                "hotels": budget.hotels_inr,
                "food": budget.food_inr,
                "activities": budget.activities_inr,
                "transport": budget.transport_inr,
                "hotel_picks": [f"{h.destination}: {h.name} ₹{h.price_per_night_inr:.0f}/night" for h in budget.selected_hotels],
            }
            if budget
            else None
        ),
        "days": [
            {
                "day": d.day_number,
                "date": d.date,
                "city": d.destination,
                "kind": d.kind,
                "activities": [i.activity_name for i in d.items if i.kind == "activity"],
                "hotel": d.overnight_hotel.name if d.overnight_hotel else None,
            }
            for d in (itinerary.days if itinerary else [])
        ],
        "active_instructions": (state.get("edit_locks") or EditLocks()).describe(),
    }


def _make_tools(state: TripState) -> list:
    """Read-only tools over this plan, so the model can check names and days instead of guessing."""
    itinerary = state.get("final_itinerary") or state.get("draft_itinerary")
    budget = state.get("budget_breakdown")
    selected = _selected_names(state)

    @tool(parse_docstring=True)
    def get_plan_day(day_number: int) -> dict:
        """Get what is planned on one day of the current itinerary.

        Args:
            day_number: 1-based day number.

        Returns:
            dict with city, date, kind, scheduled items with times, and the overnight hotel.
        """
        day = next((d for d in (itinerary.days if itinerary else []) if d.day_number == day_number), None)
        if day is None:
            return {"found": False, "days_in_plan": len(itinerary.days) if itinerary else 0}
        return {
            "found": True,
            "city": day.destination,
            "date": day.date,
            "kind": day.kind,
            "items": [f"{i.activity_name} {i.start_hour:.1f}-{i.end_hour:.1f}" for i in day.items],
            "hotel": day.overnight_hotel.name if day.overnight_hotel else None,
        }

    @tool(parse_docstring=True)
    def find_in_plan(query: str) -> dict:
        """Find cities, activities and hotels in the current plan whose name contains the query.

        Args:
            query: Part of a city, sight or hotel name, e.g. "museum".

        Returns:
            dict with matching cities, activities (with their day, if scheduled) and hotels.
        """
        q = _norm(query)
        scheduled = {i.activity_name: d.day_number for d in (itinerary.days if itinerary else []) for i in d.items if i.kind == "activity"}
        return {
            "cities": [c for c in selected if q in _norm(c)],
            "activities": [{"name": n, "day": scheduled.get(n)} for n in _all_activity_names(state) if q in _norm(n)][:10],
            "hotels": [h.name for h in (budget.selected_hotels if budget else []) if q in _norm(h.name)],
        }

    @tool(parse_docstring=True)
    def list_alternative_cities() -> dict:
        """List other places in the region that are not in the plan yet, best match first.

        Returns:
            dict with a list of city names.
        """
        return {"cities": [d.name for d in state.get("candidate_destinations", []) if d.name not in selected][:8]}

    return [get_plan_day, find_in_plan, list_alternative_cities, geocode_location]


def _num(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _directive_from_json(data: dict) -> EditDirective | None:
    if data.get("intent") not in ("modify", "answer"):
        return None
    raw = data.get("lock_updates") or {}
    if not isinstance(raw, dict):
        return None

    def mapping(value):
        return value if isinstance(value, dict) else {}

    def rows(value):
        return value if isinstance(value, list) else []

    def strings(value):
        return [v.strip()[:160] for v in rows(value)[:30] if isinstance(v, str) and v.strip()]

    if any(key in raw and raw[key] is not None and not isinstance(raw[key], list)
           for key in ("free_days", "light_days", "excluded_activities")):
        return None
    start = _num(raw.get("day_start_hour"))
    locks = EditLocks(
        preferred_mode=raw.get("preferred_mode") if raw.get("preferred_mode") in ("road", "rail", "air") else None,
        hotel_prefs={key.lower(): value for key, value in mapping(raw.get("hotel_prefs")).items() if isinstance(value, str) and value},
        excluded_activities=strings(raw.get("excluded_activities")),
        pinned_activities={key: int(n) for key, value in mapping(raw.get("pinned_activities")).items() if (n := _num(value)) is not None},
        free_days=[int(n) for value in rows(raw.get("free_days")) if (n := _num(value)) is not None],
        light_days=[int(n) for value in rows(raw.get("light_days")) if (n := _num(value)) is not None],
        pace=raw.get("pace") if isinstance(raw.get("pace"), str) and raw["pace"] in PACE_CAPS else None,
        day_start_hour=start if start is not None and 6 <= start <= 20 else None,
    )
    disruptions = []
    for row in rows(data.get("disruptions"))[:10]:
        if not isinstance(row, dict):
            continue
        try:
            day = _num(row.get("day"))
            disruptions.append(Disruption(
                type=DisruptionType(row.get("type")), target=str(row.get("target") or "trip")[:160],
                description=str(row.get("description") or "Reported by traveller")[:500],
                day=int(day) if day is not None else None, new_budget_inr=_num(row.get("new_budget_inr")),
            ))
        except (ValueError, TypeError):
            continue
    return EditDirective(
        intent=data["intent"],
        summary=data["summary"][:200] if isinstance(data.get("summary"), str) else "",
        reply=data["reply"][:1500] if isinstance(data.get("reply"), str) else None,
        spec_patch=mapping(data.get("spec_patch")),
        add_cities=strings(data.get("add_cities")),
        remove_cities=strings(data.get("remove_cities")),
        disruptions=disruptions,
        lock_updates=locks,
        entry=data["route_to"] if isinstance(data.get("route_to"), str) else "",
    )


def _sanitize(d: EditDirective, state: TripState) -> tuple[EditDirective, list[str]]:
    """Drop names that aren't in the plan. Returns the directive and the names it couldn't find."""
    spec: TripSpec = state["trip_spec"]
    selected, activities = _selected_names(state), _all_activity_names(state)
    missing: list[str] = []
    lu = d.lock_updates

    def real(names: list[str], options: list[str]) -> list[str]:
        out = []
        for n in names:
            hit = _match(n, options)
            (out if hit else missing).append(hit or n)
        return list(dict.fromkeys(out))

    d.remove_cities = real(d.remove_cities, selected)
    candidates = [place.name for place in state.get("candidate_destinations", [])]
    additions = []
    for city in dict.fromkeys(d.add_cities):
        if _match(city, selected):
            continue
        match = _match(city, candidates)
        if match:
            additions.append(match)
            continue
        geo = geocode_location.invoke({"place_name": f"{city}, {spec.destination_region}"})
        if geo.get("lat") is not None:
            additions.append(city)
        else:
            missing.append(city)
    d.add_cities = list(dict.fromkeys(additions))
    lu.excluded_activities = real(lu.excluded_activities, activities)

    requested_days = _num(d.spec_patch.get("duration_days"))
    horizon = int(requested_days) if requested_days is not None and 1 <= requested_days <= 30 else spec.duration_days
    pins = {}
    for name, day in lu.pinned_activities.items():
        match = _match(name, activities)
        if not match or not 1 <= day <= horizon:
            missing.append(f"{name} on day {day}")
        else:
            pins[match] = day
    lu.pinned_activities = pins
    lu.free_days = sorted({x for x in lu.free_days if 1 <= x <= horizon})
    lu.light_days = sorted({x for x in lu.light_days if 1 <= x <= horizon})

    prefs = {}
    for key, value in lu.hotel_prefs.items():
        city = "*" if key in {"*", "all", "everywhere"} else _match(key, selected)
        if city and value not in {"cheapest", "best"}:
            known = [hotel.name for hotel in state.get("accommodation_options", []) if city == "*" or hotel.destination == city]
            if city == "*" or not _match(value, known):
                missing.append(value)
                continue
        if city:
            prefs[city.lower()] = value
        else:
            missing.append(key)
    lu.hotel_prefs = prefs

    kept = []
    for x in d.disruptions:
        target = _match(x.target, selected)
        if target is None and x.type == DisruptionType.CLOSURE:
            target = _match(x.target, activities)
        if x.type == DisruptionType.BUDGET_CUT and x.new_budget_inr and x.new_budget_inr < spec.budget_inr:
            kept.append(x)
        elif target and (x.day is None or 1 <= x.day <= horizon):
            kept.append(x.model_copy(update={"target": target}))
        else:
            missing.append(x.target)
    d.disruptions = kept

    patch, clean = d.spec_patch, {}
    if (n := _num(patch.get("duration_days"))) and 1 <= int(n) <= 30:
        clean["duration_days"] = int(n)
    if (n := _num(patch.get("budget_inr"))) and 0 < n <= 100_000_000:
        clean["budget_inr"] = float(n)
    if (n := _num(patch.get("travellers"))) and 1 <= n <= 80:
        clean["travellers"] = int(n)
    try:
        if patch.get("start_date") and date.fromisoformat(str(patch["start_date"])) >= date.today():
            clean["start_date"] = str(patch["start_date"])
    except ValueError:
        pass
    for key in ("origin_city", "destination_region", "end_city"):
        if isinstance(patch.get(key), str) and patch[key].strip():
            clean[key] = patch[key].strip()[:160]
    if isinstance(patch.get("return_to_origin"), bool):
        clean["return_to_origin"] = patch["return_to_origin"]
    if "end_city" in clean:
        at_origin = city_key(clean["end_city"]) == city_key(clean.get("origin_city", spec.origin_city))
        if at_origin:
            del clean["end_city"]
        clean["return_to_origin"] = at_origin
    if isinstance(patch.get("pace"), str) and patch["pace"] in PACE_CAPS:
        lu.pace = lu.pace or patch["pace"]
    preferences = patch.get("preferences")
    weights = {key: round(min(1.0, max(0.0, number)), 2) for key, value in preferences.items()
               if key in spec.preferences.as_dict() and (number := _num(value)) is not None} if isinstance(preferences, dict) else {}
    if weights:
        clean["preferences"] = weights
    d.spec_patch = clean
    d.summary = d.summary or "Updated your plan."
    return d, list(dict.fromkeys(missing))


def _merge_locks(old: EditLocks, new: EditLocks) -> EditLocks:
    merged = old.model_copy(deep=True)
    for field in ("preferred_mode", "pace", "day_start_hour"):
        if getattr(new, field) is not None:
            setattr(merged, field, getattr(new, field))
    if new.preferred_mode is not None:
        merged.leg_modes.clear()
    merged.excluded_activities = list(dict.fromkeys([*merged.excluded_activities, *new.excluded_activities]))
    merged.free_days = sorted({*merged.free_days, *new.free_days})
    merged.light_days = sorted({*merged.light_days, *new.light_days})
    merged.hotel_prefs = {**merged.hotel_prefs, **new.hotel_prefs}
    removed = {name.casefold() for name in new.excluded_activities}
    merged.pinned_activities = {
        **{name: day for name, day in merged.pinned_activities.items() if name.casefold() not in removed},
        **new.pinned_activities,
    }
    return merged


def _apply(d: EditDirective, state: TripState) -> tuple[TripSpec, EditLocks, list[Disruption], int]:
    """Apply the change to the spec and locks. Also returns the earliest agent (index in ENTRY_ORDER)
    whose inputs changed, or -1 if nothing did."""
    spec: TripSpec = state["trip_spec"].model_copy(deep=True)
    locks = _merge_locks(state.get("edit_locks") or EditLocks(), d.lock_updates)
    selected = _selected_names(state)
    levels: list[int] = []
    patch, lu = d.spec_patch, d.lock_updates
    if d.unpin_activity:
        locks.pinned_activities.pop(d.unpin_activity, None)
        levels.append(3)

    if "destination_region" in patch:
        new_region = patch["destination_region"]
        if spec.destination_region.casefold() != new_region.casefold():
            spec.end_city = None
            if spec.constraints.fixed_base:
                spec.constraints.fixed_base = None
                spec.constraints.max_destinations = TripConstraints().max_destinations
        spec.destination_region = new_region
        locks = _merge_locks(EditLocks(
            preferred_mode=locks.preferred_mode, pace=locks.pace, day_start_hour=locks.day_start_hour,
        ), lu)
        levels.append(0)
    if "origin_city" in patch and patch["origin_city"] != spec.origin_city:
        spec.origin_city = patch["origin_city"]
        levels.append(0)
    if patch.get("return_to_origin") is True and spec.end_city:
        spec.end_city = None
        levels.append(1)
    if "end_city" in patch and patch["end_city"] != spec.end_city:
        spec.end_city = patch["end_city"]
        if not locks.pinned_cities and "destination_region" not in patch:
            locks.pinned_cities = list(selected)
        levels.append(0)
    if "preferences" in patch:
        spec.preferences = spec.preferences.model_copy(update=patch["preferences"])
        if not locks.pinned_cities:
            locks.pinned_cities = list(selected)  # a tweak to tastes should not swap out the cities
        levels.append(0)
    # A longer trip needs more sights to fill it (and may take another city), a shorter one fewer, so the
    # length goes all the way back to Destination. Budget and group size do not change what there is to see.
    for field, level in (("duration_days", 0), ("budget_inr", 2), ("travellers", 1), ("start_date", 0), ("return_to_origin", 1)):
        if field in patch and patch[field] != getattr(spec, field):
            setattr(spec, field, patch[field])
            if field == "start_date" and not locks.pinned_cities and "destination_region" not in patch:
                locks.pinned_cities = list(selected)
            levels.append(level)
    spec.needs_clarification = [n for n in spec.needs_clarification if not any(n.startswith(k) and f in patch for k, f in (("duration", "duration_days"), ("budget", "budget_inr"), ("travellers", "travellers"), ("start_date", "start_date")))]

    if d.add_cities or d.remove_cities:
        pinned = [c for c in (locks.pinned_cities or selected) if c not in d.remove_cities]
        pinned += [c for c in d.add_cities if c.lower() not in {p.lower() for p in pinned}]
        if len(pinned) > min(spec.duration_days, 5):
            raise PlanningError("There are more requested stops than this trip can cover. Remove a stop or add a day first.", "too_many_stops")
        locks.pinned_cities = pinned
        locks.excluded_cities = [c for c in dict.fromkeys([*locks.excluded_cities, *d.remove_cities]) if c.lower() not in {a.lower() for a in d.add_cities}]
        spec.constraints.fixed_base = None
        spec.constraints.max_destinations = max(spec.constraints.max_destinations, len(pinned))
        levels.append(0)

    if lu.preferred_mode:
        levels.append(1)
    if lu.hotel_prefs:
        levels.append(2)
    if lu.excluded_activities or lu.pinned_activities or lu.free_days or lu.light_days or lu.pace or lu.day_start_hour is not None:
        levels.append(3)
    if "pace" in patch:
        spec.constraints = spec.constraints.model_copy(update={"pace": patch["pace"]})

    locks.free_days = [day for day in locks.free_days if day <= spec.duration_days]
    locks.light_days = [day for day in locks.light_days if day <= spec.duration_days and day not in locks.free_days]
    locks.pinned_activities = {name: day for name, day in locks.pinned_activities.items() if day <= spec.duration_days}
    if "destination_region" in patch:
        spec.raw_input = spec.destination_region

    disruptions = [] if "destination_region" in patch else list(state.get("disruptions", []))
    for disruption in d.disruptions:
        if disruption.type == DisruptionType.BUDGET_CUT:
            spec.budget_inr = min(spec.budget_inr, disruption.new_budget_inr)
            spec.needs_clarification = [item for item in spec.needs_clarification if item != "budget"]
            levels.append(2)
        else:
            disruptions.append(disruption)
            levels.append(4)
    return spec, locks, disruptions, (min(levels) if levels else -1)


def stop_edit(state: TripState, day: int, activity_id: str, replace_id: str | None, unpin: bool = False) -> EditDirective:
    itinerary = state.get("final_itinerary")
    selected_day = next((d for d in itinerary.days if d.day_number == day), None) if itinerary else None
    if selected_day is None or selected_day.kind != "sightseeing":
        raise PlanningError("Choose a sightseeing day for this stop.", "stop_day_unavailable")
    current = {item.activity_id: item for item in selected_day.items if item.kind == "activity"}
    locks = state.get("edit_locks") or EditLocks()
    if replace_id:
        previous = current.get(replace_id)
        scheduled_ids = {item.activity_id for d in itinerary.days for item in d.items if item.kind == "activity"}
        activity = next((item for item in state.get("candidate_activities", {}).get(selected_day.destination, [])
                         if item.id == activity_id and not item.is_closed and not activity_is_excluded(item.name, locks)
                         and item.id not in (state.get("excluded_activity_ids") or [])), None)
        if previous is None or activity is None or activity_id in scheduled_ids:
            raise PlanningError("That swap is unavailable in the current itinerary.", "stop_unavailable")
        name = activity.name
        summary = f"Replaced {previous.activity_name} with {name} on day {day}."
        unpin_name = previous.activity_name
    else:
        if activity_id not in current:
            raise PlanningError("That stop is unavailable on this day.", "stop_unavailable")
        name = current[activity_id].activity_name
        summary = f"Unpinned {name} on day {day}." if unpin else f"Marked {name} as a must-visit on day {day}."
        unpin_name = name if unpin else None
    keep = {item.activity_name: existing_day.day_number for existing_day in itinerary.days
            for item in existing_day.items if item.kind == "activity" and item.activity_id != replace_id}
    return EditDirective(intent="modify", entry="itinerary_architect", summary=summary,
                         lock_updates=EditLocks(pinned_activities={} if unpin else {name: day}),
                         unpin_activity=unpin_name, swap_out_id=replace_id, keep_activities=keep)


def edit_router_node(state: TripState) -> dict:
    message = (state.get("edit_request") or "").strip()[:2000]
    prepared = state.get("edit_directive") if not message else None
    if (not message and prepared is None) or state.get("trip_spec") is None:
        return {"edit_request": None, "assistant_reply": "There's no plan yet to edit — describe a trip first."}

    def answer(directive: EditDirective, note: str) -> dict:
        directive.intent, directive.entry = "answer", "answer"
        return {"edit_request": None, "edit_directive": directive, "assistant_reply": directive.reply, "agent_messages": [f"Edit Router: {note}"]}

    llm = get_llm() if prepared is None else None
    decision = (
        llm_decide(llm, tools=_make_tools(state), system=SYSTEM_PROMPT + date.today().isoformat() + ".",
                   user=f"CONTEXT: {json.dumps(_context(state), default=str, separators=(',', ':'))}\n\nUSER MESSAGE: {message}", max_rounds=5)
        if llm
        else {}
    )
    directive = prepared or (_directive_from_json(decision) if decision else None)
    if directive is None:
        return answer(
            EditDirective(reply="I couldn't reach the language model to understand that change, so your plan is unchanged. Please try again in a moment."),
            "language model unavailable — plan unchanged.",
        )

    if directive.intent == "answer":
        directive.reply = directive.reply or "Tell me what you'd like to change."
        return answer(directive, "answered without changing the plan.")

    directive, missing = _sanitize(directive, state) if prepared is None else (directive, [])
    spec, locks, disruptions, floor = _apply(directive, state)
    if floor < 0:
        found = f" I couldn't find {', '.join(missing)} in your plan." if missing else ""
        directive.reply = f"Nothing needed to change.{found}"
        return answer(directive, f"no effective change.{found}")

    chosen = ENTRY_ORDER.index(directive.entry) if directive.entry in ENTRY_ORDER else floor
    entry = ENTRY_ORDER[min(chosen, floor)]  # never later than the earliest agent whose inputs changed
    directive.entry = entry
    found = f" (couldn't find {', '.join(missing)})" if missing else ""
    return {
        "trip_spec": spec,
        "edit_locks": locks,
        "edit_directive": directive,
        "disruptions": disruptions,
        "iteration_count": 0,
        "replan_directives": [],
        "replan_attempts": [],
        "final_itinerary": None,
        "edit_request": None,
        "assistant_reply": f"Couldn’t apply these parts of the request: {', '.join(missing)}." if missing else None,
        "agent_meta": agent_trace(decision, note=f"re-running from {entry.replace('_', ' ')}"),
        "agent_messages": [f"Edit Router: {directive.summary}{found} → re-running from {entry.replace('_', ' ')}."],
    }
