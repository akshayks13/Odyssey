"""Regression tests for job lifetime, browser ownership, and published revisions."""

import json
from threading import Event

import pytest
from fastapi.testclient import TestClient

from api.main import app
from services.itinerary_service import load_state


def read_events(client, trip_id, job):
    response = client.get(f"/api/plan/{trip_id}/stream", params={"job_id": job})
    assert response.status_code == 200
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


@pytest.mark.parametrize("has_activities", [True, False])
def test_fixed_base_with_missing_hotel_or_activities(monkeypatch, has_activities):
    from agents import budget_agent, destination_agent, trip_analyst

    monkeypatch.setattr(trip_analyst, "get_llm", lambda: object())
    monkeypatch.setattr(trip_analyst, "llm_decide", lambda *args, **kwargs: {
        "destination_region": "Munnar, Kerala, India",
        "origin_city": "Munnar",
        "duration_days": 2,
        "travellers": 2,
        "budget_inr": 30000,
    })
    monkeypatch.setattr(budget_agent.search_hotels, "func", lambda **kwargs: [])
    if not has_activities:
        monkeypatch.setattr(destination_agent.search_attractions, "func", lambda **kwargs: [])

    owner = TestClient(app)
    run = owner.post("/api/plan", json={"message": "Plan two days based only in Munnar."}).json()
    trip, job = run["thread_id"], run["job_id"]
    result = read_events(owner, trip, job)[-1]
    if has_activities:
        assert result["type"] == "done"
        assert [day["destination"] for day in result["itinerary"]["days"]] == ["Munnar", "Munnar"]
        assert result["route"]["legs"] == [] and result["route"]["return_leg"] is None
        assert [issue["type"] for issue in result["issues"]] == ["NO_HOTEL"]
        assert load_state(trip)["trip_spec"].constraints.fixed_base == "Munnar"
    else:
        assert result["type"] == "error" and result["code"] == "no_sightseeing"
        assert load_state(trip) is None


def test_ownership_share_and_revocation():
    owner, guest = TestClient(app), TestClient(app)
    trip_id = owner.post("/api/sample").json()["thread_id"]
    assert guest.get(f"/api/trips/{trip_id}").status_code == 404
    assert guest.get(f"/api/plan/{trip_id}/stream").status_code == 404
    assert guest.post("/api/revise", json={"thread_id": trip_id, "message": "shorten this"}).status_code == 404
    assert guest.post("/api/plan", json={"thread_id": trip_id, "message": "replace trip"}).status_code == 404
    token = owner.post(f"/api/trips/{trip_id}/share").json()["token"]
    public = guest.get(f"/api/shared/{token}").json()
    assert public["itinerary"]["days"] and "reply" not in public
    copy = guest.post(f"/api/shared/{token}/copy")
    assert copy.status_code == 201
    copied_trip = copy.json()["thread_id"]
    assert copied_trip != trip_id
    assert owner.get(f"/api/trips/{copied_trip}").status_code == 404
    assert guest.get(f"/api/itinerary/{copied_trip}").json()["itinerary"] == public["itinerary"]
    assert load_state(copied_trip)["trip_spec"].raw_input == ""
    assert owner.delete(f"/api/trips/{trip_id}/share").status_code == 204
    assert guest.get(f"/api/shared/{token}").status_code == 404
    assert guest.post(f"/api/shared/{token}/copy").status_code == 404
    assert guest.get(f"/api/itinerary/{copied_trip}").status_code == 200


def test_stop_edits_preserve_other_stops_and_work_without_model(monkeypatch):
    owner, guest = TestClient(app), TestClient(app)
    trip = owner.post("/api/sample").json()["thread_id"]
    original = owner.get(f"/api/itinerary/{trip}").json()
    day = original["itinerary"]["days"][-1]
    old = next(item for item in day["items"] if item["kind"] == "activity")
    assert old["coordinates"]
    alternative = next(place for place in original["alternative_activities"] if place["name"] == "Mullaperiyar Dam Viewpoint")
    endpoint = f"/api/trips/{trip}/stops"

    def no_model():
        raise AssertionError("structured stop edits shouldn't call the model")

    monkeypatch.setattr("agents.edit_router.get_llm", no_model)
    req = {"day": day["day_number"], "activity_id": old["activity_id"]}
    assert guest.post(endpoint, json=req).status_code == 404
    pin = owner.post(endpoint, json=req)
    assert pin.status_code == 200
    result = read_events(owner, trip, pin.json()["job_id"])[-1]
    assert result["pinned_activities"][old["activity_name"]] == day["day_number"]
    unpin = owner.post(endpoint, json={**req, "unpin": True})
    result = read_events(owner, trip, unpin.json()["job_id"])[-1]
    assert old["activity_name"] not in result["pinned_activities"]
    swap = owner.post(endpoint, json={**req, "activity_id": alternative["id"], "replace_id": old["activity_id"]})
    result = read_events(owner, trip, swap.json()["job_id"])[-1]
    assert result["changes"]["added"] == [alternative["name"]]
    assert result["changes"]["removed"] == [old["activity_name"]]
    assert any(place["id"] == old["activity_id"] for place in result["alternative_activities"])


def test_failed_job_keeps_the_published_revision(monkeypatch, scripted_llm):
    owner = TestClient(app)
    trip = owner.post("/api/sample").json()["thread_id"]
    before = owner.get(f"/api/itinerary/{trip}").json()
    scripted_llm([{"intent": "modify", "route_to": "budget_agent", "spec_patch": {"budget_inr": 35000}}])

    def fail(*args, **kwargs):
        raise RuntimeError("private provider exception")

    monkeypatch.setattr("agents.budget_agent.llm_decide", fail)
    run = owner.post("/api/revise", json={"thread_id": trip, "message": "Budget ₹35,000"}).json()
    events = read_events(owner, trip, run["job_id"])
    assert events[-1]["type"] == "error"
    assert "private provider exception" not in events[-1]["message"]
    assert owner.get(f"/api/itinerary/{trip}").json() == before
    assert load_state(trip)["trip_spec"].budget_inr == before["budget"]["ceiling_inr"]
    assert owner.get(f"/api/trips/{trip}").json()["job"]["status"] == "failed"


@pytest.mark.parametrize(("action", "extra"), [
    ("remove", {"activity_id": "llm-tea-plantation-tour"}),
    ("earlier", {"activity_id": "llm-tea-plantation-tour"}),
    ("move", {"day": 2, "activity_id": "llm-top-station-viewpoint", "target_day": 1}),
    ("add", {"name": "Tea tasting with friends", "duration_minutes": 30}),
    ("free", {}),
])
def test_direct_edit_is_private_and_publishes_only_after_apply(action, extra):
    owner, guest = TestClient(app), TestClient(app)
    trip = owner.post("/api/sample").json()["thread_id"]
    path = f"/api/trips/{trip}"
    original = owner.get(path).json()
    data = {"action": action, "day": 1, "revision": original["revision"], **extra}
    assert guest.post(f"{path}/edit-preview", json=data).status_code == 404
    job = owner.post(f"{path}/edit-preview", json=data).json()["job_id"]
    preview = read_events(owner, trip, job)[-1]
    assert preview["type"] == "done", preview
    result = owner.get(path).json()
    assert result["published"] == original["published"]
    assert result["revision"] == original["revision"]
    assert result["job"]["kind"] == "preview"
    days = preview["itinerary"]["days"]
    expected_unchanged = 2 if action == "move" else 1
    assert days[expected_unchanged:] == original["published"]["itinerary"]["days"][expected_unchanged:]
    if action == "earlier":
        assert next(item for item in days[0]["items"] if item["kind"] == "activity")["activity_id"] == extra["activity_id"]
    if action == "move":
        assert any(item["activity_id"] == extra["activity_id"] for item in days[extra["target_day"] - 1]["items"])
    if action == "free":
        assert not days[0]["items"] and days[0]["kind"] == "leisure"
    if action == "add":
        place = next(item for item in days[0]["items"] if item["activity_name"] == extra["name"])
        assert not place["cost_known"] and not place["opening_hours_known"]
    if action == "remove":
        assert "Tea Plantation Tour" in preview["changes"]["removed"]
    assert guest.post(f"{path}/edit-preview/{job}/apply").status_code == 404
    if action == "free":
        assert owner.delete(f"{path}/edit-preview/{job}").status_code == 204
        assert owner.post(f"{path}/edit-preview/{job}/apply").status_code == 409
        assert owner.get(path).json()["revision"] == original["revision"]
    else:
        assert owner.post(f"{path}/edit-preview/{job}/apply").json()["revision"] == original["revision"] + 1
        assert owner.get(path).json()["published"] == preview
        assert owner.post(f"{path}/edit-preview", json=data).status_code == 409


def test_infeasible_move_keeps_the_previous_revision():
    owner = TestClient(app)
    trip = owner.post("/api/sample").json()["thread_id"]
    path = f"/api/trips/{trip}"
    original = owner.get(path).json()
    response = owner.post(f"{path}/edit-preview", json={
        "action": "move", "day": 1, "revision": 1, "target_day": 2,
        "activity_id": "llm-eravikulam-national-park",
    })
    result = read_events(owner, trip, response.json()["job_id"])[-1]
    assert result["code"] == "manual_schedule_conflict"
    assert owner.get(path).json()["published"] == original["published"]


def test_completed_job_replays_and_conflicting_edit_is_rejected(monkeypatch):
    owner = TestClient(app)
    trip = owner.post("/api/sample").json()["thread_id"]
    entered, release = Event(), Event()
    monkeypatch.setattr("agents.edit_router.get_llm", lambda: object())

    def block(*args, **kwargs):
        entered.set()
        assert release.wait(8)
        return {"intent": "answer", "reply": "Your itinerary has four days."}

    monkeypatch.setattr("agents.edit_router.llm_decide", block)
    data = {"thread_id": trip, "message": "How long?"}
    run = owner.post("/api/revise", json=data).json()
    try:
        assert entered.wait(8)
        assert owner.post("/api/revise", json=data).status_code == 409
        assert owner.get(f"/api/trips/{trip}").json()["published"]["itinerary"]
    finally:
        release.set()
    first = read_events(owner, trip, run["job_id"])
    assert first == read_events(owner, trip, run["job_id"])
    assert first[-1]["reply"] == "Your itinerary has four days."
    assert owner.get(f"/api/trips/{trip}").json()["revision"] == 1


def test_budget_cut_persists_through_later_edits_and_restore(scripted_llm):
    owner = TestClient(app)
    trip = owner.post("/api/sample").json()["thread_id"]
    cut = owner.post("/api/disrupt", json={
        "thread_id": trip, "type": "budget_cut", "target": "trip", "description": "Cut", "new_budget_inr": 30000,
    }).json()
    assert read_events(owner, trip, cut["job_id"])[-1]["budget"]["ceiling_inr"] == 30000
    scripted_llm([{"intent": "modify", "route_to": "budget_agent", "lock_updates": {"hotel_prefs": {"*": "cheapest"}}}])
    revise = owner.post("/api/revise", json={"thread_id": trip, "message": "Cheaper hotels"}).json()
    assert read_events(owner, trip, revise["job_id"])[-1]["budget"]["ceiling_inr"] == 30000
    assert owner.post(f"/api/trips/{trip}/revisions/1/restore").status_code == 200
    assert owner.get(f"/api/itinerary/{trip}").json()["budget"]["ceiling_inr"] == 40000


def test_interrupted_lease_replays_without_discarding_events(monkeypatch):
    from services import job_store

    monkeypatch.setattr("api.routes.start_worker", lambda: None)
    monkeypatch.setattr("services.planning_worker.claim_job", lambda: None)
    owner = TestClient(app)
    run = owner.post("/api/plan", json={"message": "Interrupted job"}).json()
    claimed = job_store.claim_job()
    assert claimed.id == run["job_id"]
    job_store.record_event(claimed, {"type": "step_start", "agent": "trip_analyst"})
    with job_store.write_session() as session:
        session.get(job_store.Job, claimed.id).lease_until = 0
    resumed = job_store.claim_job()
    assert resumed.id == claimed.id and resumed.attempt == 2
    job_store.finish_job(claimed, {"type": "error", "message": "Stale worker"})
    job_store.finish_job(resumed, {"type": "done", "itinerary": None, "reply": "Where to?"})
    frames = read_events(owner, run["thread_id"], run["job_id"])
    assert [frame["attempt"] for frame in frames if frame["type"] == "init"] == [1, 2]
    assert frames[-1]["reply"] == "Where to?" and not any(frame["type"] == "error" for frame in frames)


def test_legacy_trip_recovery_requires_a_one_time_code():
    from services.itinerary_service import decode_state, sample_plan, save_plan
    from services.legacy import issue_code

    payload, state = sample_plan()
    save_plan("legacy-recovery-fixture", payload, decode_state(state))
    visitor = TestClient(app)
    assert visitor.get("/api/trips/legacy-recovery-fixture").status_code == 404
    code = issue_code("legacy-recovery-fixture")
    restored = visitor.post("/api/trips/recover", json={"code": code})
    assert restored.status_code == 200
    private_id = restored.json()["thread_id"]
    assert private_id != "legacy-recovery-fixture"
    assert visitor.get(f"/api/itinerary/{private_id}").json()["itinerary"] == payload["itinerary"]
    assert TestClient(app).get(f"/api/trips/{private_id}").status_code == 404
    assert visitor.post("/api/trips/recover", json={"code": code}).status_code == 404


def test_transport_preview_only_replaces_the_selected_transfer(monkeypatch):
    from services import transport_options

    transport_options._options_cache.clear()

    requested = []

    def train_quote(origin, destination, mode, date):
        requested.append((mode, date))
        return {"available": mode == "rail", "duration_hours": 2.75, "cost_inr": 350,
                "source": "model", "operator": "Rail service"}

    monkeypatch.setattr(transport_options.search_public_transport, "func", train_quote)
    owner, guest = TestClient(app), TestClient(app)
    trip = owner.post("/api/sample").json()["thread_id"]
    path = f"/api/trips/{trip}"
    original = owner.get(path).json()["published"]
    day = next(item for item in original["itinerary"]["days"] if item["travel_leg"])
    number = day["day_number"]
    query = {"day": number, "side": "arrival", "revision": 1}
    assert guest.get(f"{path}/transport-options", params=query).status_code == 404
    assert owner.get(f"{path}/transport-options", params={**query, "revision": 2}).status_code == 409
    options = owner.get(f"{path}/transport-options", params=query).json()
    assert options["current"]["mode"] == "road"
    assert options["current"]["journey_hours"] == pytest.approx(day["travel_leg"]["duration_hours"] + 0.5)
    train, = options["alternatives"]
    assert train["mode"] == "rail" and train["cost_inr"] == 700 and train["journey_hours"] == 4.25
    assert {mode for mode, _ in requested} == {"air", "rail"}

    request = {"action": "transport", **query, "mode": "rail"}
    job = owner.post(f"{path}/edit-preview", json=request).json()["job_id"]
    preview = read_events(owner, trip, job)[-1]
    assert preview["type"] == "done", preview
    assert preview["itinerary"]["days"][number - 1]["travel_leg"]["mode"] == "rail"
    assert preview["itinerary"]["days"][:number - 1] == original["itinerary"]["days"][:number - 1]
    assert preview["itinerary"]["days"][number:] == original["itinerary"]["days"][number:]
    assert preview["budget"]["transport_inr"] == pytest.approx(
        original["budget"]["transport_inr"] - day["travel_leg"]["cost_inr"] + 700
    )
    pending = owner.get(path).json()
    assert pending["published"] == original
    assert pending["job"]["preview_target"] == {"day": number, "side": "arrival"}
    assert guest.post(f"{path}/edit-preview/{job}/apply").status_code == 404
    assert owner.post(f"{path}/edit-preview/{job}/apply").json()["revision"] == 2
    assert owner.get(path).json()["published"] == preview
    assert owner.post(f"{path}/edit-preview/{job}/apply").status_code == 409
    assert load_state(trip)["edit_locks"].leg_modes == {"Munnar|Thekkady": "rail"}

    request.update(revision=2, mode="air")
    job = owner.post(f"{path}/edit-preview", json=request).json()["job_id"]
    assert read_events(owner, trip, job)[-1]["code"] == "transport_option_unavailable"
    assert owner.get(path).json()["published"] == preview
    transport_options._options_cache.clear()


def test_return_transfer_preview_keeps_outbound_route(monkeypatch):
    from models.schemas import RouteLeg
    from services.itinerary_service import decode_state, sample_plan
    from services.transport_options import TransportPreview, preview_transport, search_public_transport

    _, blob = sample_plan()
    state = decode_state(blob)
    route = state["route"]
    itinerary = state["final_itinerary"]
    return_leg = RouteLeg(origin="Thekkady", destination="Kochi", mode="road", duration_hours=3, cost_inr=1450)
    route.return_leg = return_leg
    route.total_cost_inr += return_leg.cost_inr
    state["budget_breakdown"].transport_inr += return_leg.cost_inr
    itinerary.days[-1].departure_leg = return_leg
    monkeypatch.setattr(search_public_transport, "func", lambda **args: {
        "available": args["mode"] == "rail", "duration_hours": 2.5, "cost_inr": 400, "source": "model",
    })
    preview = preview_transport(state, TransportPreview(action="transport", revision=1, day=4, side="departure", mode="rail"))
    assert preview["route"].legs == route.legs
    assert preview["route"].return_leg.mode == "rail"
    assert preview["final_itinerary"].days[-1].departure_leg.mode == "rail"
    assert preview["final_itinerary"].days[:-1] == itinerary.days[:-1]
    assert state["route"].return_leg.mode == "road"
