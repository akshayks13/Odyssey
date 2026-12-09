"""FastAPI entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from api.routes import router
from config import CORS_ORIGINS
from services.job_store import init_storage
from services.planning_worker import start_worker, stop_worker


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_storage()
    start_worker()
    try:
        yield
    finally:
        stop_worker()


app = FastAPI(title="Odyssey", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type", "Last-Event-ID"],
)


@app.middleware("http")
async def protect_api(request: Request, call_next):
    if request.method not in {"GET", "HEAD", "OPTIONS"} and request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "Cross-site changes are unavailable."}, status_code=403)
    response = await call_next(request)
    response.headers.setdefault("Cache-Control", "private, no-store")
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


app.include_router(router)


@app.get("/")
def root():
    return {"name": "Odyssey", "status": "running", "docs": "/docs"}
