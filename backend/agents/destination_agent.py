"""Destination Discovery — pick which cities to keep and load their sights.

Role: explorer. Rank candidate cities for the parsed TripSpec; do not order
them on a map and do not book hotels.

Decides: which 1..N cities to keep (never a closed/weather-risky city; never
the origin/home city as a sightseeing stop). Checks drive times with
`get_directions` so the stops are not a day apart.

Computes: weighted cosine preference score per city; weather; attraction
list per selected city. Honours cities the user pinned or excluded.

Tools the model can call: `search_attractions`, `get_directions`. The code itself uses
`search_destinations` (LLM places for any region), weather for the trip dates,
and `score_preference_match`, because it always needs those.
"""
from __future__ import annotations

from algorithms.planning import activity_is_excluded, city_key
from llm import MODEL_UNAVAILABLE, agent_trace, get_llm, llm_decide
from models.errors import PlanningError
from models.schemas import Activity, Coordinates, Destination, DisruptionType, EditLocks, TripSpec
from orchestration.state import TripState
from tools import pmap
from tools.places import search_attractions, search_destinations
from tools.mapbox_api import geocode_location, get_directions, haversine_km
from tools.preference_scorer import score_preference_match
from tools.weather import trip_weather

_DEFAULT_SCORES = {
    "nature": 0.5,
    "adventure": 0.4,
    "food": 0.4,
    "nightlife": 0.2,
    "relaxation": 0.5,
    "culture": 0.4,
    "shopping": 0.3,
}


def _country_of(region: str) -> str:
    return region.rsplit(",", 1)[1].strip() if "," in region else region


def _within_a_days_drive(cities: list[Destination], max_daily_hours: float) -> list[Destination]:
    """Keep the best-ranked city and those a day's drive from it (about 50 km/h), so stops are not hours apart."""
    if not cities:
        return cities
    first = cities[0].coordinates
    return [c for c in cities if haversine_km(first.lat, first.lng, c.coordinates.lat, c.coordinates.lng) <= max_daily_hours * 50]


def _match_named(candidates: list[Destination], wanted: list[str]) -> list[Destination]:
    by_lower = {c.name.lower(): c for c in candidates}
    picked: list[Destination] = []
    for name in wanted:
        match = by_lower.get(name.lower())
        if match and match not in picked:
            picked.append(match)
    return picked


def _resolve_pinned(names: list[str], candidates: list[Destination], spec: TripSpec) -> list[Destination]:
    """Cities the user asked for: the discovered ones, or geocoded if discovery didn't list them."""
    by_lower = {c.name.lower(): c for c in candidates}
    out: list[Destination] = []
    for name in names:
        hit = by_lower.get(name.lower())
        if hit is None:
            geo = geocode_location.invoke({"place_name": f"{name}, {_country_of(spec.destination_region)}"})
            if geo["lat"] is None:
                continue
            hit = Destination(
                name=geo.get("name") or name.title(),
                region=spec.destination_region,
                coordinates=Coordinates(lat=geo["lat"], lng=geo["lng"]),
                description=f"Added at your request ({name.title()})",
                source=geo.get("source", ""),
            )
        if hit not in out:
            out.append(hit)
    return out


def _fixed_base_candidate(name: str, region: str) -> dict:
    query = region if name.casefold() == region.split(",")[0].strip().casefold() else f"{name}, {region}"
    geo = geocode_location.invoke({"place_name": query})
    if geo["lat"] is not None:
        return {
            **geo, "name": name, "description": "", "tags": [], "activity_scores": _DEFAULT_SCORES,
        }
    for row in search_destinations.invoke({"region": region}):
        if row["name"].split(",")[0].strip().casefold() == name.casefold():
            return {**row, "name": name}
    raise PlanningError(f"Couldn’t locate your required base in {name}. Check the place name and try again.", "fixed_base_unavailable")


def destination_agent_node(state: TripState) -> dict:
    spec = state["trip_spec"]
    prefs = spec.preferences.as_dict()
    disruptions = state.get("disruptions", [])
    locks: EditLocks = state.get("edit_locks") or EditLocks()
    sent_back = [d.reason for d in state.get("replan_directives", []) if d.target_agent == "destination_agent"]

    closed_or_risky_names = {
        d.target for d in disruptions if d.day is None and d.type in (DisruptionType.CLOSURE, DisruptionType.WEATHER)
    }
    origin = city_key(spec.origin_city)
    end = city_key(spec.end_city)
    avoid = [c for d in state.get("replan_directives", []) if d.target_agent == "destination_agent" for c in d.constraints.get("avoid", [])]
    excluded_names = {city_key(n) for n in [*locks.excluded_cities, *closed_or_risky_names]}
    fixed_base = spec.constraints.fixed_base
    if fixed_base:
        if city_key(fixed_base) in excluded_names:
            raise PlanningError(f"Your required base in {fixed_base} is unavailable for this trip. Change the base or review the disruption.", "fixed_base_unavailable")
        raw_destinations = [_fixed_base_candidate(fixed_base, spec.destination_region)]
    else:
        if origin:
            excluded_names.add(origin)
        excluded_names.update(city_key(n) for n in avoid if city_key(n) != end)
        raw_destinations = search_destinations.invoke({"region": spec.destination_region})
    if not raw_destinations:  # the model listed no places: stop, don't invent a one-city trip
        raise PlanningError(MODEL_UNAVAILABLE, "places_unavailable")

    def build_candidate(d: dict) -> Destination:
        score = score_preference_match.invoke({"preferences": prefs, "category_scores": d["activity_scores"]})["score"]
        weather = trip_weather(d["name"], spec.start_date or "", spec.duration_days)
        rainy_days = len(weather["rainy_dates"])
        disrupted = d["name"] in closed_or_risky_names
        return Destination(
            name=d["name"],
            region=spec.destination_region,
            coordinates=Coordinates(lat=d["lat"], lng=d["lng"]),
            preference_score=score * (0.15 if disrupted else 1.0),
            description=d["description"],
            tags=d["tags"],
            weather_summary=weather["summary"],
            source=d.get("source", ""),
            weather_risk=rainy_days >= max(1, round(0.4 * spec.duration_days)) or disrupted,
        )

    candidates = [c for c in pmap(build_candidate, raw_destinations, workers=8) if c is not None]
    candidates.sort(key=lambda d: d.preference_score, reverse=True)

    max_destinations = max(1, min(spec.constraints.max_destinations, max(1, spec.duration_days // 2)))
    viable = [c for c in candidates if city_key(c.name) not in excluded_names]
    named = [c for c in viable if c.name.lower() in spec.raw_input.lower()]
    # The place they asked for is always a stop. Discovery may call it "New Delhi", so match by containment
    # and take the best-ranked one.
    requested = spec.destination_region.split(",")[0].strip().lower()
    anchor = next((c for c in viable if requested and requested in c.name.lower()), None)
    if anchor and anchor not in named:
        named.insert(0, anchor)
    if named:
        max_destinations = max(max_destinations, min(len(named), spec.constraints.max_destinations))
    # Never keep more cities than there are days: the schedule can only cover one city per day, and a
    # city the schedule drops would still be routed to, priced, and drawn on the map.
    max_destinations = min(max_destinations, spec.duration_days)
    selected = (named or _within_a_days_drive(viable, spec.constraints.max_daily_travel_hours))[:max_destinations]
    llm_note = ""
    decision: dict = {}

    if fixed_base:
        llm_note = " Kept your required base."
    elif locks.pinned_cities:
        # The user chose the cities. Keep them; only replace one that has become unavailable.
        keep = [c for c in _resolve_pinned(locks.pinned_cities, candidates, spec) if city_key(c.name) not in excluded_names]
        selected = (keep + [c for c in viable if c not in keep])[:min(len(locks.pinned_cities), spec.duration_days, 5)] or selected
        llm_note = " Kept your chosen cities."
    else:
        decision = llm_decide(
            get_llm(),
            tools=[search_attractions, get_directions],
            system=(
                "You are Odyssey's Destination Discovery agent — the explorer, not the scheduler. "
                "ROLE: pick which cities to keep as overnight/sightseeing stops. "
                "YOU DECIDE: a short list of city names from the heuristic ranking. "
                "YOU MUST NOT: invent a day plan, pick hotels, or choose travel order (Mobility does A*). "
                "Prefer cities the user named. Never pick a disrupted city. "
                "Never pick two names for the same city or neighbourhood (Fort Kochi and Kochi are one place). "
                "origin/home city is how they arrive — not a sightseeing stop. "
                "Use get_directions to check drive times: stops should be close enough that travel does not "
                "eat the trip, and each stop needs enough sights for the days it will get. "
                "Each candidate has the weather for the trip dates: avoid a stop that is mostly rain "
                "if a comparable one is dry. "
                "Call search_attractions on a shortlisted city to see whether it has enough to fill its days. "
                "Then reply ONLY with JSON: {\"selected\": [\"City\", ...], \"reasoning\": \"...\"}."
            ),
            user=(
                f"Region: {spec.destination_region}. Duration: {spec.duration_days} days. "
                f"Max destinations: {max_destinations}. Max travel per day: {spec.constraints.max_daily_travel_hours}h. "
                f"Preferences: {prefs}. Disrupted (avoid): {sorted(closed_or_risky_names)}. "
                + (f"The reviewer sent this back because: {'; '.join(sent_back)}. " if sent_back else "")
                + f"Heuristic ranking: {[{'name': d.name, 'score': d.preference_score, 'weather': d.weather_summary} for d in candidates[:8]]}."
            ),
        )
        wanted = decision.get("selected")
        if isinstance(wanted, list) and all(isinstance(name, str) for name in wanted):
            wanted = [name for name in wanted if city_key(name) not in excluded_names]
            picked = _match_named(viable, wanted)
            picked = (named + [p for p in picked if p not in named])[:max_destinations]  # never drop what they named
            if picked:
                selected = picked
                llm_note = f" LLM selected {', '.join(d.name for d in selected)}"
                if isinstance(decision.get("reasoning"), str):
                    llm_note += f" ({decision['reasoning'][:180]})"

    if end and all(city_key(city.name) != end for city in selected):
        terminal = next((city for city in viable if city_key(city.name) == end), None)
        if terminal is None and not fixed_base and end not in excluded_names:
            resolved = _resolve_pinned([spec.end_city], [], spec)
            if resolved:
                terminal = resolved[0].model_copy(update={"name": spec.end_city})
        if terminal is None:
            raise PlanningError(f"Couldn’t use {spec.end_city} as the final stop. Check the destination and try again.", "end_city_unavailable")
        selected = [*selected[:max_destinations - 1], terminal]

    if not selected:
        raise PlanningError("No other usable stop was found. Try changing the destination or choosing a different disruption.", "no_viable_destinations")

    raw_acts = pmap(
        lambda dest: search_attractions.invoke(
            {"destination": dest.name, "category": None, "lat": dest.coordinates.lat, "lng": dest.coordinates.lng,
             "interests": spec.interests}
        ),
        selected,
        workers=4,
    )

    activities_by_dest: dict[str, list[Activity]] = {}
    for dest, acts_raw in zip(selected, raw_acts):
        acts: list[Activity] = []
        for a in acts_raw or []:
            if a.get("name") in closed_or_risky_names or a.get("id") in closed_or_risky_names:
                continue
            if dest.name in closed_or_risky_names or activity_is_excluded(a["name"], locks):
                continue
            category_score = score_preference_match.invoke(
                {"preferences": prefs, "category_scores": {a["category"]: 1.0}}
            )
            coords = a.get("coordinates")
            acts.append(
                Activity(
                    id=a["id"],
                    name=a["name"],
                    destination=dest.name,
                    category=a["category"],
                    duration_minutes=a["duration_minutes"],
                    cost_inr=a["cost_inr"],
                    rating=a["rating"],
                    opening_hour=a["opening_hour"],
                    closing_hour=a["closing_hour"],
                    preference_score=category_score["score"] if a["category"] in prefs else 0.5,
                    cost_known=a.get("cost_known", True),
                    opening_hours_known=a.get("opening_hours_known", True),
                    coordinates=Coordinates.model_validate(coords) if coords else None,
                    matches_interests=a.get("matches_interests", []),
                    is_closed=False,
                    source=str(a.get("source") or ""),
                )
            )
        activities_by_dest[dest.name] = acts

    seen: set[tuple] = set()
    for name, acts in activities_by_dest.items():
        unique = []
        for activity in acts:
            point = activity.coordinates
            key = (activity.name.strip().casefold(), round(point.lat, 3), round(point.lng, 3)) if point else (activity.name.casefold(), name)
            if key not in seen:
                seen.add(key)
                unique.append(activity)
        activities_by_dest[name] = unique

    names = ", ".join(d.name for d in selected)
    disrupted_note = f" (demoted {len(closed_or_risky_names)} disrupted option(s))" if closed_or_risky_names else ""
    message = (
        f"Destination Agent: ranked {len(candidates)} candidates, selected [{names}] "
        f"by preference match{disrupted_note}.{llm_note}"
    )

    return {
        "candidate_destinations": candidates,
        "selected_destinations": selected,
        "candidate_activities": activities_by_dest,
        "excluded_activity_ids": [],
        "agent_meta": agent_trace(decision, algorithms=["weighted cosine preference scoring"]),
        "agent_messages": [message],
    }
