# <img src="frontend/app/icon.svg" width="40" alt=""> Odyssey

Odyssey turns a trip idea into an editable day-by-day itinerary. Describe where you want to go, your budget, and your pace. The planner suggests places to visit, works out how the stops fit together, and itemises the estimated costs.

![Odyssey homepage with the trip prompt, example trips, and Munnar landscape](docs/screenshots/odyssey-home.png)

## What you can do

- **Plan in plain language.** Include your dates, group size, interests, and any must-visit places.
- **Explore the route and schedule.** Filter the map by day and select a stop to find it in the itinerary.
- **See where the budget goes.** Review estimated stays, meals, transport, and activities, with any missing prices listed separately.
- **Change the plan as you go.** Pin or swap stops, request a change in plain language, and restore earlier revisions.
- **Save and share.** Reopen trips in the browser that created them, export the itinerary as JSON, or create a revocable view-only link viewers can copy into their own trip.

![Odyssey sample itinerary showing the destination route, planning sidebar, and first day's schedule](docs/screenshots/odyssey-trip.png)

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

Set `GEMINI_API_KEY` in `backend/.env` to generate and revise trips in plain language. Groq and Mapbox are optional.

**Frontend** (in a second terminal)

```bash
cd frontend
npm ci
npm run dev -- --hostname 127.0.0.1
```

Open [Odyssey](http://127.0.0.1:3000). Choose **See a sample trip** to explore the planner without a model key. Set `API_BASE_URL` in `frontend/.env.local` if FastAPI runs at a different address.

## How it works

The Next.js frontend talks to a FastAPI backend. A LangGraph worker coordinates destination discovery, routing, budgeting, and scheduling. Python computes the route, timetable, and totals. SQLite stores planning progress, trips, and revisions. Suggestions for stays, transport, prices, and opening hours are estimates to verify before travelling.

![Odyssey architecture from browser to API, storage, and planning worker](docs/odyssey-architecture.svg)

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
