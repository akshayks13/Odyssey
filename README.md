<p align="center">
  <img src="frontend/app/icon.svg" width="88" height="88" alt="">
</p>

<h1 align="center">Odyssey</h1>

<p align="center">Turn a trip idea into an editable day-by-day itinerary with a map, suggested stays, and an estimated budget.</p>

<p align="center">
  <a href="#run-locally">Run locally</a> · <a href="#screenshots">Screenshots</a> · <a href="#how-it-works">How it works</a>
</p>

## Screenshots

<p align="center">
  <a href="docs/screenshots/odyssey-home.png"><img src="docs/screenshots/previews/odyssey-home.webp" width="336" title="Trip planner" alt="Odyssey homepage with a wide trip prompt and example trips"></a>
  <a href="docs/screenshots/odyssey-trip.png"><img src="docs/screenshots/previews/odyssey-trip.webp" width="336" title="Sample itinerary" alt="Odyssey sample itinerary showing Planning progress, Today view, and Trip check"></a>
  <br><br>
  <a href="docs/screenshots/01-planning-progress.png"><img src="docs/screenshots/previews/01-planning-progress.webp" width="336" title="Planning progress" alt="Planner stages with completion, tool, and model details"></a>
  <a href="docs/screenshots/04-planning-review-and-today.png"><img src="docs/screenshots/previews/04-planning-review-and-today.webp" width="336" title="Planning review and day preview" alt="Itinerary showing the planning review and daily travel details"></a>
  <br><br>
  <a href="docs/screenshots/02-route-map.png"><img src="docs/screenshots/previews/02-route-map.webp" width="336" title="Route map" alt="Interactive route map with a day filter and selectable stops"></a>
  <a href="docs/screenshots/03-day-schedule.png"><img src="docs/screenshots/previews/03-day-schedule.webp" width="336" title="Day-by-day schedule" alt="Daily itinerary with timed activities, meals, and stop controls"></a>
  <br><br>
  <a href="docs/screenshots/05-budget-chart-and-disruptions.png"><img src="docs/screenshots/previews/05-budget-chart-and-disruptions.webp" width="336" title="Budget and disruptions" alt="Estimated cost breakdown and disruption simulation controls"></a>
  <a href="docs/screenshots/06-planning-retry.png"><img src="docs/screenshots/previews/06-planning-retry.webp" width="336" title="Planning retry" alt="Interrupted planning run with a retry action"></a>
  <br><br>
  <a href="docs/screenshots/07-transport-comparison.png"><img src="docs/screenshots/previews/07-transport-comparison.webp" width="336" title="Transport comparison" alt="Current transfer and a sample alternative with estimated time and group cost differences"></a>
  <a href="docs/screenshots/08-transport-preview.png"><img src="docs/screenshots/previews/08-transport-preview.webp" width="336" title="Transport change preview" alt="Preview of a transport switch showing schedule and budget changes before applying"></a>
</p>

<p align="center">Select any preview to open the full-size screenshot.</p>

## What you can do

- **Plan in plain language.** Include your dates, group size, interests, and any must-visit places.
- **Explore the route and schedule.** Filter the map by day and select a stop to find it in the itinerary.
- **Use the plan on your trip.** Check the day’s schedule and directions, and review any details you still need to verify.
- **Compare longer transfers.** Open **Compare options** below a transfer to see estimated journey times and group costs. Preview what a switch would change before applying it.
- **See where the budget goes.** Review estimated stays, meals, transport, and activities, with any missing prices listed separately.
- **Change the plan as you go.** Pin or swap stops, request a change in plain language, and restore earlier revisions.
- **Save, export, and share.** Reopen trips in the browser that created them, print or save a PDF, download calendar events or JSON, or create a revocable view-only link viewers can copy into their own trip.

## Run locally

Use Python 3.13 and Node.js 24.

**Backend**

```bash
cd backend
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp -n .env.example .env
uvicorn api.main:app --host 127.0.0.1 --port 8000
```

**Optional Gemini setup for eligible developers.** Google requires Gemini API users to be 18 or older. Eligible developers can create a key in [Google AI Studio](https://aistudio.google.com/apikey), set `GEMINI_API_KEY` in `backend/.env`, and restart FastAPI to enable live planning and prompt-based edits. Keep the key in the backend `.env` and out of Git. Groq and Mapbox are optional. [Gemini API terms](https://ai.google.dev/gemini-api/terms)

**Frontend** (in a second terminal)

```bash
cd frontend
npm ci
npm run dev -- --hostname 127.0.0.1
```

Open [Odyssey](http://127.0.0.1:3000). Choose **See a sample trip** to explore the planner without a model key. Set `API_BASE_URL` in `frontend/.env.local` if FastAPI runs at a different address.

## How it works

The Next.js frontend talks to a FastAPI backend. A LangGraph worker coordinates destination discovery, routing, budgeting, and scheduling. Python computes the route, timetable, and totals. SQLite stores planning progress, trips, and revisions. Suggestions for stays, transport, prices, and opening hours are estimates to verify before travelling.

The local database is `backend/odyssey.db` by default. The browser cookie holds an ownership token that lets the backend find that browser’s saved trips. Clearing the cookie can cut off access to those trips while the records remain in SQLite.

![Odyssey architecture from browser to API, storage, and planning worker](docs/odyssey-architecture.svg)

[Odyssey planning architecture](docs/odyssey-planning-architecture.svg)

## Checks

```bash
cd backend
.venv/bin/python -m pytest -q
```

```bash
cd frontend
npm run lint
npm run typecheck
npm run build
mkdir -p .next/standalone/.next
cp -R .next/static .next/standalone/.next/
npx playwright install chromium
ODYSSEY_TEST_PYTHON="$PWD/../backend/.venv/bin/python" npm run test:e2e
```

The test suite uses fixture-backed trips and requires no model key.

## Further reading

- [Architecture and planner behaviour](docs/how_it_works.md)
- [Deployment and operations](docs/deployment.md)
