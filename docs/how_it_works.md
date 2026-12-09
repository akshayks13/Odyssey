# How Odyssey works

## Request and plan lifecycle

The browser calls the Next.js API route on the same origin. That route forwards the request, ownership cookie, and event cursor to FastAPI. The backend assigns a random trip ID and associates it with the hash of a private browser cookie. Creating a view-only link grants separate access to the published itinerary.

![Odyssey planning architecture showing requests, progress streaming, SQLite, all seven agents, the Critic feedback loop, provider tools, and publishing outcomes](odyssey-planning-architecture.svg)

The plan or edit API persists the job before replying. The worker claims it with a lease and writes progress events to SQLite. A browser refresh can recover the queued or running job through the status endpoint, and the event stream replays persisted events. A worker restart can reclaim an expired lease. A resumed job reruns from its original request and last published revision.

Only a completed plan or edit publishes a revision. The itinerary, editable planner state, terminal event, and revision number commit together. A failed job leaves the previously published revision available and can be retried. A clarifying reply is attached to the job. A response to a trip question can leave the revision number unchanged.

| Record | Data |
| --- | --- |
| Trip | Owner, current revision, and sample flag |
| Job | Original request or edit, base revision, run status, and terminal result |
| Job event | Tool names, progress, and client-ready summaries |
| Revision | Itinerary payload and validated JSON planner state |
| Share | Hash of a revocable view-only token and expiry |

## Planning pipeline

| Stage | Responsibility |
| --- | --- |
| Trip Analyst | Interpret the request, identify missing destinations, and fill in explicitly reported assumptions. |
| Destination Discovery | Rank places, apply exclusions, and obtain suggestions for each selected stop. |
| Mobility | Find a stop order using weighted A*, honor an explicit final city or one-way request, and price estimated transport on each leg’s date. |
| Budget | Price rooms and nights, meals, local transport, and candidate activities. Keep unknown costs separate. |
| Itinerary Architect | Allocate dated days, reserve travel windows, and schedule activities and meals with OR-Tools. A pinned activity is a required solver input. |
| Critic | Check cost, routing, and schedule constraints. Send an unresolved issue back to a relevant specialist within a bounded number of passes. |
| Edit Router | Interpret a change or a question, apply validated edits, and re-enter the pipeline at the first affected stage. |

LangGraph checkpoints are scoped to one job while it runs. SQLite stores the application state used to resume future edits. The app publishes the Critic’s final output, including unresolved issues when a best-effort plan is feasible enough to display. An unschedulable explicit pin or a trip with no usable destination returns a clear error and preserves any previous revision.

The analyst passes specific interests to discovery, and the scheduler prioritises matching stops. The itinerary lists interests that remain unscheduled. Pinning or swapping a stop uses stored candidate data and requests a schedule revision through the same worker. The publish step records added, removed, and rescheduled stops. It shows an estimated cost change when both budgets are complete.

Transport comparison looks up estimates for a single saved transfer and uses the same time buffers as the scheduler. A transport preview recalculates that day and the trip budget while keeping the other days and reserved stays intact. Applying it saves a new revision and remembers the chosen mode for that leg.

## Data sources and estimates

- **Gemini** interprets requests and supplies most place, hotel, attraction, and rail or air suggestions. Optional Groq is a fallback. These responses can be incomplete or wrong. Odyssey labels them as estimates and validates their shape and numeric bounds before use.
- **Geocoding and driving** use optional Mapbox, with Nominatim and OSRM as fallbacks. MapLibre displays an approximate stop overview. Local travel times between sights use geographic estimates.
- **Weather** uses Open-Meteo. The UI distinguishes forecasts from historical observations. Only forecast weather affects automatic rain-aware scheduling.
- **Costs** are in INR. Road prices and local travel allowances are estimates. Unknown attraction fees, accommodation, and route costs are listed separately from the subtotal.

## HTTP entry points

| Route | Purpose |
| --- | --- |
| `POST /api/plan` | Start a trip or answer a persisted clarification. |
| `POST /api/sample` | Copy the historical example to the current browser. |
| `GET /api/trips` | List the browser’s saved trips. |
| `GET /api/trips/{id}` | Get the published revision and latest job status. |
| `GET /api/plan/{id}/stream?job_id={job}` | Read a job’s events. Reconnect with `Last-Event-ID`. |
| `POST /api/revise` or `POST /api/disrupt` | Queue a proposed edit or a simulated disruption. |
| `GET /api/trips/{id}/transport-options` | Compare the current transfer and alternative estimates for a day and revision. |
| `POST /api/trips/{id}/edit-preview` | Preview a schedule edit or transport switch against the published revision. |
| `POST /api/trips/{id}/retry` | Retry the latest failed run against the same revision. |
| `GET /api/trips/{id}/revisions` | Inspect history and select a revision to restore. |
| `POST /api/trips/{id}/share` | Create an expiring read-only link. |
| `GET /api/health` | Check application health and provider status. |
