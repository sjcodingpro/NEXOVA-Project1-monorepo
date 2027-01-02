# Live RFP notifications (Real-Time Systems, Part 1)

Once an uploaded document is classified as an RFP, every open backoffice shows it right away, on any page, without a
refresh. The classification itself took about 30 s with the real model.
Business rules: [nexova-BRIEFING.md](./nexova-BRIEFING.md).

```
Celery worker: convert -> measure -> classify -> extract_metadata
                                                      | save metadata + rfp_id, then publish (once per ticket)
                                                      v
                                        Redis Stream `events:backoffice` (latest ~1000)
                                                      |
API: GET /events/stream (JWT) -- one blocking read per browser --> text/event-stream
                                                      |
Backoffice: lib/sse.ts (fetch + ReadableStream) -> card on any page + row in /rfp
```

| Part | Where |
| --- | --- |
| When the event fires | `_register` in `data/pipelines/rfp_intake/service.py` |
| What it contains | `RfpTicketCreatedEvent` in `services/api/app/rfp/schemas.py`, `announce_ticket` in `tasks.py` |
| Publish and read | `services/api/app/events/bus.py` |
| Endpoint | `services/api/app/events/router.py` |
| Client: parsing, backoff, resuming | `uis/backoffice/lib/sse.ts` |
| Screen | `uis/backoffice/components/RfpNotifications.tsx`, `app/rfp/page.tsx` |

No model or agent is called on this path. The event is sent by the worker after the existing RFP agents have
classified the document.

## The event

```text
id: 1798828931519-0
event: rfp_ticket_created
data: {"ticket_id": "…", "rfp_id": "…", "client_name": "NubeSoft", "client_hq": "Miami", "services_requested": ["Outsourced customer support"], "status": "analyzing", "created_at": "2027-01-01T18:43:11Z"}
```

**Why not at upload.** The BRIEFING's moment is "classified as a valid RFP", with the ticket still `analyzing`. At
upload nobody knows yet whether the PDF is an RFP or who the client is. A discarded document notifies nobody.

**Another kind of event** needs a `bus.publish("its_name", {...})` and a handler in the backoffice. The endpoint,
the session check and the reconnection are shared.

## Connection rules

- **Session:** the same JWT as every other route, in the `Authorization` header. The stream closes when the token
  expires; the next attempt gets a 401 and the page says that notifications stopped and offers to log in.
- **Keep-alive:** a comment every 15 s. A client that hears nothing for 40 s drops the connection and opens another.
- **Backoff:** 1, 2, 4… up to 30 s, half of it random. It starts again at 1 s after a successful connection, and
  doesn't wait if the browser reports that it is back online. Meanwhile the page says "Reconnecting…".
- **Recovery:** the client sends `Last-Event-ID` and the server replays what came after it. The `/rfp` list is also
  loaded again once per connection, not per event.
- **Duplicates:** the worker publishes once per ticket, even if the job is retried; the client ignores a `ticket_id`
  it already has.

## Limits

- A full page reload starts from the newest event. What arrived before is in the `/rfp` list, without a card.
- If Redis fails at the moment of publishing, there is no card. The error is logged and the ticket is in the list.
- Over HTTP/1.1 a browser allows 6 connections per host, and each tab uses one: with 6 or more backoffice tabs
  open, requests would wait. HTTP/2 in front of the API removes the limit.
- On start, the API prepares its Supabase tables before it accepts connections. With a slow link that took up to 4
  minutes; the browsers keep retrying and recover when it is ready.
- The `/rfp` list still polls every 3 s while a ticket is in progress, to follow its status. New tickets don't
  depend on that.

## Test it

```
uv run --project services/api pytest tests/services   # endpoint over a real socket
node --test tests/uis/*.test.ts                       # client: backoff, recovery, duplicates (Node 24)
uv run pytest tests/pipelines -k rfp_intake           # when the event fires
```

By hand, with `docker compose up -d --build`:

1. Log in at http://localhost:3001 and stay on the home page. In another window, upload
   `docs/rfp/rfp-requests/nexova/nexova-request-1.pdf` at `/rfp`. A violet card appears in both once it is classified.
   `nexova-request-3.pdf` (not an RFP) must show nothing.
2. Upload `nexova-request-2.pdf` and run `docker compose stop backend` straight away. The page says "Reconnecting…"
   while the worker goes on. Run `docker compose start backend`: the card appears by itself, once.
3. The raw stream: `curl -N -H "Authorization: Bearer $TOKEN" http://localhost:8000/events/stream`. Without the
   header it answers 401.

## Design questions

**Two people, or 50, open the dashboard.** Each browser has its own connection, and they share the Redis Stream. Each
connection is one waiting coroutine and one Redis connection. It uses no thread and no PostgreSQL connection, so 50 are
cheap. It also works with several API processes, which a list of subscribers in memory would not. With thousands, each
API process should read the stream once and share it among its browsers. If the API restarts, the random part of the
backoff keeps the 50 from coming back at the same instant.

**Recovery and duplicates.** `Last-Event-ID` with a short replay, explained above. The replay and the live events come
from the same read ("everything after this id"), so there is no gap or overlap between them. The list request on each
connection covers what the replay can't, because PostgreSQL is the source of truth.

**Why SSE and not WebSockets.** The data goes one way: the server tells, the browser listens. SSE is plain HTTP, so it
uses the same JWT, CORS and proxies, and resuming by id is part of the standard. Opening or approving a ticket is a
normal request. That stops being true when people must act and see each other act on the same channel: claiming a ticket
live, "Ana is looking at this one", or a chat, which is Part 2.
