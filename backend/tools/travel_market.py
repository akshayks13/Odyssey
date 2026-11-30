"""Hotel and public-transport quotes from the LLM (each Gemini key in turn, then Groq). No model answer
means no quote — never an invented hotel or fare."""
from __future__ import annotations

from datetime import date as calendar_date

from langchain_core.tools import tool
from pydantic import BaseModel, Field, FiniteFloat, StrictBool, ValidationError

from llm import estimate_source, llm_json
from tools.cache import ExpiringCache

_hotel_cache = ExpiringCache(6 * 3600)
_transport_cache = ExpiringCache(3600)


class HotelEstimate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    area: str = Field(default="", max_length=120)
    price_per_night_inr: FiniteFloat = Field(gt=0, le=1_000_000)
    rating: FiniteFloat = Field(default=4.0, ge=1, le=5)


class TransitEstimate(BaseModel):
    available: StrictBool
    duration_hours: FiniteFloat = Field(gt=0, le=72)
    price_inr: FiniteFloat = Field(gt=0, le=1_000_000)
    origin_terminal: str = Field(default="", max_length=160)
    destination_terminal: str = Field(default="", max_length=160)
    operator: str = Field(default="", max_length=160)
    note: str = Field(default="", max_length=250)


def _llm_hotels(destination: str, budget_tier: str, check_in: str, nights: int, travellers: int) -> list[dict]:
    data = llm_json(
        "You list real hotels a traveller could book in this city. "
        "Reply ONLY with JSON.",
        (
            f"List 5 distinct hotels in {destination} for a {budget_tier}-tier stay. "
            "Use real property names for that city (not '{destination} Inn'). "
            f"Estimate INR per room per night for {travellers} traveller(s), {nights} night(s)"
            + (f" starting {check_in}. " if check_in else ". ")
            + "Include a mix: 2 cheaper, 2 mid, 1 nicer. "
            'Schema: {"hotels":[{"name":str,"area":str,"price_per_night_inr":number,"rating":number}]}'
        ),
    )
    hotels: list[dict] = []
    seen: set[str] = set()
    rows = data.get("hotels")
    for row in rows[:12] if isinstance(rows, list) else []:
        try:
            estimate = HotelEstimate.model_validate(row)
        except ValidationError:
            continue
        name = estimate.name.strip()
        if not name or name.casefold() in seen:
            continue
        seen.add(name.casefold())
        area = estimate.area.strip()
        hotels.append({
            "name": f"{name} ({area})" if area else name,
            "price_per_night_inr": round(estimate.price_per_night_inr, 2),
            "rating": estimate.rating,
            "source": estimate_source(data),
        })
    return hotels[:5]


def _resolve_hotels(destination: str, budget_tier: str, check_in: str, nights: int, travellers: int) -> list[dict]:
    key = (destination.strip().lower(), budget_tier, check_in, nights, travellers)
    if (cached := _hotel_cache.get(key)) is not None:
        return cached

    hotels = _llm_hotels(destination, budget_tier, check_in, nights, travellers)
    if budget_tier == "budget":
        hotels = sorted(hotels, key=lambda h: h["price_per_night_inr"])
    elif budget_tier == "premium":
        hotels = sorted(hotels, key=lambda h: -h.get("rating", 0))

    if hotels:  # an empty result is a failed lookup; don't remember it
        _hotel_cache[key] = hotels
    return hotels


@tool(parse_docstring=True)
def search_hotels(destination: str, budget_tier: str = "mid", check_in: str = "", nights: int = 1, travellers: int = 1) -> list[dict]:
    """Search hotels for a destination (LLM market estimate).

    Args:
        destination: Name of the destination, e.g. "Jaipur" or "Goa".
        budget_tier: One of budget, mid, or premium.
        check_in: Optional check-in date in ISO format.
        nights: Number of nights for the estimate.
        travellers: Number of travellers in the group.

    Returns:
        List of dicts with name, price_per_night_inr, rating, source.
    """
    if not 1 <= nights <= 30 or not 1 <= travellers <= 80:
        return []
    return _resolve_hotels(destination, budget_tier, check_in, nights, travellers)


@tool(parse_docstring=True)
def search_public_transport(origin: str, destination: str, mode: str, date: str = "") -> dict:
    """Estimate a one-way flight or train journey between two places.

    The model knows which places have airports or stations, so a town without one is quoted as
    "ride to the nearest airport, fly, ride on" with the transfer time included. It also names the
    airport or station each end uses; if both ends use the same one there is nothing to fly or ride
    (Chennai to Pondicherry both use Chennai's airport), so the quote is unavailable and the hop is by road.

    Args:
        origin: Origin place.
        destination: Destination place.
        mode: "air" or "rail".
        date: Optional travel date, YYYY-MM-DD.

    Returns:
        dict with available, duration_hours (door to door), cost_inr (per person, whole journey),
        operator, summary. available is False when no realistic service exists.
    """
    mode = mode.casefold()
    if mode not in {"rail", "air"}:
        return {"available": False, "mode": mode, "reason": "Unsupported transport mode"}
    if date:
        try:
            date = calendar_date.fromisoformat(date).isoformat()
        except ValueError:
            return {"available": False, "mode": mode, "reason": "Invalid travel date"}
    key = (origin.strip().lower(), destination.strip().lower(), mode, date)
    if (cached := _transport_cache.get(key)) is not None:
        return cached

    kind = "flight" if mode == "air" else "train"
    terminal = "airport" if mode == "air" else "railway station"
    data = llm_json(
        "You estimate realistic one-way travel quotes in India and abroad. Reply ONLY with JSON.",
        (
            f"One-way {kind} from {origin} to {destination}" + (f" around {date}" if date else "") + ", "
            f"one adult, standard economy fare. Name the {terminal} the traveller uses at each end (the place's own, or "
            "the nearest one if it has none) and include the ride to and from them in duration_hours and price_inr "
            f"(say so in note). If both ends use the same {terminal}, or no realistic service exists, set available to "
            'false. Schema: {"origin_terminal": str, "destination_terminal": str, "available": bool, "operator": str, '
            '"duration_hours": number (door to door), "price_inr": number (per person), "note": str}'
        ),
    )
    try:
        estimate = TransitEstimate.model_validate(data)
    except ValidationError:
        return {"available": False, "mode": mode, "reason": "No usable transport estimate"}
    start, end = estimate.origin_terminal.strip().casefold(), estimate.destination_terminal.strip().casefold()
    if start and start == end:
        return {"available": False, "mode": mode, "reason": f"Both ends use the same {terminal}"}
    if not estimate.available:
        return {"available": False, "mode": mode, "reason": estimate.note or "No estimated service"}
    operator, hours, price = estimate.operator.strip(), estimate.duration_hours, estimate.price_inr
    quote = {
        "available": True, "mode": mode, "duration_hours": round(hours, 2), "cost_inr": round(price, 2),
        "operator": operator, "source": estimate_source(data),
        "summary": f"{operator + ' ' if operator else ''}{kind} {origin} → {destination}"
        + (f" ({estimate.note})" if estimate.note else ""),
    }
    _transport_cache[key] = quote
    return quote


@tool(parse_docstring=True)
def check_transport_disruptions(destination: str, start_date: str = "") -> dict:
    """Check whether a storm at a destination is likely to disrupt travel there.

    Args:
        destination: Destination name to check.
        start_date: Travel date, YYYY-MM-DD. Defaults to today.

    Returns:
        dict with disrupted (bool), reason, and source.
    """
    from tools.weather import trip_weather

    weather = trip_weather(destination, start_date, 1)
    stormy = [r for r in weather["days"] if r.get("source") == "forecast" and any(w in r["condition"].lower() for w in ("thunder", "violent", "heavy snow"))]
    if stormy:
        return {"disrupted": True, "reason": f"{stormy[0]['condition']} expected at {destination}", "source": weather["source"]}
    return {"disrupted": False, "reason": "", "source": weather["source"]}
