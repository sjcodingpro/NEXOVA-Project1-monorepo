"""The critical findings of docs/security/owasp-top10-report.md, as attacks. Each one worked before the audit."""
import json
import logging
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PASSWORD = "correcthorse123"


@pytest.fixture
def api(isolated_db):
    """The whole API. TestClient without `with`: no startup hooks, so no real database."""
    import app.main
    return TestClient(app.main.app, raise_server_exceptions=False)


@pytest.fixture
def sign_in(make_user, auth_headers):
    def _sign_in(role="user", email=None):
        user_id, _, _ = make_user(email=email or f"{role}@example.com", role=role)
        return user_id, auth_headers(user_id, role)
    return _sign_in


# --- C1, C3: every route needs a session, except a short list -------------------------------------------------
PUBLIC = {("GET", "/"), ("GET", "/health"), ("POST", "/users"), ("POST", "/auth/login"),
          ("POST", "/auth/forgot-password"), ("POST", "/auth/reset-password"), ("POST", "/telemetry/events")}


def routes(api):
    """From the schema, so a new route that forgets its session fails here."""
    return [(method.upper(), path) for path, methods in api.app.openapi()["paths"].items() for method in methods]


def test_no_route_answers_without_a_session(api):
    found = routes(api)
    assert len(found) > 45 and PUBLIC <= set(found)
    open_routes = []
    for method, path in found:
        if (method, path) in PUBLIC:
            continue
        url = path
        for name in ("user_id", "supplier_id", "asset_id", "incident_id"):
            url = url.replace(f"{{{name}}}", "1")
        if api.request(method, url).status_code != 401:
            open_routes.append((method, path))
    assert open_routes == []


@pytest.mark.parametrize("path", ["/agent/memory", "/agent/memory/audit", "/agent/guardrails/summary",
                                  "/tasks/dlq/records", "/users"])
def test_company_wide_data_is_for_admins(api, sign_in, path):
    assert api.get(path, headers=sign_in()[1]).status_code == 403


# --- C1: the agent takes the identity from the session, never from a header -----------------------------------
@pytest.fixture
def agent(api, monkeypatch, tmp_path):
    import app.agent.router as router
    monkeypatch.setenv("AGENT_TRACE_PATH", str(tmp_path / "runs.jsonl"))
    seen = []

    def run_agent(question, *, session):
        from services.agent.tracing import save_trace
        seen.append(session)
        record = {"trace_id": f"run-{len(seen)}", "user_id": session.user_id, "question": question, "answer": "ok"}
        save_trace(record)
        return record

    monkeypatch.setattr(router, "run_agent", run_agent)
    return seen


def test_identity_headers_are_ignored(api, sign_in, agent):
    user_id, headers = sign_in()
    response = api.post("/agent/query", json={"question": "hi"}, headers={**headers, "X-Nexova-User-Id": "roberto"})
    assert response.status_code == 200
    assert agent[0].user_id == str(user_id)


def test_only_an_admin_chooses_the_client_account(api, sign_in, agent):
    from services.agent.harness.policy import client_registry, default_client_id
    other = {"X-Nexova-Client-Id": next(c for c in client_registry() if c != default_client_id())}
    assert api.post("/agent/query", json={"question": "hi"}, headers={**sign_in()[1], **other}).status_code == 403
    assert agent == []
    assert api.post("/agent/query", json={"question": "hi"}, headers={**sign_in("admin")[1], **other}).status_code == 200


def test_a_user_only_sees_their_own_runs(api, sign_in, agent):
    ana, luis = sign_in(email="ana@example.com")[1], sign_in(email="luis@example.com")[1]
    trace = api.post("/agent/query", json={"question": "private"}, headers=ana).json()["trace_id"]
    assert [t["trace_id"] for t in api.get("/agent/traces", headers=ana).json()] == [trace]
    assert api.get("/agent/traces", headers=luis).json() == []
    assert api.get(f"/agent/traces/{trace}", headers=luis).status_code == 404
    assert api.get(f"/agent/traces/{trace}", headers=sign_in("admin")[1]).status_code == 200


# --- C2: an account can't give itself permissions ------------------------------------------------------------
def test_a_stranger_who_registers_gets_nothing_until_an_admin_says_so(api, sign_in, monkeypatch):
    monkeypatch.delenv("REGISTRATION_AUTO_ACTIVATE", raising=False)
    account = {"email": "stranger@example.com", "password": PASSWORD}
    created = api.post("/users", json=account).json()
    assert created["is_active"] is False
    assert api.post("/auth/login", json=account).status_code == 401
    admin = sign_in("admin")[1]
    assert api.put(f"/users/{created['id']}", json={"is_active": True}, headers=admin).status_code == 200
    assert api.post("/auth/login", json=account).status_code == 200  # the legitimate flow


@pytest.mark.parametrize("change", [{"email": "javier@example.com"}, {"role": "admin"}, {"is_active": True}])
def test_nobody_edits_their_own_permissions(api, sign_in, change):
    user_id, headers = sign_in()
    assert api.put(f"/users/{user_id}", json=change, headers=headers).status_code == 403


def test_emails_are_one_account_whatever_the_case(api, sign_in):
    """RFP approvers are compared in lower case: JAVIER@ would have been javier@ for that check."""
    sign_in(email="javier@example.com")
    assert api.post("/users", json={"email": "JAVIER@example.com", "password": PASSWORD}).status_code == 400
    other, _ = sign_in(email="other@example.com")
    taken = api.put(f"/users/{other}", json={"email": "Javier@example.com"}, headers=sign_in("admin")[1])
    assert taken.status_code == 400


# --- C4: sessions ---------------------------------------------------------------------------------------------
def test_a_deactivated_account_loses_its_open_session(api, sign_in, isolated_db):
    user_id, headers = sign_in()
    assert api.get("/auth/me", headers=headers).status_code == 200
    isolated_db.table("users").update({"is_active": False}, doc_ids=[user_id])
    assert api.get("/auth/me", headers=headers).status_code == 401


def test_a_new_password_ends_older_sessions_but_not_this_one(api, make_user, isolated_db):
    import jwt
    from app.auth.security import JWT_SECRET_KEY
    user_id, _, password = make_user()
    an_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    isolated_db.table("users").update({"password_changed_at": an_hour_ago.isoformat()}, doc_ids=[user_id])
    issued = datetime.now(timezone.utc) - timedelta(minutes=5)
    stolen = jwt.encode({"sub": str(user_id), "role": "user", "type": "access", "iat": issued,
                         "exp": issued + timedelta(minutes=30)}, JWT_SECRET_KEY, algorithm="HS256")
    headers = {"Authorization": f"Bearer {stolen}"}
    changed = api.post("/auth/change-password", headers=headers,
                       json={"current_password": password, "new_password": "another-horse-456"})
    assert changed.status_code == 200
    assert api.get("/auth/me", headers=headers).status_code == 401
    fresh = {"Authorization": f"Bearer {changed.json()['access_token']}"}
    assert api.get("/auth/me", headers=fresh).status_code == 200


# --- C5: the signing key --------------------------------------------------------------------------------------
@pytest.mark.parametrize("secret", [None, "short", "dev-insecure-placeholder-change-me"])
def test_the_api_does_not_start_with_a_known_or_weak_key(secret, monkeypatch):
    from app.auth.security import load_secret
    monkeypatch.delenv("JWT_SECRET_KEY") if secret is None else monkeypatch.setenv("JWT_SECRET_KEY", secret)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        load_secret()


# --- C6: password guessing ------------------------------------------------------------------------------------
def test_guessing_a_password_is_cut_off(api, make_user):
    _, email, password = make_user()
    wrong = {"email": email, "password": "wrong"}
    assert [api.post("/auth/login", json=wrong).status_code for _ in range(6)] == [401] * 5 + [429]
    blocked = api.post("/auth/login", json={"email": email, "password": password})
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0


def test_logging_in_clears_earlier_mistakes(api, make_user):
    _, email, password = make_user()
    for _ in range(3):
        for _ in range(4):
            assert api.post("/auth/login", json={"email": email, "password": "wrong"}).status_code == 401
        assert api.post("/auth/login", json={"email": email, "password": password}).status_code == 200


def test_reset_emails_are_limited(api):
    codes = [api.post("/auth/forgot-password", json={"email": "nobody@example.com"}).status_code for _ in range(6)]
    assert codes == [200] * 5 + [429]


def test_a_limit_expires(monkeypatch):
    from fastapi import HTTPException, Request
    from app.auth import rate_limit
    now = [0.0]
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now[0])
    request = Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b"",
                       "client": ("10.0.0.1", 1), "server": ("x", 80), "scheme": "http"})
    limiter = rate_limit.RateLimiter("test", limit=2, window=60)
    limiter.hit("k"), limiter.hit("k")
    with pytest.raises(HTTPException):
        limiter.check("k", request)
    now[0] = 61
    limiter.check("k", request)


# --- A05, A09 -------------------------------------------------------------------------------------------------
def test_security_headers_are_on_every_answer(api):
    headers = api.get("/health").headers
    assert headers["x-content-type-options"] == "nosniff" and headers["x-frame-options"] == "DENY"
    assert headers["cache-control"] == "no-store"


def test_the_docs_can_be_turned_off():
    code = ("import os, sys; sys.path.insert(0, '.'); import app.main as m; from fastapi.testclient import TestClient;"
            "c = TestClient(m.app); print(c.get('/docs').status_code, c.get('/openapi.json').status_code)")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=90,
                         cwd=Path(__file__).resolve().parents[1],
                         env={"PATH": "", "DATABASE_URL": "sqlite://", "JWT_SECRET_KEY": "k" * 40, "API_DOCS_ENABLED": "0"})
    assert out.stdout.split() == ["404", "404"], out.stderr[-800:]


def test_attacks_leave_a_trace_without_personal_data(api, sign_in, caplog):
    logging.getLogger("nexova_api.security").addHandler(caplog.handler)
    try:
        api.post("/auth/login", json={"email": "victim@example.com", "password": "hunter2-hunter2"})
        api.get("/users", headers=sign_in()[1])
        api.get("/users", headers={"Authorization": "Bearer forged"})
    finally:
        logging.getLogger("nexova_api.security").removeHandler(caplog.handler)
    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "nexova_api.security"]
    assert {"login_failed", "access_denied", "token_rejected"} <= {e["event"] for e in events}
    assert all(e["ip"] and e["path"] for e in events)
    assert not any(word in json.dumps(events) for word in ("victim", "hunter2", "forged"))
