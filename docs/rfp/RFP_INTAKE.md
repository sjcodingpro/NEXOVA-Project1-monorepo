# RFP intake and routing (Milestone 9, Part 1)

Sales uploads a client's RFP as a PDF. A few minutes later the ticket says whether it is an RFP, what
each department must provide and who to ask. Business rules: [nexova-BRIEFING.md](./nexova-BRIEFING.md).

```
backoffice /rfp -> POST /rfp/tickets -> PDF in data/raw/rfp/<ticket_id>/ + ticket `analyzing` -> 202
                                     -> Celery job (ticket id only)
Celery worker   -> data/pipelines/rfp_intake graph -> PostgreSQL -> the page polls GET /rfp/tickets/{id}

convert -> measure -> classify --(not an RFP)--> discarded
                         |
                  extract_metadata -> orchestrate => worker_seleccion | worker_capacitacion | worker_soporte
                                                     (only those needed, in parallel) => synthesize -> intake_complete
```

| Part | Where |
| --- | --- |
| Departments, owners, statuses, currency rule | `data/pipelines/rfp_intake/briefing.py` |
| Graph, agents | `data/pipelines/rfp_intake/graph.py`, `agents/` |
| Tables `rfp_tickets`, `rfp_metadata`, `rfp_department_sections` | `data/pipelines/rfp_intake/models.py` |
| Ticket lifecycle, storage, handoff | `data/pipelines/rfp_intake/service.py` |
| Routes and background job (existing API and worker) | `services/api/app/rfp/` |
| Screens | `uis/backoffice/app/rfp/` |

## Run and test it

```
docker compose up --build          # then open http://localhost:3001/rfp and upload rfp-requests/nexova/*.pdf
uv run pytest tests/pipelines -k rfp                                   # scripted model
cd services/api && uv run pytest tests/test_rfp.py                     # routes and job
RFP_LIVE_SMOKE=1 uv run pytest tests/pipelines/test_rfp_live_smoke.py  # real model, the 3 sample PDFs
uv run python scripts/rfp_intake_smoke.py docs/rfp/rfp-requests/nexova/*.pdf   # prints the output
```

Needs `DATABASE_URL` and a valid `RAG_API_KEY` in `.env`. To run the Celery worker on macOS outside Docker,
set `FORKED_BY_MULTIPROCESSING=1` **for the worker only**: in the API process it makes Celery publish to
a queue nobody listens to.

Expected results: request 1 (Vantex) → `seleccion` + `capacitacion`, EUR. Request 2 (NubeSoft) →
`soporte`, possibly `seleccion`, USD. Request 3 (ATS vendor) → discarded.

## Ticket status

| Status | Meaning |
| --- | --- |
| `analyzing` | Uploaded; the analysis is queued or running |
| `discarded` | The classifier rejected it. Its reason and confidence are stored and shown |
| `intake_complete` | Metadata, sections, summary and handoff were saved, in one transaction |

As soon as the document is accepted as an RFP and its metadata is saved, every open backoffice is notified
([SSE_NOTIFICATIONS.md](../real-time/SSE_NOTIFICATIONS.md)).

If the analysis fails, the status stays `analyzing` (nothing was decided) and `pipeline_error` is set. The
page shows "Analysis failed" with a "Try again" button.

## Handoff to Part 2

`service.pending_handoffs(session)` returns the `handoff` of every ticket with `status = intake_complete` and
`routing_next = proposal_generation_queue`, oldest first. [Part 2](./RFP_RESPONSE.md) moves the ticket to
`drafting` when it takes it. The payload doesn't require opening the PDF:

```json
{"contract_version": 1, "ticket_id": "...", "rfp_id": "...", "routing_next": "proposal_generation_queue",
 "metadata": {"client_name": "...", "client_hq": "Spain", "currency": "EUR", "deadline": "..."},
 "readability": {"complexity": "medium"},
 "workstreams": [{"department": "seleccion", "key_aspects": [], "figures": {}, "open_questions": [],
                  "suggested_contact_role": "...", "section_refs": ["B10"], "extract": "..."}],
 "synthesis": {"summary": "...", "by_department": [], "client_questions": [], "contradictions": []}}
```

## Design questions

**A department that isn't in the BRIEFING.** The agents can only use the three ids. Unknown ids are dropped,
and requests nobody covers appear as "Requested, but not a Nexova service". If nothing in the request matches
a Nexova service, the ticket is discarded with that reason.

**What a worker receives.** Shared metadata and its own extract, never the whole document (unless the
orchestrator selects no paragraphs for it). The orchestrator picks numbered paragraphs and code copies their
text, so an extract can't contain anything the client didn't write. Each department has a list of figures it
needs to quote; a missing one becomes an open question. Code also checks every number in the output against
the source and removes those it can't find. This catches invented figures, not a real figure used in the
wrong place.

**What isn't an RFP, and false negatives.** The test is the direction of the sale: a client asking Nexova for
a proposal. Missing volumes or dates never cause a rejection. A wrong rejection is visible, with its reason and
confidence, but Part 1 has no button to override it. An unreadable PDF or an invalid model answer is an error
to retry, never a rejection.

**Contradictions between workers.** The synthesizer lists them with what each side says, and doesn't choose.
People settle them; the fixed arbiter arrives in Part 3.

**Where the work runs, and crashes.** In the existing Celery worker. An exception is retried twice, then
recorded on the ticket and in the dead-letter queue. If a worker process dies, its message returns to the
queue. If nothing has happened after 45 minutes, the ticket is reported as stopped and can be retried.
Running a finished ticket again does nothing.

## Limits

- Scanned PDFs are not supported (no OCR). The ticket says so.
- MarkItDown flattens PDF tables: cell values survive, but rows and columns don't.
- Readability formulas are calibrated for English. On Spanish RFPs they only indicate processing effort.
- Names, numbers and dates are checked against the document; headquarters country and services are not.
