"""Model-generated destination and attraction suggestions with geographic checks."""
from __future__ import annotations

import hashlib
import math

from langchain_core.tools import tool
from pydantic import ValidationError

from llm import estimate_source, get_llm, llm_decide, llm_json
from models.schemas import Coordinates
from tools import pmap
from tools.cache import ExpiringCache
from tools.mapbox_api import geocode_location, haversine_km

_DEFAULT_SCORES = {
    "nature": 0.5,
    "adventure": 0.4,
    "food": 0.4,
    "nightlife": 0.2,
    "relaxation": 0.5,
    "culture": 0.4,
    "shopping": 0.3,
}
_CATEGORIES = set(_DEFAULT_SCORES) | {"general"}
_attraction_cache = ExpiringCache(12 * 3600)


def _number(value, low: float, high: float) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and low <= number <= high else None


def _point(lat, lng) -> Coordinates | None:
    try:
        return Coordinates(lat=lat, lng=lng)
    except ValidationError:
        return None


def _activity_from_llm(row: dict, destination: str, fallback_lat: float | None, fallback_lng: float | None, source: str = "model") -> dict | None:
    name = str(row.get("name") or "").strip()[:160]
    if not name:
        return None
    category = str(row.get("category") or "general").lower().strip()
    point = _point(row.get("lat"), row.get("lng"))
    center = _point(fallback_lat, fallback_lng)
    if point and center and haversine_km(point.lat, point.lng, center.lat, center.lng) > 80:
        point = None
    if point is None:
        geo = geocode_location.invoke({"place_name": f"{name}, {destination}"})
        point = _point(geo.get("lat"), geo.get("lng"))
        if point and center and haversine_km(point.lat, point.lng, center.lat, center.lng) > 80:
            point = None
    duration = _number(row.get("duration_minutes"), 30, 360) or 120
    opening = _number(row.get("opening_hour"), 0, 23)
    closing = _number(row.get("closing_hour"), 1, 24)
    hours_known = opening is not None and closing is not None and closing > opening
    cost = _number(row.get("cost_inr"), 0, 1_000_000)
    place_key = f"{destination.casefold()}|{name.casefold()}"
    if point:
        place_key += f"|{round(point.lat, 4)}|{round(point.lng, 4)}"
    return {
        "id": "suggestion-" + hashlib.sha256(place_key.encode()).hexdigest()[:20],
        "name": name,
        "destination": destination,
        "category": category if category in _CATEGORIES else "general",
        "duration_minutes": int(duration),
        "cost_inr": cost if cost is not None else 0.0,
        "cost_known": cost is not None,
        "rating": _number(row.get("rating"), 1, 5) or 4.0,
        "opening_hour": int(opening) if hours_known else 9,
        "closing_hour": math.ceil(closing) if hours_known else 17,
        "opening_hours_known": hours_known,
        "preference_score": 0.5,
        "coordinates": point.model_dump() if point else None,
        "source": source,
    }


def _llm_attractions(destination: str, category: str | None, lat: float | None, lng: float | None, interests: tuple[str, ...] = ()) -> list[dict]:
    llm = get_llm()
    if llm is None:
        return []
    focus = f" Prefer the '{category}' theme." if category else ""
    decision = llm_decide(
        llm,
        tools=[],
        system=(
            "You list real visitor attractions for a travel itinerary. "
            "Reply ONLY with JSON: {\"attractions\":[{\"name\":str,\"category\":"
            "\"nature|adventure|culture|relaxation|food|shopping|nightlife\","
            "\"duration_minutes\":int,\"rating\":number,\"opening_hour\":int,"
            "\"closing_hour\":int,\"cost_inr\":int,\"lat\":number,\"lng\":number,\"matches_interests\":[str]}]}. "
            "When a listed place directly matches a requested experience, copy its exact label into matches_interests. "
            "cost_inr is the per-person estimated entry fee in INR. Use null for unknown price or opening hours; 0 means free."
        ),
        user=(
            f"City: {destination}.{focus} "
            "Return 6-10 real places to visit, including relevant tours, gardens, viewpoints, museums or historic sites. "
            + (f"Prioritize real places accessible from the city where travellers can do these specific things: {list(interests)}. " if interests else "")
            + "Place coordinates must be in or near the city. "
            "Do not list hotel chains, clinics, or fast-food."
        ),
        max_rounds=1,
    )
    out: list[dict] = []
    rows = decision.get("attractions")
    source = estimate_source(decision)
    for row in rows[:14] if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        act = _activity_from_llm(row, destination, lat, lng, source)
        if act:
            labels = row.get("matches_interests")
            labels = {label.strip().casefold() for label in labels if isinstance(label, str)} if isinstance(labels, list) else set()
            act["matches_interests"] = [
                label for label in interests
                if label.casefold() in labels or label.casefold() in act["name"].casefold()
            ]
            out.append(act)
    return out


_destination_cache = ExpiringCache(24 * 3600)


def _llm_destinations(region: str) -> list[dict]:
    """Ask the model which places in a region a traveller would base themselves in.

    Coordinates are taken from Mapbox when available; a model's lat/lng for a small town can be off.
    """
    data = llm_json(
        "You are a travel-destination expert. You list real places within a region that a traveller "
        "would stay in or day-trip to. Reply ONLY with JSON.",
        (
            f"Region: {region}. List 6-9 distinct real places (towns, cities, hill stations, beaches, "
            "islands, districts) in or next to this region, best-known first. If the region is itself a "
            "single city or town, list it first and then up to 4 nearby places worth an overnight or a "
            "day trip. Coordinates must be accurate. activity_scores are 0-1 for how strongly the place "
            "suits each theme. "
            'Schema: {"places":[{"name":str,"lat":number,"lng":number,"description":str,'
            '"tags":[str],"activity_scores":{"nature":n,"adventure":n,"food":n,"nightlife":n,'
            '"relaxation":n,"culture":n,"shopping":n}}]}'
        ),
    )
    raw_places = data.get("places")
    rows = [r for r in raw_places[:14] if isinstance(r, dict) and isinstance(r.get("name"), str) and r["name"].strip()] if isinstance(raw_places, list) else []
    # Geocode with the whole region ("Palolem, Goa, India"): "Palolem, India" alone finds a different village.
    geos = pmap(lambda r: geocode_location.invoke({"place_name": f"{str(r['name']).strip()}, {region}"}), rows[:10], workers=5)
    out: list[dict] = []
    seen: set[str] = set()
    for row, geo in zip(rows, geos):
        name = row["name"].strip()[:120]
        if name.lower() in seen:
            continue
        estimate = _point(row.get("lat"), row.get("lng"))
        geocoded = _point(geo.get("lat"), geo.get("lng")) if geo else None
        point = geocoded or estimate
        source = geo.get("source", "") if geocoded else estimate_source(data)
        if estimate and geocoded and haversine_km(estimate.lat, estimate.lng, geocoded.lat, geocoded.lng) > 60:
            point, source = estimate, estimate_source(data)
        if point is None:
            continue
        raw_scores = row.get("activity_scores") if isinstance(row.get("activity_scores"), dict) else {}
        scores = {key: _number(raw_scores[key], 0.0, 1.0) if key in raw_scores else value for key, value in _DEFAULT_SCORES.items()}
        scores = {key: value if value is not None else _DEFAULT_SCORES[key] for key, value in scores.items()}
        tags = row.get("tags")
        seen.add(name.lower())
        out.append(
            {
                "name": name,
                "lat": point.lat,
                "lng": point.lng,
                "description": str(row.get("description") or name)[:200],
                "tags": [str(tag)[:30] for tag in tags[:6]] if isinstance(tags, list) else [],
                "activity_scores": scores,
                "source": source,
            }
        )
    return out[:9]


@tool(parse_docstring=True)
def search_destinations(region: str) -> list[dict]:
    """Find candidate places to base a trip in a region.

    Asks the language model for real places in the region (any country). Empty if it cannot answer.

    Args:
        region: Region or city name, e.g. "Kerala, India" or "Tuscany, Italy".

    Returns:
        List of dicts with name, lat, lng, description, tags, activity_scores.
    """
    cache_key = region.strip().lower()
    if (cached := _destination_cache.get(cache_key)) is not None:
        return cached

    rows = _llm_destinations(region)
    if rows:  # an empty answer is never remembered, so the next call asks again
        _destination_cache[cache_key] = rows
    return rows


@tool(parse_docstring=True)
def search_attractions(
    destination: str,
    category: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    interests: list[str] | None = None,
) -> list[dict]:
    """Search visitor attractions in a destination.

    Args:
        destination: Name of the destination, e.g. "Munnar".
        category: Optional category filter, e.g. "nature" or "adventure".
        lat: Optional latitude, used when a sight comes back without coordinates.
        lng: Optional longitude, used when a sight comes back without coordinates.
        interests: Specific places or experiences to prioritize, when requested.

    Returns:
        List of activity dicts with id, name, category, duration_minutes,
        cost_inr, rating, opening_hour, closing_hour, preference_score.
    """
    requested = tuple(dict.fromkeys(label.strip()[:120] for label in (interests or []) if label.strip()))[:6]
    cache_key = (destination.strip().lower(), (category or "").strip().lower(), lat, lng, requested)
    if (cached := _attraction_cache.get(cache_key)) is not None:
        return cached
    out = _llm_attractions(destination, category, lat, lng, requested) if requested else _llm_attractions(destination, category, lat, lng)
    if out:  # don't remember a failed lookup
        _attraction_cache[cache_key] = out
    return out


__all__ = ["search_destinations", "search_attractions"]
