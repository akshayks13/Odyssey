# <img src="frontend/app/icon.svg" width="42" alt=""> Odyssey

Odyssey turns a trip description into a day-by-day itinerary with stops, estimated transport and stay costs, a budget breakdown, and a map. You can edit the plan in plain language and keep a history of published changes.

A Gemini key enables planning and prompt edits. The sample trip works without a model key. Odyssey uses model-generated suggestions for hotels, transport, attractions, opening hours, and costs. It shows missing prices separately and calculates the itinerary and budget in Python.

## Run locally

Use Python 3.13 and Node.js 24. Copy the backend environment file before adding credentials.

```bash
cd backend
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp -n .env.example .env
uvicorn api.main:app --host 127.0.0.1 --port 8000
```

Set `GEMINI_API_KEY` in `backend/.env` for live planning. Groq and Mapbox are optional. A second terminal runs the frontend.

```bash
cd frontend
npm ci
npm run dev -- --hostname 127.0.0.1
```

The frontend uses `http://127.0.0.1:8000` by default. Set `API_BASE_URL` in `frontend/.env.local` only if FastAPI runs at a different address.

Open [Odyssey](http://127.0.0.1:3000). Choose **See a sample trip** to try the workflow without model calls. Browse the map by day, pin or swap stops, and save alternative places in this browser. The trip page can export a plan, restore earlier versions, or create and revoke a view-only link. A viewer can make a private copy to plan their own trip.

## Screenshots

| Trip planner | Sample itinerary |
| --- | --- |
| ![Odyssey homepage with the trip prompt, feature cards, and planning walkthrough](docs/screenshots/odyssey-home.png) | ![Odyssey trip page with the map and itinerary controls](docs/screenshots/odyssey-trip.png) |

[Earlier screenshots](docs/screenshots/) capture the agent timeline, schedule, budget, and disruption scenarios.

## Architecture

![Odyssey browser, API, storage, and planning pipeline](docs/odyssey-architecture.svg)

## Checks

```bash
cd backend
python -m pytest -q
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

The tests use saved and fixture-backed trips. The frontend fonts ship with the application, so a build after dependency installation needs no font download.

## Documentation

- [Architecture and planner behavior](docs/how_it_works.md)
- [Deployment and operations](docs/deployment.md)
- [Archived course material](docs/coursework/)
