from __future__ import annotations

import hashlib
import json
import secrets
import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, FiniteFloat, StringConstraints, model_validator
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from agents.edit_router import stop_edit
from api.sse import stream_events
from config import JOB_LIMIT_PER_HOUR, LANGSMITH_TRACING, MAPBOX_API_KEY, MAX_ACTIVE_JOBS, SECURE_COOKIES
from llm import providers_status
from models.errors import PlanningError
from models.schemas import DisruptionType
from orchestration.state import initial_state
from services.itinerary_service import decode_state, encode_state, engine, load_itinerary, load_state, sample_plan
from services.job_store import (
    ACTIVE, EditPreview, Job, Revision, Share, Trip, cancel_job, delete_trip, job_counts, latest_job, owned_trip,
    publish, queue_job, write_session,
)
from services.legacy import redeem_code
from services.manual_edit import ManualEdit
from services.planning_worker import start_worker
from services.transport_options import Side, TransportPreview, compare_transport

router = APIRouter(prefix="/api")
_COOKIE_NAME = "odyssey_session"
Message = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
TripId = Annotated[str, StringConstraints(min_length=1, max_length=80)]


class PlanRequest(BaseModel):
    message: Message
    thread_id: TripId | None = None


class ReviseRequest(BaseModel):
    thread_id: TripId
    message: Message


class StopEditRequest(BaseModel):
    day: int = Field(ge=1, le=30)
    activity_id: Annotated[str, StringConstraints(min_length=1, max_length=180)]
    replace_id: Annotated[str, StringConstraints(min_length=1, max_length=180)] | None = None
    unpin: bool = False

    @model_validator(mode="after")
    def check_unpin(self):
        if self.replace_id and self.unpin:
            raise ValueError("A swap cannot also unpin the new activity.")
        return self


class RecoveryRequest(BaseModel):
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")]


class DisruptRequest(BaseModel):
    thread_id: TripId
    type: DisruptionType
    target: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    day: int | None = Field(default=None, ge=1, le=30)
    new_budget_inr: FiniteFloat | None = Field(default=None, gt=0, le=100_000_000)

    @model_validator(mode="after")
    def check_budget(self):
        if (self.type == DisruptionType.BUDGET_CUT) != (self.new_budget_inr is not None):
            raise ValueError("Only a budget cut takes a new budget amount.")
        return self


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _owner(request: Request, response: Response | None = None) -> str:
    token = request.cookies.get(_COOKIE_NAME, "")
    if len(token) == 43 and token.isascii() and all(c.isalnum() or c in "-_" for c in token):
        return _hash(token)
    if response is None:
        raise HTTPException(404, "Trip not found.")
    token = secrets.token_urlsafe(32)
    response.set_cookie(_COOKIE_NAME, token, max_age=60 * 60 * 24 * 365, secure=SECURE_COOKIES, httponly=True, samesite="lax")
    return _hash(token)


def _trip(session: Session, thread_id: str, request: Request) -> Trip:
    trip = owned_trip(session, thread_id, _owner(request))
    if trip is None:
        raise HTTPException(404, "Trip not found.")
    return trip


def _available_slot(session: Session, owner: str) -> None:
    recent, active, global_recent = job_counts(session, owner, time.time() - 3600)
    if recent >= JOB_LIMIT_PER_HOUR:
        raise HTTPException(429, "You’ve reached the planning limit. Try again in an hour.")
    if active >= MAX_ACTIVE_JOBS or global_recent >= MAX_ACTIVE_JOBS * JOB_LIMIT_PER_HOUR:
        raise HTTPException(429, "The planner is busy. Try again in a moment.")


def _no_active_job(session: Session, trip_id: str) -> Job | None:
    job = latest_job(session, trip_id)
    if job and job.status in ACTIVE:
        raise HTTPException(409, "This trip already has a run in progress.")
    return job


def _queued(trip: Trip, job: Job) -> dict:
    start_worker()
    return {"thread_id": trip.id, "job_id": job.id, "status": "queued"}


def _limit_saved_trips(session: Session, owner: str) -> None:
    count = session.scalar(select(func.count()).select_from(Trip).where(Trip.owner == owner))
    if count >= 100:
        raise HTTPException(429, "This browser has 100 saved trips. Delete a trip before starting another.")


@router.post("/plan")
def create_plan(req: PlanRequest, request: Request, response: Response):
    owner = _owner(request, response)
    with write_session() as session:
        if req.thread_id:
            trip = _trip(session, req.thread_id, request)
            job = _no_active_job(session, trip.id)
            if job is None or job.status != "needs_input":
                raise HTTPException(409, "This trip is not waiting for more information.")
            message = f"{json.loads(job.input_json)['message']}\nAdditional details: {req.message}"
            if len(message) > 5000:
                raise HTTPException(422, "Start a new trip with a shorter combined description.")
        else:
            _limit_saved_trips(session, owner)
            trip = Trip(id=str(uuid.uuid4()), owner=owner, created_at=time.time(), revision=0, sample=0)
            session.add(trip)
            session.flush()
            message = req.message
        _available_slot(session, owner)
        job = queue_job(session, trip, "plan", {"message": message})
    return _queued(trip, job)


@router.post("/sample")
def open_sample(request: Request, response: Response):
    owner = _owner(request, response)
    with write_session() as session:
        _limit_saved_trips(session, owner)
        hour = time.time() - 3600
        recent_samples = session.scalar(select(func.count()).select_from(Trip).where(
            Trip.owner == owner, Trip.created_at >= hour, Trip.sample == 1,
        ))
        all_recent_samples = session.scalar(select(func.count()).select_from(Trip).where(
            Trip.created_at >= hour, Trip.sample == 1,
        ))
        if recent_samples >= JOB_LIMIT_PER_HOUR or all_recent_samples >= MAX_ACTIVE_JOBS * JOB_LIMIT_PER_HOUR:
            raise HTTPException(429, "You’ve reached the sample limit. Try again later.")
        trip = Trip(id=str(uuid.uuid4()), owner=owner, created_at=time.time(), revision=0, sample=1)
        session.add(trip)
        session.flush()
        payload, blob = sample_plan()
        publish(session, trip, {**payload, "sample": True}, blob)
    return {"thread_id": trip.id}


@router.post("/trips/recover")
def recover_trip(req: RecoveryRequest, request: Request, response: Response):
    owner = _owner(request, response)
    with write_session() as session:
        _limit_saved_trips(session, owner)
        try:
            recovered = redeem_code(session, req.code)
        except (ValueError, TypeError, AttributeError):
            raise HTTPException(422, "The old itinerary could not be recovered in this version.") from None
        if recovered is None:
            raise HTTPException(404, "Recovery code not found, expired, or already used.")
        payload, blob = recovered
        trip = Trip(id=str(uuid.uuid4()), owner=owner, created_at=time.time(), revision=0, sample=0)
        session.add(trip)
        session.flush()
        publish(session, trip, {**payload, "type": "done", "reply": None, "summary": "Recovered itinerary from an earlier version"}, blob)
    return {"thread_id": trip.id}


@router.post("/revise")
def revise_plan(req: ReviseRequest, request: Request):
    with write_session() as session:
        trip = _trip(session, req.thread_id, request)
        _no_active_job(session, trip.id)
        state = load_state(trip.id) if trip.revision else None
        if not state or state.get("trip_spec") is None:
            raise HTTPException(409, "This trip has no editable plan. Start a new trip to make changes.")
        _available_slot(session, trip.owner)
        job = queue_job(session, trip, "revise", {"message": req.message})
    return _queued(trip, job)


@router.post("/trips/{thread_id}/stops")
def revise_stop(thread_id: str, req: StopEditRequest, request: Request):
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        _no_active_job(session, trip.id)
        state = load_state(trip.id) if trip.revision else None
        if not state or state.get("trip_spec") is None:
            raise HTTPException(409, "This trip has no editable plan.")
        try:
            directive = stop_edit(state, req.day, req.activity_id, req.replace_id, req.unpin)
        except PlanningError as exc:
            raise HTTPException(422, str(exc)) from None
        _available_slot(session, trip.owner)
        job = queue_job(session, trip, "revise", {"directive": directive.model_dump(mode="json")})
    return _queued(trip, job)


@router.post("/trips/{thread_id}/edit-preview")
def queue_edit_preview(thread_id: str, req: ManualEdit | TransportPreview, request: Request):
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        _no_active_job(session, trip.id)
        if trip.revision != req.revision:
            raise HTTPException(409, "This trip has changed. Refresh it before editing again.")
        _available_slot(session, trip.owner)
        session.execute(delete(EditPreview).where(EditPreview.job_id.in_(
            select(Job.id).where(Job.trip_id == trip.id)
        )))
        job = queue_job(session, trip, "preview", req.model_dump(mode="json"))
    return _queued(trip, job)


@router.get("/trips/{thread_id}/transport-options")
def trip_transport_options(thread_id: str, day: int, side: Side, revision: int, request: Request):
    with Session(engine) as session:
        trip = _trip(session, thread_id, request)
        if trip.revision != revision:
            raise HTTPException(409, "This trip has changed. Refresh to compare the new transfer.")
        saved = session.get(Revision, (trip.id, revision))
        state = decode_state(saved.state_blob) if saved else None
    if not state or not state.get("trip_spec"):
        raise HTTPException(409, "No editable trip is available.")
    try:
        return compare_transport(state, day, side)
    except PlanningError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/trips/{thread_id}/edit-preview/{job_id}/apply")
@router.delete("/trips/{thread_id}/edit-preview/{job_id}", status_code=204)
def finish_edit_preview(thread_id: str, job_id: str, request: Request):
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        job = _no_active_job(session, trip.id)
        if job is None or job.id != job_id or job.kind != "preview" or job.base_revision != trip.revision:
            raise HTTPException(409, "This preview is out of date. Preview the change again.")
        preview = session.get(EditPreview, job_id)
        if preview is None or job.status != "completed":
            raise HTTPException(409, "There is no completed preview to apply.")
        if request.method == "POST":
            publish(session, trip, json.loads(job.result_json), preview.state_blob)
        session.delete(preview)
    return {"revision": trip.revision} if request.method == "POST" else None


@router.post("/disrupt")
def inject_disruption(req: DisruptRequest, request: Request):
    with write_session() as session:
        trip = _trip(session, req.thread_id, request)
        _no_active_job(session, trip.id)
        state = load_state(trip.id) if trip.revision else None
        if not state or state.get("trip_spec") is None:
            raise HTTPException(409, "This trip has no editable plan. Start a new trip to make changes.")
        spec = state["trip_spec"]
        if req.day and req.day > spec.duration_days:
            raise HTTPException(422, "That day is outside this trip.")
        if req.type == DisruptionType.BUDGET_CUT:
            if req.new_budget_inr >= spec.budget_inr:
                raise HTTPException(422, "Enter a lower budget to simulate a budget cut.")
        else:
            options = [d.name for d in state.get("selected_destinations", [])]
            if req.type == DisruptionType.CLOSURE:
                options.extend(a.name for activities in state.get("candidate_activities", {}).values() for a in activities)
            target = next((name for name in options if name.casefold() == req.target.casefold()), None)
            if target is None:
                raise HTTPException(422, "That place is not in the current trip.")
            req.target = target
        _available_slot(session, trip.owner)
        job = queue_job(session, trip, "disrupt", req.model_dump(mode="json", exclude={"thread_id"}))
    return _queued(trip, job)


@router.post("/trips/{thread_id}/retry")
def retry(thread_id: str, request: Request):
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        failed = _no_active_job(session, trip.id)
        if failed is None or failed.status != "failed" or failed.base_revision != trip.revision:
            raise HTTPException(409, "There is no failed run to retry for this revision.")
        _available_slot(session, trip.owner)
        job = queue_job(session, trip, failed.kind, json.loads(failed.input_json))
    return _queued(trip, job)


@router.post("/trips/{thread_id}/cancel", status_code=204)
def cancel(thread_id: str, request: Request):
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        job = latest_job(session, trip.id)
        if job is None or job.status not in ACTIVE:
            raise HTTPException(409, "This trip does not have a run to cancel.")
        cancel_job(session, job)


@router.get("/plan/{thread_id}/stream")
def stream_plan(thread_id: str, request: Request, job_id: str | None = None,
                last_event_id: Annotated[str | None, Header()] = None):
    with Session(engine) as session:
        trip = _trip(session, thread_id, request)
        job = session.get(Job, job_id) if job_id else latest_job(session, trip.id)
        if job is None or job.trip_id != trip.id:
            raise HTTPException(404, "Planning run not found.")
        cursor = int(last_event_id) if last_event_id and len(last_event_id) <= 16 and last_event_id.isascii() and last_event_id.isdecimal() else 0
        return StreamingResponse(
            stream_events(job.id, cursor), media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no", "Cache-Control": "private, no-store, no-transform"},
        )


@router.get("/itinerary/{thread_id}")
def get_itinerary(thread_id: str, request: Request):
    with Session(engine) as session:
        _trip(session, thread_id, request)
    payload = load_itinerary(thread_id)
    if payload is None:
        raise HTTPException(404, "This trip does not have a published itinerary yet.")
    return payload


@router.get("/trips")
def list_trips(request: Request):
    if _COOKIE_NAME not in request.cookies:
        return []
    owner = _owner(request)
    with Session(engine) as session:
        trips = session.scalars(select(Trip).where(Trip.owner == owner).order_by(Trip.created_at.desc()).limit(100)).all()
        listed = []
        for trip in trips:
            job = latest_job(session, trip.id)
            payload = load_itinerary(trip.id) if trip.revision else None
            cities = [d["name"] for d in (payload or {}).get("selected_destinations", [])]
            listed.append({
                "thread_id": trip.id, "title": ", ".join(cities) or "Trip in progress",
                "status": job.status if job and job.base_revision >= trip.revision else "completed",
                "trip": (payload or {}).get("trip"), "sample": bool(trip.sample),
            })
        return listed


@router.get("/trips/{thread_id}")
def trip_status(thread_id: str, request: Request):
    with Session(engine) as session:
        trip = _trip(session, thread_id, request)
        job = latest_job(session, trip.id)
        # A restored revision supersedes older job outcomes. An immediately preceding successful
        # edit may still carry a reply for browser reloads.
        if job and trip.revision > job.base_revision + (job.status == "completed"):
            job = None
        if job and job.kind == "preview" and (
            job.base_revision != trip.revision or (job.status == "completed" and session.get(EditPreview, job.id) is None)
        ):
            job = None
        return {
            "revision": trip.revision, "sample": bool(trip.sample),
            "published": load_itinerary(trip.id) if trip.revision else None,
            "job": {"id": job.id, "kind": job.kind, "status": job.status,
                    "preview_target": _preview_target(job),
                    "result": json.loads(job.result_json) if job.result_json else None} if job else None,
        }


def _preview_target(job: Job) -> dict | None:
    if job.kind != "preview":
        return None
    data = json.loads(job.input_json)
    return {"day": data["day"], "side": data["side"]} if data.get("action") == "transport" else None


@router.get("/trips/{thread_id}/revisions")
def list_revisions(thread_id: str, request: Request):
    with Session(engine) as session:
        trip = _trip(session, thread_id, request)
        rows = session.scalars(select(Revision).where(Revision.trip_id == trip.id).order_by(Revision.number.desc()).limit(40))
        return [
            {"number": row.number, "created_at": row.created_at, "summary": json.loads(row.payload_json).get("summary") or "Itinerary published"}
            for row in rows
        ]


@router.post("/trips/{thread_id}/revisions/{number}/restore")
def restore_revision(thread_id: str, number: int, request: Request):
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        _no_active_job(session, trip.id)
        row = session.get(Revision, (thread_id, number))
        if row is None:
            raise HTTPException(404, "Revision not found.")
        decode_state(row.state_blob)
        publish(session, trip, {**json.loads(row.payload_json), "summary": f"Restored revision {number}"}, row.state_blob)
        return {"revision": trip.revision}


@router.delete("/trips/{thread_id}", status_code=204)
def remove_trip(thread_id: str, request: Request):
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        _no_active_job(session, trip.id)
        delete_trip(session, trip)


@router.post("/trips/{thread_id}/share")
def create_share(thread_id: str, request: Request):
    token = secrets.token_urlsafe(32)
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        if trip.revision == 0:
            raise HTTPException(409, "Publish an itinerary before sharing.")
        session.merge(Share(trip_id=trip.id, token_hash=_hash(token), expires_at=time.time() + 7 * 86400))
    return {"token": token}


@router.delete("/trips/{thread_id}/share", status_code=204)
def revoke_share(thread_id: str, request: Request):
    with write_session() as session:
        trip = _trip(session, thread_id, request)
        share = session.get(Share, trip.id)
        if share:
            session.delete(share)


@router.get("/shared/{token}")
def shared_trip(token: str):
    with Session(engine) as session:
        _, revision = _shared_revision(session, token)
        return _shared_payload(revision)


def _shared_revision(session: Session, token: str) -> tuple[Trip, Revision]:
    if len(token) != 43 or not token.isascii():
        raise HTTPException(404, "Share link not found or expired.")
    share = session.scalar(select(Share).where(Share.token_hash == _hash(token), Share.expires_at > time.time()))
    trip = session.get(Trip, share.trip_id) if share else None
    revision = session.get(Revision, (trip.id, trip.revision)) if trip else None
    if revision is None:
        raise HTTPException(404, "Share link not found or expired.")
    return trip, revision


def _shared_payload(revision: Revision) -> dict:
    payload = json.loads(revision.payload_json)
    fields = ("itinerary", "budget", "route", "trip", "valid", "issues", "selected_destinations",
              "alternative_activities", "sample")
    return {key: payload[key] for key in fields if key in payload}


@router.post("/shared/{token}/copy", status_code=201)
def copy_shared_trip(token: str, request: Request, response: Response):
    owner = _owner(request, response)
    with write_session() as session:
        source, revision = _shared_revision(session, token)
        _limit_saved_trips(session, owner)
        original = decode_state(revision.state_blob)
        copied = initial_state("")
        for key in ("candidate_destinations", "candidate_activities", "selected_destinations", "route",
                    "budget_breakdown", "accommodation_options", "excluded_activity_ids", "stay_plan",
                    "draft_itinerary", "final_itinerary", "validation_report", "edit_locks", "optimization_score"):
            if key in original:
                copied[key] = original[key]
        spec = original.get("trip_spec")
        if spec:
            copied["trip_spec"] = spec.model_copy(update={
                "raw_input": "", "interests": [], "clarifying_question": None,
            })
        trip = Trip(id=str(uuid.uuid4()), owner=owner, created_at=time.time(), revision=0, sample=source.sample)
        session.add(trip)
        session.flush()
        publish(session, trip, {**_shared_payload(revision), "type": "done", "editable": bool(spec),
                                "summary": "Copied a shared itinerary"}, encode_state(copied))
    return {"thread_id": trip.id}


@router.get("/health")
def health():
    models = providers_status()
    planning = {"ok": "available", "configured_but_untried": "configured"}.get(models["state"], "degraded")
    return {
        "status": "ok", "models": models,
        "planning": planning,
        "tracing": LANGSMITH_TRACING, "mapbox_configured": bool(MAPBOX_API_KEY),
    }
