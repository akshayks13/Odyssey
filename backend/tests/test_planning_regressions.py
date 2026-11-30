"""Regression cases for failures found in the repository audit."""

from datetime import date, timedelta

import pytest

from agents import destination_agent, itinerary_architect, mobility_agent
from models.errors import PlanningError
from models.schemas import Activity, Coordinates, Destination, Disruption, EditLocks
from tools import travel_market, weather


def test_only_closed_destination_is_never_selected(monkeypatch, planning_state):
    monkeypatch.setattr(destination_agent.search_destinations, "func", lambda region: [{
        "name": "Only Stop", "lat": 10.0, "lng": 76.0, "description": "", "tags": [], "activity_scores": {},
    }])
    planning_state["disruptions"] = [Disruption(type="closure", target="Only Stop", description="Closed")]
    with pytest.raises(PlanningError, match="No other usable stop"):
        destination_agent.destination_agent_node(planning_state)


def test_route_choice_applies_travel_limit_across_starting_cities(monkeypatch, planning_state):
    costs = {("A", "B"): 5, ("B", "C"): 1, ("A", "C"): 99,
             ("C", "B"): 4, ("B", "A"): 4, ("C", "A"): 99}
    monkeypatch.setattr(mobility_agent.get_directions, "func", lambda origin, destination, **_:
                        {"distance_km": 60, "duration_hours": costs[(origin, destination)], "cost_inr": 500, "source": "osrm"})
    planning_state["selected_destinations"] = [
        Destination(name=name, coordinates=Coordinates(lat=10, lng=76 + index))
        for index, name in enumerate(("A", "B", "C"))
    ]
    assert mobility_agent.mobility_agent_node(planning_state)["route"].ordered_destinations == ["C", "B", "A"]


def test_unavailable_route_and_pin_to_other_city_are_explicit(monkeypatch, planning_state):
    a = Destination(name="A", coordinates=Coordinates(lat=10, lng=76))
    b = Destination(name="B", coordinates=Coordinates(lat=11, lng=76))
    planning_state["selected_destinations"] = [a, b]
    planning_state["trip_spec"].duration_days = 2
    monkeypatch.setattr(mobility_agent.get_directions, "func", lambda **_: {
        "distance_km": 0, "duration_hours": 0, "cost_inr": 0, "source": "unavailable",
    })
    result = mobility_agent.mobility_agent_node(planning_state)
    assert not result["route"].legs[0].available
    planning_state["candidate_activities"] = {"A": [Activity(id="museum", name="Museum", destination="A")], "B": []}
    planning_state["edit_locks"] = EditLocks(pinned_activities={"Museum": 2})
    with pytest.raises(PlanningError, match="Couldn’t schedule Museum on day 2"):
        itinerary_architect.itinerary_architect_node(planning_state)


def test_quote_cache_includes_date_and_rejects_string_booleans(monkeypatch):
    calls = []

    def estimate(_system, prompt):
        calls.append(prompt)
        return {"available": True, "duration_hours": 2, "price_inr": 1200}

    monkeypatch.setattr(travel_market, "llm_json", estimate)
    for day in ("2030-01-01", "2030-05-01", "2030-01-01"):
        result = travel_market.search_public_transport.invoke({"origin": "A", "destination": "B", "mode": "rail", "date": day})
        assert result["available"]
    assert len(calls) == 2
    monkeypatch.setattr(travel_market, "llm_json", lambda *_: {"available": "false", "duration_hours": 2, "price_inr": 1200})
    assert not travel_market.search_public_transport.invoke({"origin": "A", "destination": "B", "mode": "rail"})["available"]


def test_empty_weather_response_does_not_claim_dry_weather(monkeypatch):
    monkeypatch.setattr(weather, "_fetch", lambda *_: [])
    result = weather.trip_weather("Munnar", (date.today() + timedelta(days=20)).isoformat(), 2)
    assert result["source"] == "unavailable" and "dry" not in result["summary"]
