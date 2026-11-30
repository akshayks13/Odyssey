"""SQLite storage for published itineraries and their validated planner input."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import Column, DateTime, Float, LargeBinary, String, Text, create_engine, event
from sqlalchemy.orm import Session, declarative_base

from config import BACKEND_DIR, DB_PATH
from models import schemas
from orchestration.state import TripState

logger = logging.getLogger(__name__)
engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"timeout": 10})
Base = declarative_base()
_STATE_SCHEMA = TypeAdapter(TripState)
STATE_FORMAT = "odyssey-json-v1"
STATE_MODEL_TYPES = [
    (schemas.__name__, name) for name, value in vars(schemas).items()
    if isinstance(value, type) and value.__module__ == schemas.__name__
]


@event.listens_for(engine, "connect")
def _sqlite_options(connection, _record):
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA journal_mode=WAL")


class SavedItinerary(Base):
    __tablename__ = "itineraries"

    thread_id = Column(String, primary_key=True)
    payload_json = Column(Text, nullable=False)
    score = Column(Float, default=0.0)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class SavedState(Base):
    __tablename__ = "states"

    thread_id = Column(String, primary_key=True)
    state_type = Column(String, nullable=False)
    state_blob = Column(LargeBinary, nullable=False)


def encode_state(values: TripState) -> bytes:
    return _STATE_SCHEMA.dump_json(values, exclude={"agent_messages", "agent_meta"})


def decode_state(blob: bytes) -> TripState:
    return _STATE_SCHEMA.validate_json(blob)


def write_plan(session: Session, thread_id: str, payload: dict, blob: bytes) -> None:
    session.merge(SavedItinerary(
        thread_id=thread_id,
        payload_json=json.dumps(payload, default=str, allow_nan=False),
        score=payload.get("score") or 0.0,
        updated_at=datetime.now(timezone.utc),
    ))
    session.merge(SavedState(thread_id=thread_id, state_type=STATE_FORMAT, state_blob=blob))


def save_plan(thread_id: str, payload: dict, values: TripState) -> None:
    with Session(engine) as session, session.begin():
        write_plan(session, thread_id, payload, encode_state(values))


def load_itinerary(thread_id: str) -> dict | None:
    with Session(engine) as session:
        row = session.get(SavedItinerary, thread_id)
        if row is None:
            return None
        try:
            return json.loads(row.payload_json)
        except json.JSONDecodeError:
            logger.warning("Invalid itinerary JSON for trip %s", thread_id)
            return None


def load_state(thread_id: str) -> TripState | None:
    with Session(engine) as session:
        row = session.get(SavedState, thread_id)
        if row is None or row.state_type != STATE_FORMAT:
            return None
        try:
            return decode_state(row.state_blob)
        except ValidationError:
            logger.warning("Invalid saved state for trip %s", thread_id)
            return None


def sample_plan() -> tuple[dict, bytes]:
    from api.sse import serialize_final_state

    sample = json.loads((BACKEND_DIR / "sample_trip.json").read_text(encoding="utf-8"))
    state = _STATE_SCHEMA.validate_python(sample["state"])
    activities = {a.id: a for options in state.get("candidate_activities", {}).values() for a in options}
    for key in ("draft_itinerary", "final_itinerary"):
        for day in state[key].days:
            for item in day.items:
                if activity := activities.get(item.activity_id):
                    item.coordinates = activity.coordinates
    return {**sample["payload"], **serialize_final_state(state)}, encode_state(state)
