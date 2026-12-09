"""Run persisted jobs outside the request and publish only completed results."""

from __future__ import annotations

import asyncio
import json
import logging
import threading

from api.sse import serialize_final_state
from config import JOB_TIMEOUT_SECONDS
from llm import ModelBudget, model_budget
from models.errors import PlanningError
from models.schemas import Disruption, DisruptionType, EditDirective
from orchestration.graph import build_graph
from orchestration.state import initial_state
from services.itinerary_service import encode_state, load_state
from services.job_store import Job, claim_job, finish_job, heartbeat, record_event
from services.manual_edit import ManualEdit, preview_schedule
from services.transport_options import TransportPreview, preview_transport

logger = logging.getLogger(__name__)
_guard = threading.Lock()
_wake = threading.Event()
_stop = threading.Event()
_thread: threading.Thread | None = None


def _job_input(job: Job) -> tuple[dict, str | None]:
    data = json.loads(job.input_json)
    if job.kind == "plan":
        return initial_state(data["message"]), None

    stored = load_state(job.trip_id)
    if stored is None:
        raise PlanningError("This trip’s editable data is unavailable.", "trip_state_unavailable")
    stored.update(iteration_count=0, edit_directive=None, assistant_reply=None, replan_directives=[], replan_attempts=[])
    if job.kind == "revise":
        if "directive" in data:
            return {**stored, "edit_request": None, "edit_directive": EditDirective.model_validate(data["directive"])}, None
        return {**stored, "edit_request": data["message"]}, None

    disruption = Disruption.model_validate(data)
    stored["edit_request"] = None
    stored["final_itinerary"] = None
    if disruption.type == DisruptionType.BUDGET_CUT:
        spec = stored["trip_spec"]
        stored["trip_spec"] = spec.model_copy(update={
            "budget_inr": disruption.new_budget_inr,
            "needs_clarification": [item for item in spec.needs_clarification if item != "budget"],
        })
        return stored, "mobility_agent"  # the next node calculates the new budget

    stored["disruptions"] = [*stored.get("disruptions", []), disruption]
    return stored, "itinerary_architect"


async def _run_graph(job: Job) -> tuple[dict, bytes | None]:
    if job.kind == "preview":
        state = load_state(job.trip_id)
        if not state or not state.get("final_itinerary"):
            raise PlanningError("This trip has no editable itinerary.", "trip_state_unavailable")
        record_event(job, {"type": "step_start", "agent": "itinerary_architect"})
        data = json.loads(job.input_json)
        if data.get("action") == "transport":
            values = await asyncio.to_thread(preview_transport, state, TransportPreview.model_validate(data))
        else:
            values = await asyncio.to_thread(preview_schedule, state, ManualEdit.model_validate(data))
        record_event(job, {"type": "step_complete", "agent": "itinerary_architect", "message": "Previewed the changed days and checked the schedule."})
        payload = {"type": "done", **serialize_final_state(values)}
        return _publishable_result(job, values, payload, state["final_itinerary"], state.get("budget_breakdown"))

    graph = build_graph()
    config = {"configurable": {"thread_id": job.id}, "run_name": f"odyssey:{job.id[:8]}"}
    state, after_node = _job_input(job)
    previous = state.get("final_itinerary") or state.get("draft_itinerary")
    previous_budget = state.get("budget_breakdown")
    if after_node:
        await graph.aupdate_state(config, state, as_node=after_node)
        state = None

    async for event in graph.astream(state, config=config, stream_mode=["tasks", "updates", "custom"], version="v2"):
        mode, data = event["type"], event["data"]
        if mode == "tasks" and "input" in data and not data["name"].startswith("__"):
            record_event(job, {"type": "step_start", "agent": data["name"]})
        elif mode == "updates":
            for name, output in data.items():
                if name.startswith("__") or not isinstance(output, dict):
                    continue
                messages = output.get("agent_messages") or []
                record_event(job, {
                    "type": "step_complete", "agent": name, "message": messages[-1] if messages else "",
                    "meta": output.get("agent_meta", {}),
                })
        elif mode == "custom" and isinstance(data, dict):
            record_event(job, data)

    values = (await graph.aget_state(config)).values
    payload = {"type": "done", **serialize_final_state(values)}
    return _publishable_result(job, values, payload, previous, previous_budget)


def _publishable_result(job, values, payload, previous, previous_budget) -> tuple[dict, bytes | None]:
    directive = values.get("edit_directive")
    is_answer = job.kind == "revise" and (directive is None or directive.intent == "answer")
    if payload["itinerary"] is None or is_answer:
        return payload, None
    if any(issue["type"] == "NO_SIGHTSEEING" for issue in payload["issues"]):
        raise PlanningError(
            "Couldn’t build an itinerary with activities. Try again or change your trip constraints.",
            "no_sightseeing",
        )
    if previous:
        def stops(itinerary):
            return {item.activity_id: (item.activity_name, day.day_number, item.start_hour)
                    for day in itinerary.days for item in day.items if item.kind == "activity"}

        before, after = stops(previous), stops(values["final_itinerary"])
        budget = values.get("budget_breakdown")
        payload["changes"] = {
            "added": [item[0] for key, item in after.items() if key not in before],
            "removed": [item[0] for key, item in before.items() if key not in after],
            "rescheduled": [item[0] for key, item in after.items() if key in before and item[1:] != before[key][1:]],
            "budget_delta_inr": round(budget.total_inr - previous_budget.total_inr, 2)
            if budget and previous_budget and not (budget.unpriced_items or previous_budget.unpriced_items) else None,
        }
    return payload, encode_state(values)


async def _run_job(job: Job) -> None:
    budget = ModelBudget(JOB_TIMEOUT_SECONDS)
    token = model_budget.set(budget)
    graph_run = asyncio.create_task(_run_graph(job))

    async def renew_lease():
        while True:
            await asyncio.sleep(8)
            if not heartbeat(job):
                budget.cancel()
                graph_run.cancel()
                return

    renewal = asyncio.create_task(renew_lease())
    try:
        payload, blob = await asyncio.wait_for(graph_run, timeout=JOB_TIMEOUT_SECONDS)
        finish_job(job, payload, blob)
    except asyncio.CancelledError:
        graph_run.cancel()
    except PlanningError as exc:
        finish_job(job, {"type": "error", "code": exc.code, "message": str(exc)})
    except TimeoutError:
        finish_job(job, {"type": "error", "code": "timeout", "message": "Planning took too long. You can retry this run."})
    except Exception as exc:
        logger.error("Planning job %s failed with %s", job.id, type(exc).__name__)
        finish_job(job, {"type": "error", "code": "run_failed", "message": "This run could not finish. You can retry it."})
    finally:
        budget.cancel()
        model_budget.reset(token)
        renewal.cancel()
        await asyncio.gather(renewal, return_exceptions=True)


def _work() -> None:
    while not _stop.is_set():
        try:
            job = claim_job()
            if job:
                asyncio.run(_run_job(job))
                continue
        except Exception as exc:
            logger.error("Worker could not process the queue: %s", type(exc).__name__)
        _wake.wait(1)
        _wake.clear()


def start_worker() -> None:
    global _thread
    with _guard:
        if _thread is None or not _thread.is_alive():
            _stop.clear()
            _thread = threading.Thread(target=_work, name="odyssey-planning", daemon=True)
            _thread.start()
        _wake.set()


def stop_worker() -> None:
    _stop.set()
    _wake.set()
