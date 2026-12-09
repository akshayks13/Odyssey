"""Fixture-backed app for browser tests. Never use as a deployment entrypoint."""

from pytest import MonkeyPatch

from tests.conftest import install_fake_world, scripted_spec

patch = MonkeyPatch()
install_fake_world(patch)
messages = {}


def extract(message):
    if message == "plan something nice for me\nAdditional details: Kerala":
        return scripted_spec("5 day trip to Kerala for 2 people, budget 50000, love nature.")
    if message == "Test a retryable request":
        count = messages.setdefault(message, 0)
        messages[message] = count + 1
        if count == 0:
            from models.errors import PlanningError

            raise PlanningError("The test provider stopped. Retry this run.", "test_failure")
        return scripted_spec("5 day trip to Kerala for 2 people, budget 50000, love nature.")
    return scripted_spec(message)


patch.setattr("agents.trip_analyst._llm_extract", extract)

from tools.travel_market import search_public_transport  # noqa: E402

original_quote = search_public_transport.func


def fixture_quote(origin, destination, mode, date=""):
    if (origin, destination, mode) == ("Munnar", "Thekkady", "rail"):
        return {"available": True, "duration_hours": 2.75, "cost_inr": 350, "source": "fixture"}
    return original_quote(origin, destination, mode, date)


patch.setattr(search_public_transport, "func", fixture_quote)

from api.main import app  # noqa: E402
