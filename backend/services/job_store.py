"""Durable trip ownership, jobs, events, and published revisions."""

from __future__ import annotations

import json
import time
import uuid
from contextlib import contextmanager

from sqlalchemy import Column, Float, ForeignKey, Index, Integer, LargeBinary, String, Text, delete, func, select, text
from sqlalchemy.orm import Session

from services.itinerary_service import Base, SavedItinerary, SavedState, engine, write_plan

ACTIVE = ("queued", "running")
LEASE_SECONDS = 30
MAX_JOB_ATTEMPTS = 3


class Trip(Base):
    __tablename__ = "trips"

    id = Column(String, primary_key=True)
    owner = Column(String, nullable=False, index=True)
    created_at = Column(Float, nullable=False)
    revision = Column(Integer, nullable=False, default=0)
    sample = Column(Integer, nullable=False, default=0)


class Job(Base):
    __tablename__ = "trip_jobs"

    id = Column(String, primary_key=True)
    trip_id = Column(ForeignKey("trips.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String, nullable=False, index=True)
    kind = Column(String, nullable=False)
    input_json = Column(Text, nullable=False)
    created_at = Column(Float, nullable=False, index=True)
    attempt = Column(Integer, nullable=False, default=0)
    lease_token = Column(String)
    lease_until = Column(Float)
    result_json = Column(Text)
    base_revision = Column(Integer, nullable=False)

    __table_args__ = (
        Index("ux_one_active_job_per_trip", "trip_id", unique=True, sqlite_where=text("status IN ('queued', 'running')")),
    )


class JobEvent(Base):
    __tablename__ = "trip_job_events"

    id = Column(Integer, primary_key=True)
    job_id = Column(ForeignKey("trip_jobs.id", ondelete="CASCADE"), nullable=False, index=True)
    payload_json = Column(Text, nullable=False)


class Revision(Base):
    __tablename__ = "trip_revisions"

    trip_id = Column(ForeignKey("trips.id", ondelete="CASCADE"), primary_key=True)
    number = Column(Integer, primary_key=True)
    created_at = Column(Float, nullable=False)
    payload_json = Column(Text, nullable=False)
    state_blob = Column(LargeBinary, nullable=False)


class Share(Base):
    __tablename__ = "trip_shares"

    trip_id = Column(ForeignKey("trips.id", ondelete="CASCADE"), primary_key=True)
    token_hash = Column(String, nullable=False, unique=True)
    expires_at = Column(Float, nullable=False)


class EditPreview(Base):
    __tablename__ = "trip_edit_previews"

    job_id = Column(ForeignKey("trip_jobs.id", ondelete="CASCADE"), primary_key=True)
    state_blob = Column(LargeBinary, nullable=False)


def init_storage() -> None:
    with engine.begin() as connection:
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        version = connection.exec_driver_sql("PRAGMA user_version").scalar_one()
        if version in (0, 1):
            Base.metadata.create_all(connection)
            connection.exec_driver_sql("PRAGMA user_version=2")
        elif version != 2:
            raise RuntimeError(f"Unsupported Odyssey database schema {version}")


@contextmanager
def write_session():
    with Session(engine, expire_on_commit=False) as session, session.begin():
        session.execute(text("BEGIN IMMEDIATE"))
        yield session


def _json(value):
    return json.dumps(value, default=str, allow_nan=False)


def owned_trip(session: Session, trip_id: str, owner: str) -> Trip | None:
    return session.scalar(select(Trip).where(Trip.id == trip_id, Trip.owner == owner))


def latest_job(session: Session, trip_id: str) -> Job | None:
    return session.scalar(select(Job).where(Job.trip_id == trip_id).order_by(Job.created_at.desc(), Job.id.desc()).limit(1))


def queue_job(session: Session, trip: Trip, kind: str, data: dict) -> Job:
    job = Job(
        id=str(uuid.uuid4()), trip_id=trip.id, kind=kind, input_json=_json(data),
        status="queued", created_at=time.time(), base_revision=trip.revision,
    )
    session.add(job)
    return job


def job_counts(session: Session, owner: str, cutoff: float) -> tuple[int, int, int]:
    recent = session.scalar(select(func.count()).select_from(Job).join(Trip).where(Trip.owner == owner, Job.created_at >= cutoff))
    active = session.scalar(select(func.count()).select_from(Job).where(Job.status.in_(ACTIVE)))
    global_recent = session.scalar(select(func.count()).select_from(Job).where(Job.created_at >= cutoff))
    return recent, active, global_recent


def event_row(session: Session, job_id: str, payload: dict) -> None:
    session.add(JobEvent(job_id=job_id, payload_json=_json(payload)))


def claim_job() -> Job | None:
    now = time.time()
    with write_session() as session:
        job = session.scalar(
            select(Job).where((Job.status == "queued") | ((Job.status == "running") & (Job.lease_until < now)))
            .order_by(Job.created_at).limit(1)
        )
        if job is None:
            return None
        if job.attempt >= MAX_JOB_ATTEMPTS:
            payload = {"type": "error", "message": "Planning was interrupted. You can retry this run.", "code": "interrupted"}
            _complete(session, job, "failed", payload)
            return None
        job.status = "running"
        job.attempt += 1
        job.lease_until = now + LEASE_SECONDS
        job.lease_token = uuid.uuid4().hex
        event_row(session, job.id, {"type": "init", "thread_id": job.trip_id, "attempt": job.attempt})
        return job


def _running_job(session: Session, job: Job) -> Job | None:
    return session.scalar(select(Job).where(Job.id == job.id, Job.lease_token == job.lease_token, Job.status == "running"))


def heartbeat(job: Job) -> bool:
    with write_session() as session:
        live = _running_job(session, job)
        if live is None:
            return False
        live.lease_until = time.time() + LEASE_SECONDS
        return True


def record_event(job: Job, payload: dict) -> None:
    with write_session() as session:
        if _running_job(session, job) is not None:
            event_row(session, job.id, payload)


def _complete(session: Session, job: Job, status: str, payload: dict) -> None:
    job.status = status
    job.lease_until = None
    job.lease_token = None
    job.result_json = _json(payload)
    event_row(session, job.id, payload)


def publish(session: Session, trip: Trip, payload: dict, blob: bytes) -> None:
    trip.revision += 1
    write_plan(session, trip.id, payload, blob)
    session.add(Revision(
        trip_id=trip.id, number=trip.revision, created_at=time.time(), payload_json=_json(payload), state_blob=blob,
    ))


def finish_job(job: Job, payload: dict, blob: bytes | None = None) -> None:
    with write_session() as session:
        live = _running_job(session, job)
        if live is None:
            return
        trip = session.get(Trip, live.trip_id)
        if payload["type"] == "error":
            _complete(session, live, "failed", payload)
            return
        if trip.revision != live.base_revision:
            _complete(session, live, "failed", {"type": "error", "message": "The trip changed during this run.", "code": "revision_conflict"})
            return
        if blob is not None:
            if live.kind == "preview":
                session.add(EditPreview(job_id=job.id, state_blob=blob))
            else:
                publish(session, trip, payload, blob)
        status = "needs_input" if payload.get("itinerary") is None and payload.get("reply") else "completed"
        _complete(session, live, status, payload)


def cancel_job(session: Session, job: Job) -> None:
    _complete(session, job, "failed", {
        "type": "error", "code": "cancelled", "message": "This run was cancelled. You can retry it when you’re ready.",
    })


def read_events(job_id: str, after: int) -> tuple[list[tuple[int, str]], bool]:
    with Session(engine) as session:
        job = session.get(Job, job_id)
        if job is None:
            return [], True
        events = session.execute(
            select(JobEvent.id, JobEvent.payload_json).where(JobEvent.job_id == job_id, JobEvent.id > after).order_by(JobEvent.id).limit(100)
        ).all()
        return [(row.id, row.payload_json) for row in events], job.status not in ACTIVE and len(events) < 100


def delete_trip(session: Session, trip: Trip) -> None:
    session.execute(delete(SavedItinerary).where(SavedItinerary.thread_id == trip.id))
    session.execute(delete(SavedState).where(SavedState.thread_id == trip.id))
    session.delete(trip)
