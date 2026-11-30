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

from api.main import app  # noqa: E402
