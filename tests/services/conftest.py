"""The API over a real socket, with throwaway databases and an in-memory Redis."""
import os
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("JWT_SECRET_KEY", "test-key-for-pytest-only-0123456789abcdef")
os.environ["DATABASE_URL"] = "sqlite://"  # never the real database

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, ROOT / "services" / "api", ROOT / "tests" / "pipelines"):
    sys.path.insert(0, str(folder))

import fakeredis
import httpx
import pytest
import uvicorn
from fastapi import FastAPI
from sqlmodel import Session, create_engine
from tinydb import TinyDB


@pytest.fixture
def api(tmp_path, monkeypatch):
    import app.database as database
    import app.rfp.tasks as tasks
    from app.auth.security import create_access_token
    from app.events import bus
    from app.events.router import router as events_router
    from app.rfp.pipeline import init_rfp_db
    from app.rfp.router import router as rfp_router

    engine = create_engine(f"sqlite:///{tmp_path / 'rfp.db'}", connect_args={"check_same_thread": False})
    init_rfp_db(engine)
    monkeypatch.setattr(database, "engine", engine)
    users = TinyDB(tmp_path / "users.json")
    monkeypatch.setattr(database, "db", users)
    monkeypatch.setenv("RFP_RAW_DIR", str(tmp_path / "raw"))
    for task in (tasks.run_intake_task, tasks.run_response_task, tasks.advance_approval_task):
        monkeypatch.setattr(task, "delay", lambda *args: None)
    store = fakeredis.FakeServer()
    monkeypatch.setattr(bus, "connect", lambda: fakeredis.FakeRedis(server=store, decode_responses=True))
    monkeypatch.setattr(bus, "connect_async", lambda: fakeredis.FakeAsyncRedis(server=store, decode_responses=True))
    monkeypatch.setattr(bus, "KEEPALIVE_SECONDS", 0.2)

    def session():
        with Session(engine) as s:
            yield s

    app = FastAPI()
    app.include_router(rfp_router)
    app.include_router(events_router)
    app.dependency_overrides[database.get_db] = session
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning", timeout_graceful_shutdown=1))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        assert thread.is_alive(), "the server did not start"
        time.sleep(0.01)
    user_id = users.table("users").insert({"email": "sales@example.com", "role": "user", "is_active": True})
    url = f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    with httpx.Client(base_url=url, headers={"Authorization": f"Bearer {create_access_token(user_id, 'user')}"},
                      timeout=10) as client:
        yield SimpleNamespace(client=client, url=url, user_id=user_id, intake=tasks.run_intake_task, bus=bus)
    server.should_exit = True
    thread.join(timeout=10)
    users.close()
