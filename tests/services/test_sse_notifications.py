"""GET /events/stream as a browser sees it: headers, frames, session, resuming and closing."""
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from jose import jwt
from rfp_fakes import VANTEX, VENDOR, install, sample

PAYLOAD_KEYS = {"ticket_id", "rfp_id", "client_name", "client_hq", "services_requested", "status", "created_at"}


def upload(api, number: int = 1) -> str:
    response = api.client.post("/rfp/tickets", files={"file": ("rfp.pdf", sample(number).read_bytes(), "application/pdf")})
    assert response.status_code == 202
    return response.json()["ticket_id"]


def listen(api, **headers):
    return api.client.stream("GET", "/events/stream", headers=headers)


def frames(response):
    """Each block of the stream as the raw lines it has."""
    block = []
    for line in response.iter_lines():
        if line:
            block.append(line)
        else:
            yield block
            block = []


def fields(block) -> dict[str, str]:
    return dict(line.split(": ", 1) for line in block if not line.startswith(":"))


def events(stream):
    return (fields(block) for block in stream if any(line.startswith("event:") for line in block))


def test_new_rfp_reaches_every_open_dashboard_as_a_named_event(api, monkeypatch):
    install(monkeypatch, VANTEX)
    with listen(api) as one, listen(api) as two:
        assert one.status_code == 200
        assert one.headers["content-type"].startswith("text/event-stream")
        assert one.headers["cache-control"] == "no-cache" and one.headers["x-accel-buffering"] == "no"
        streams = frames(one), frames(two)
        for stream in streams:
            assert next(stream)[0] == ": connected"
        ticket_id = upload(api)
        assert api.intake.apply(args=[ticket_id]).get() == "intake_complete"
        for stream in streams:
            event = next(events(stream))
            assert event["event"] == "rfp_ticket_created" and event["id"]
            data = json.loads(event["data"])
            assert set(data) == PAYLOAD_KEYS
            assert (data["ticket_id"], data["status"]) == (ticket_id, "analyzing")
            assert (data["client_name"], data["client_hq"]) == ("Vantex Retail Group, S.A.", "Spain")
            assert data["services_requested"] == ["Executive search", "Leadership training"]
            assert datetime.fromisoformat(data["created_at"])
    assert api.client.get(f"/rfp/tickets/{ticket_id}").json()["metadata"]["rfp_id"] == data["rfp_id"]


def test_document_that_is_not_an_rfp_notifies_nobody(api, monkeypatch):
    install(monkeypatch, VENDOR)
    assert api.intake.apply(args=[upload(api, 3)]).get() == "discarded"
    assert api.bus.connect().xlen(api.bus.STREAM_KEY) == 0


def test_analysis_goes_on_when_the_event_cannot_be_published(api, monkeypatch):
    def down(*_):
        raise ConnectionError("redis is down")

    install(monkeypatch, VANTEX)
    monkeypatch.setattr(api.bus, "publish", down)
    assert api.intake.apply(args=[upload(api)]).get() == "intake_complete"


def test_stream_needs_a_valid_session(api):
    for headers in ({}, {"Authorization": "Bearer not-a-token"}):
        assert httpx.get(f"{api.url}/events/stream", headers=headers).status_code == 401


def test_stream_closes_when_the_session_expires(api):
    from app.auth.security import JWT_SECRET_KEY

    token = jwt.encode({"sub": str(api.user_id), "type": "access",
                        "exp": datetime.now(timezone.utc) + timedelta(seconds=2)}, JWT_SECRET_KEY)
    with listen(api, Authorization=f"Bearer {token}") as response:
        assert response.status_code == 200
        assert [": keepalive"] in list(frames(response))  # the loop ends: the server closed the stream


def test_reconnecting_gets_what_was_missed_once_and_in_order(api):
    with listen(api) as response:
        stream = frames(response)
        next(stream)
        api.bus.publish("rfp_ticket_created", {"ticket_id": "seen"})
        last_seen = next(events(stream))["id"]
    for ticket_id in ("missed-1", "missed-2"):
        api.bus.publish("rfp_ticket_created", {"ticket_id": ticket_id})
    with listen(api, **{"Last-Event-ID": last_seen}) as response:
        received = events(frames(response))
        missed = [json.loads(next(received)["data"])["ticket_id"] for _ in range(2)]
        api.bus.publish("rfp_ticket_created", {"ticket_id": "live"})
        assert [*missed, json.loads(next(received)["data"])["ticket_id"]] == ["missed-1", "missed-2", "live"]


def test_dropping_before_the_first_event_loses_nothing(api):
    with listen(api) as response:
        start = fields(next(frames(response)))["id"]
    api.bus.publish("rfp_ticket_created", {"ticket_id": "missed"})
    with listen(api, **{"Last-Event-ID": start}) as response:
        assert json.loads(next(events(frames(response)))["data"])["ticket_id"] == "missed"


@pytest.mark.parametrize("last_id", [None, "garbage"])
def test_new_browser_is_not_flooded_with_old_events(api, last_id):
    api.bus.publish("rfp_ticket_created", {"ticket_id": "old"})
    with listen(api, **({"Last-Event-ID": last_id} if last_id else {})) as response:
        stream = frames(response)
        next(stream)
        api.bus.publish("rfp_ticket_created", {"ticket_id": "new"})
        assert json.loads(next(events(stream))["data"])["ticket_id"] == "new"
