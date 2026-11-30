"""Operator-assisted private recovery for trips created before browser ownership."""

from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import time

from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from sqlalchemy import Column, Float, String, select
from sqlalchemy.orm import Session

from services.itinerary_service import Base, STATE_FORMAT, STATE_MODEL_TYPES, SavedItinerary, SavedState, decode_state, encode_state, engine
from services.job_store import Trip, init_storage, write_session


class RecoveryCode(Base):
    __tablename__ = "legacy_recovery_codes"

    trip_id = Column(String, primary_key=True)
    code_hash = Column(String, nullable=False, unique=True)
    expires_at = Column(Float, nullable=False)
    used_at = Column(Float)


def _digest(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def issue_code(thread_id: str) -> str:
    code = secrets.token_urlsafe(32)
    with write_session() as session:
        if session.get(Trip, thread_id) or session.get(SavedItinerary, thread_id) is None:
            raise ValueError("No recoverable legacy itinerary with that ID.")
        previous = session.get(RecoveryCode, thread_id)
        if previous and previous.used_at:
            raise ValueError("This itinerary has already been recovered.")
        session.merge(RecoveryCode(trip_id=thread_id, code_hash=_digest(code), expires_at=time.time() + 3600))
    return code


def redeem_code(session: Session, code: str) -> tuple[dict, bytes] | None:
    record = session.scalar(select(RecoveryCode).where(RecoveryCode.code_hash == _digest(code)))
    if record is None or record.used_at or record.expires_at < time.time():
        return None
    payload_row = session.get(SavedItinerary, record.trip_id)
    state_row = session.get(SavedState, record.trip_id)
    if payload_row is None:
        return None
    payload = json.loads(payload_row.payload_json)
    values = {}
    if state_row and state_row.state_type == "msgpack":
        # Restrict recovery to known application models and the legacy binary format.
        storage = JsonPlusSerializer(allowed_msgpack_modules=STATE_MODEL_TYPES)
        values = storage.loads_typed((state_row.state_type, state_row.state_blob))
    elif state_row and state_row.state_type == STATE_FORMAT:
        values = decode_state(state_row.state_blob)
    if values.get("trip_spec") is None:
        payload["editable"] = False
    blob = encode_state(values)
    decode_state(blob)
    record.used_at = time.time()
    return payload, blob


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a private recovery code for a legacy Odyssey itinerary.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="List recoverable itinerary IDs")
    group.add_argument("--trip", help="Generate a one-time code for the given itinerary ID")
    args = parser.parse_args()
    init_storage()
    if args.list:
        with Session(engine) as session:
            rows = session.execute(
                select(SavedItinerary.thread_id, SavedItinerary.updated_at)
                .outerjoin(Trip, Trip.id == SavedItinerary.thread_id)
                .outerjoin(RecoveryCode, RecoveryCode.trip_id == SavedItinerary.thread_id)
                .where(Trip.id.is_(None), RecoveryCode.used_at.is_(None))
                .order_by(SavedItinerary.updated_at.desc())
            )
            for thread_id, updated_at in rows:
                print(thread_id, updated_at)
        return
    try:
        print(issue_code(args.trip))
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
