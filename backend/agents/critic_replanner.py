"""Critic & Replanner — validate the draft and route one specialist if invalid.

Role: coordinator. Does not rewrite the itinerary itself. Max 3 replan loops.
Never restarts Trip Analyst.

Decides: which specialist to re-invoke (destination / mobility / budget /
architect) for the cheapest-damage repair.

Computes: budget, schedule, empty-day, long-transfer, weather, closure, and transport
checks; severity sort. A day with nothing left to see, a hop that is too long, or a hop with no route goes
back to Destination with the reason (a city with no hotel after a retry too, told not to pick it again).
A trip that is all travel, a long road trip to get there, or a budget mostly spent on fares goes to Mobility. An issue that is still there after the agent it
went to already retried is not sent again. On the last allowed pass, returns a
best-effort plan.

Tools the model can call: `check_weather_disruptions`, `check_transport_disruptions`, to verify
a reported event. The code uses `validate_budget` and `check_schedule_conflicts`. The JSON
reply is the replan directive.
"""
from __future__ import annotations

from config import MAX_REPLAN_ITERATIONS
from algorithms.optimizer import compute_score, infer_archetype
from llm import agent_trace
from models.schemas import (
    AgentConflict,
    Disruption,
    DisruptionType,
    EditLocks,
    IssueSeverity,
    ReplanDirective,
    ValidationIssue,
    ValidationReport,
)
from orchestration.state import TripState
from tools.budget_validator import validate_budget
from tools.schedule_validator import check_schedule_conflicts

_SEVERITY_ORDER = {IssueSeverity.HIGH: 0, IssueSeverity.MEDIUM: 1, IssueSeverity.LOW: 2}

_DISRUPTION_TARGET_AGENT = {
    DisruptionType.WEATHER: "destination_agent",
    DisruptionType.CLOSURE: "destination_agent",
    DisruptionType.TRANSPORT: "mobility_agent",
    DisruptionType.BUDGET_CUT: "budget_agent",
}

# Plan-quality problems worth another look at the cities while a plan is first built. An edit is not a
# reason to re-pick them: the traveller asked for one change.
_ONLY_WHILE_PLANNING = {"LEISURE_DAY", "TRAVEL_OVERLOAD", "ALL_TRAVEL", "NO_SIGHTSEEING", "NO_BASE"}

_DISRUPTION_ISSUE_TYPE = {
    DisruptionType.WEATHER: "WEATHER",
    DisruptionType.CLOSURE: "CLOSURE",
    DisruptionType.TRANSPORT: "TRANSPORT",
}


def critic_replanner_node(state: TripState) -> dict:
    itinerary = state.get("draft_itinerary")
    budget = state.get("budget_breakdown")
    disruptions: list[Disruption] = state.get("disruptions", [])
    iteration = state.get("iteration_count", 0)

    issues: list[ValidationIssue] = []

    spec = state.get("trip_spec")
    active_cuts = [d.new_budget_inr for d in disruptions if d.type == DisruptionType.BUDGET_CUT and d.new_budget_inr]
    effective_ceiling = min(active_cuts) if active_cuts else (budget.ceiling_inr if budget else None)
    if active_cuts and spec:
        effective_ceiling = min(spec.budget_inr, effective_ceiling)
        spec = spec.model_copy(update={"budget_inr": effective_ceiling})

    if budget and effective_ceiling is not None:
        b_check = validate_budget.invoke({"total_inr": budget.total_inr, "ceiling_inr": effective_ceiling})
        if b_check["within_budget"] and budget.ceiling_inr != effective_ceiling:
            issues.append(ValidationIssue(type="BUDGET_CEILING", message="Update the displayed budget ceiling.", target_agent="budget_agent"))
        if not b_check["within_budget"]:
            route_cost = state["route"].total_cost_inr if state.get("route") else 0.0
            transport_heavy = route_cost >= 0.4 * effective_ceiling  # hotels and food cannot be cut enough: change how they travel
            issues.append(
                ValidationIssue(
                    type="BUDGET",
                    severity=IssueSeverity.HIGH,
                    message=f"Over budget by ₹{b_check['over_by_inr']:.0f}"
                    + (f"; transport alone is ₹{route_cost:.0f} of the ₹{effective_ceiling:.0f} budget, so use cheaper modes" if transport_heavy else ""),
                    target_agent="mobility_agent" if transport_heavy else "budget_agent",
                )
            )

    if itinerary:
        sched_check = check_schedule_conflicts.invoke({"days": [d.model_dump() for d in itinerary.days]})
        for issue in sched_check["issues"]:
            issues.append(
                ValidationIssue(
                    type="SCHEDULE_CONFLICT",
                    day=issue["day"],
                    severity=IssueSeverity.MEDIUM,
                    message=issue["message"],
                    target_agent="itinerary_architect",
                )
            )

    locks: EditLocks = state.get("edit_locks") or EditLocks()
    if itinerary:  # a night with no hotel means the hotel lookup failed; Budget retries it
        already_retried = bool((state.get("replan_directives") or [None])[-1] and state["replan_directives"][-1].constraints.get("issue") == "NO_HOTEL")
        for city in dict.fromkeys(d.destination for d in itinerary.days[:-1] if d.overnight_hotel is None):
            if already_retried and not (spec and spec.constraints.fixed_base):
                issues.append(
                    ValidationIssue(
                        type="NO_BASE",
                        severity=IssueSeverity.HIGH,
                        message=f"No hotel could be found in {city}, even after looking again: choose a nearby place with hotels as the base instead.",
                        target_agent="destination_agent",
                        avoid=[city],
                    )
                )
            else:
                issues.append(
                    ValidationIssue(
                        type="NO_HOTEL",
                        severity=IssueSeverity.HIGH,
                        message=f"No hotel found for {city}.",
                        target_agent="budget_agent",
                    )
                )
    route = state.get("route")
    if itinerary:
        scheduled_days = [day for day in itinerary.days if day.day_number not in locks.free_days]
        if scheduled_days and not any(item.kind == "activity" for day in itinerary.days for item in day.items):
            all_travel = all(day.kind == "travel" for day in scheduled_days)
            issues.append(
                ValidationIssue(
                    type="ALL_TRAVEL" if all_travel else "NO_SIGHTSEEING",
                    severity=IssueSeverity.MEDIUM,
                    message=(
                        "Getting there and back takes all the time: not a single sight fits. Add days, or choose a faster way to travel."
                        if all_travel else "No activities could be scheduled for this trip."
                    ),
                    target_agent="mobility_agent" if all_travel else "destination_agent",
                )
            )
        else:
            for day in scheduled_days:
                if day.kind != "leisure":
                    continue
                issues.append(
                    ValidationIssue(
                        type="LEISURE_DAY",
                        day=day.day_number,
                        severity=IssueSeverity.MEDIUM,
                        message=f"Day {day.day_number} in {day.destination} has nothing left to see — too few sights for the days there.",
                        target_agent="destination_agent",
                    )
                )
    if route and spec:
        origin = (spec.origin_city or "").strip().lower()
        for leg in [route.legs[0] if route.legs else None, route.return_leg]:
            if leg and origin and origin in (leg.origin.lower(), leg.destination.lower()) and leg.mode.value == "road" \
                    and leg.duration_hours > spec.constraints.max_daily_travel_hours and locks.preferred_mode != "road":
                issues.append(
                    ValidationIssue(
                        type="LONG_ROAD_TRIP",
                        severity=IssueSeverity.MEDIUM,
                        message=f"{leg.origin} → {leg.destination} is {leg.duration_hours:.0f}h by road; a flight or train may be better.",
                        target_agent="mobility_agent",
                    )
                )
        for leg in [*route.legs, route.return_leg]:
            if leg and (not leg.available or leg.source == "unavailable"):  # no road between them, and no flight or train was found either
                between_stops = leg.origin.strip().lower() != origin and leg.destination.strip().lower() != origin
                issues.append(
                    ValidationIssue(
                        type="NO_ROUTE",
                        severity=IssueSeverity.HIGH,
                        message=f"No route was found between {leg.origin} and {leg.destination}: pick stops that can be reached from each other.",
                        target_agent="destination_agent",
                        avoid=[leg.destination] if between_stops else [],
                    )
                )
                break
        for leg in route.legs:
            if leg.available and leg.origin.strip().lower() != origin and leg.mode.value != "air" and leg.duration_hours > spec.constraints.max_daily_travel_hours:
                issues.append(
                    ValidationIssue(
                        type="TRAVEL_OVERLOAD",
                        severity=IssueSeverity.MEDIUM,
                        message=(
                            f"{leg.origin} → {leg.destination} takes {leg.duration_hours:.1f}h by {leg.mode.value}, "
                            f"over the {spec.constraints.max_daily_travel_hours:.0f}h a day limit."
                        ),
                        target_agent="destination_agent",
                    )
                )

    if itinerary and spec:
        if len(itinerary.days) != spec.duration_days:
            issues.append(ValidationIssue(type="TRIP_LENGTH", severity=IssueSeverity.HIGH,
                                          message="The schedule does not cover every requested day.", target_agent="itinerary_architect"))
        for day in itinerary.days:
            transfers = [leg for leg in (day.travel_leg, day.departure_leg) if leg and leg.available]
            travel_hours = sum(leg.duration_hours + (0.5 if leg.mode.value == "road" else 1.5) for leg in transfers)
            if travel_hours > 15:
                issues.append(ValidationIssue(type="TRAVEL_WINDOW", day=day.day_number, severity=IssueSeverity.HIGH,
                                              message=f"Day {day.day_number} needs about {travel_hours:.1f} hours for travel and transfers.",
                                              target_agent="mobility_agent"))

    for event in disruptions:
        issue_type = _DISRUPTION_ISSUE_TYPE.get(event.type)
        if issue_type is None or not itinerary:
            continue
        target = event.target.casefold()
        days = [day for day in itinerary.days if event.day is None or event.day == day.day_number]
        agent = _DISRUPTION_TARGET_AGENT[event.type]
        if event.type == DisruptionType.TRANSPORT:
            affected = [leg for day in days for leg in (day.travel_leg, day.departure_leg)
                        if leg and target in {leg.origin.casefold(), leg.destination.casefold()}]
            unresolved = any(leg.available and not leg.reason for leg in affected)
        elif event.day is not None:
            agent = "itinerary_architect"
            if event.type == DisruptionType.WEATHER:
                unresolved = any(day.destination.casefold() == target and "Simulated rain" not in (day.note or "") and day.kind == "sightseeing" for day in days)
            else:
                unresolved = any(
                    (day.destination.casefold() == target and day.kind == "sightseeing")
                    or any(item.activity_name.casefold() == target for item in day.items)
                    for day in days
                )
        else:
            unresolved = any(
                day.destination.casefold() == target or any(item.activity_name.casefold() == target for item in day.items)
                for day in days
            )
        if unresolved:
            issues.append(ValidationIssue(
                type=issue_type, day=event.day, severity=IssueSeverity.HIGH,
                message=f"{event.target}: {event.description}", target_agent=agent,
            ))

    valid = not issues
    score = itinerary.optimization_score if itinerary else 0.0
    if itinerary and spec and itinerary.score_breakdown:
        bits = itinerary.score_breakdown
        scored = compute_score(
            preference_satisfaction=bits["preference_satisfaction"],
            activity_quality=bits["activity_quality"],
            route_efficiency=bits["route_efficiency"],
            budget_efficiency=bits["budget_efficiency"],
            travel_burden=bits["travel_burden_penalty"],
            constraint_violations=min(1.0, 0.15 * len(issues)),
            archetype=infer_archetype(spec.preferences.as_dict(), spec.budget_inr, spec.travellers),
        )
        score = scored["total"]
        itinerary = itinerary.model_copy(update={"optimization_score": score, "score_breakdown": scored["breakdown"]})
    report = ValidationReport(valid=valid, issues=issues, score=score)

    conflicts = list(state.get("conflicts", []))
    if budget and not budget.is_within_budget and state.get("selected_destinations"):
        top_dest = max(state["selected_destinations"], key=lambda d: d.preference_score, default=None)
        if top_dest:
            conflicts.append(
                AgentConflict(
                    subject=top_dest.name,
                    claims={
                        "destination_agent": f"{top_dest.name} preference score {top_dest.preference_score:.2f}",
                        "budget_agent": f"Budget over by ₹{budget.over_budget_by_inr:.0f}",
                    },
                    resolution="Critic routes to budget_agent for cheapest-damage repair (hotel/activity trade-off)",
                )
            )

    replan_directives: list[ReplanDirective] = []
    final_itinerary = None
    remaining_disruptions = [event for event in disruptions if event.type != DisruptionType.BUDGET_CUT]

    is_last_allowed_pass = (iteration + 1) >= MAX_REPLAN_ITERATIONS

    previous = (state.get("replan_directives") or [None])[-1]
    attempts = list(state.get("replan_attempts", []))
    legacy_retry = previous.constraints.get("issue") if previous and not attempts else None
    editing = state.get("edit_directive") is not None

    def issue_key(issue):
        return f"{issue.type}|{issue.target_agent}|{issue.day}|{issue.message}"

    actionable = [
        issue for issue in issues
        if issue_key(issue) not in attempts and issue.type != legacy_retry
        and not (editing and issue.type in _ONLY_WHILE_PLANNING)
    ]

    if valid:
        final_itinerary = itinerary
        message = "Critic: itinerary valid — no violations detected."
    elif is_last_allowed_pass:
        final_itinerary = itinerary  # best-effort plan after exhausting replan budget
        message = (
            f"Critic: max iterations ({MAX_REPLAN_ITERATIONS}) reached with {len(issues)} "
            "unresolved issue(s) — returning best-effort plan."
        )
    elif not actionable:
        final_itinerary = itinerary
        message = f"Critic: {len(issues)} issue(s) remain after a retry — returning the plan as it stands."
    else:
        # What the traveller reported (a closure, a storm, a strike) comes first; then by severity.
        issues_sorted = sorted(actionable, key=lambda i: (i.type not in _DISRUPTION_ISSUE_TYPE.values(), _SEVERITY_ORDER.get(i.severity, 1)))
        top_issue = issues_sorted[0]
        target = top_issue.target_agent or "itinerary_architect"
        attempts.append(issue_key(top_issue))
        replan_directives.append(ReplanDirective(
            target_agent=target, reason=top_issue.message, constraints={"issue": top_issue.type, "avoid": top_issue.avoid},
        ))
        message = (
            f"Critic: found {len(issues)} issue(s), routing {top_issue.type} to {target} "
            f"(pass {iteration + 1}/{MAX_REPLAN_ITERATIONS})."
        )

    return {
        "validation_report": report,
        "trip_spec": spec,
        "optimization_score": score,
        "replan_attempts": attempts,
        "replan_directives": replan_directives,
        "iteration_count": iteration + 1,
        "conflicts": conflicts,
        "final_itinerary": final_itinerary,
        "disruptions": remaining_disruptions,
        "edit_request": None,
        "agent_meta": agent_trace(
            algorithms=["budget / schedule / route validation"],
            note=("valid" if valid else f"{len(issues)} issue(s): " + ", ".join(dict.fromkeys(i.type for i in issues))),
        ),
        "agent_messages": [message],
    }
