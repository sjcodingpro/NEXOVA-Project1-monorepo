import logging
import os
import uuid

from dotenv import load_dotenv

# Must run before any of the app.* imports below -- several of them
# (app.auth.security in particular) read environment variables at
# module-import time, so .env has to be loaded first or those reads
# silently fall back to their defaults instead.
load_dotenv()

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.database import check_db_readable, engine, init_inventory_db
from app.incidents.router import router as incidents_router
from app.suppliers.router import router as suppliers_router
from app.auth.router import router as auth_router
from app.users.router import router as users_router
from app.profiles.router import router as profiles_router
from app.inventory.router import router as inventory_router
from app.telemetry.router import router as telemetry_router
from app.reporting.router import router as reporting_router
from app.tasks.router import router as tasks_router
from app.knowledge.router import router as knowledge_router
from app.agent.router import router as agent_router
from app.chat.router import router as chat_router
from app.events.router import router as events_router
from app.rfp.pipeline import init_rfp_db
from app.rfp.router import router as rfp_router

logger = logging.getLogger("nexova_api")

# The interactive docs list every route and its schema. Handy in development, a map for an attacker in production.
DOCS = os.environ.get("API_DOCS_ENABLED", "1") == "1"
app = FastAPI(title="Nexova API", version="0.1.0", openapi_url="/openapi.json" if DOCS else None)

# L6: allow_origin_regex=r"http://localhost:\d+" is dev-only. If deployed
# unchanged, any process able to bind a localhost port on the same
# machine as a browser hitting this API would count as a trusted,
# credentialed origin. Driven from an env var now, with the same
# localhost-only regex as the default so local dev is unaffected;
# a real deployment sets CORS_ORIGIN_REGEX to something that actually
# matches its own domain instead of localhost.
CORS_ORIGIN_REGEX = os.environ.get("CORS_ORIGIN_REGEX", r"http://localhost:\d+")

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=CORS_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers.setdefault("Cache-Control", "no-store")  # answers carry personal data
    return response

app.include_router(incidents_router)
app.include_router(suppliers_router)
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(profiles_router)
app.include_router(inventory_router)
app.include_router(telemetry_router)
app.include_router(reporting_router)
app.include_router(tasks_router)
app.include_router(knowledge_router)
app.include_router(agent_router)
app.include_router(rfp_router)
app.include_router(events_router)
app.include_router(chat_router)


@app.on_event("startup")
def on_startup_init_inventory_schema() -> None:
    # Creates the Asset/AssetEntry/AssetExit tables in Supabase if they
    # don't exist yet. Safe to call on every startup -- create_all only
    # creates what's missing, it doesn't touch existing tables.
    # If Supabase is unreachable (e.g. a paused free-tier project), log it
    # and keep starting: the inventory routes will fail on their own, but
    # every other router (knowledge, reporting, auth on TinyDB...) still works.
    try:
        init_inventory_db()
    except Exception:
        logger.exception("Inventory DB (Supabase) unreachable at startup; inventory routes will fail until it's back")


@app.on_event("startup")
def on_startup_init_rfp_schema() -> None:
    # Same approach as the inventory tables above, for the RFP intake tables.
    try:
        init_rfp_db(engine)
    except Exception:
        logger.exception("RFP tables could not be created at startup; RFP routes will fail until they are")


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    # A route with no error handling of its own would otherwise let a raw
    # traceback (with local file paths, variable values, etc.) reach the
    # client as the FastAPI/Starlette default 500 body. This catches
    # anything not already handled, logs the real exception with a
    # correlation id server-side only, and returns a generic body.
    error_id = str(uuid.uuid4())
    logger.exception("Unhandled exception [%s] on %s %s", error_id, request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "An unexpected error occurred.", "error_id": error_id},
    )


@app.get("/")
async def root():
    return {"service": "nexova-api", "status": "ok"}


@app.get("/health")
async def health():
    db_ok = check_db_readable()
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={
            "service": "nexova-api",
            "status": "ok" if db_ok else "degraded",
            "db": "ok" if db_ok else "unreachable",
        },
    )
