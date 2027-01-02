# Progress — Nexova Monorepo

## Completed

### uis/website
- Landing page and talent registration form built to spec (English +
  Spanish), Tailwind-styled, Schema.org markup present, form validation
  matching every rule in CONTEXT.md.
- Migrated from repo root into `uis/website/` (this milestone) to match
  monorepo folder conventions. Verified locally post-move: both pages
  render correctly, form validation still fires correctly.

### uis/talent-pipeline-tracker
- Full milestone delivered: candidate list (filter/search via URL
  params), candidate detail (status/stage PATCH, notes add/delete),
  register (POST) and edit (PUT) forms with validation, optional
  delete-candidate action.
- Fully typed against the real Talent Tracker API shapes (confirmed via
  live Swagger responses, not assumed from schema alone).
- Clean production build, zero ESLint errors, zero `any`, 100%
  async/await (no `.then`/`.catch` chains).
- Pushed to `main` and merged.

### uis/backoffice
- New minimal internal app: Next.js App Router + TypeScript + Tailwind,
  own layout distinct from uis/website, entry view rendering a real
  company snapshot (founding year, headcount, revenue, both office
  locations, all three business lines) sourced from CONTEXT.md.
- Clean production build.
- Scaffolded using the `.agents/skills/scaffold-uis-app` skill — first
  real use of that skill, confirming its steps actually work end to
  end (install, README, build verification).
- Gotcha hit and fixed: the Tailwind v4 create-next-app scaffold ships
  an unlayered `body { background; color; }` rule in `globals.css`
  that overrides Tailwind utility classes applied to `<body>`
  regardless of specificity, because it sits outside any `@layer`.
  Fix: remove the scaffold's hardcoded body styling and control body
  appearance via Tailwind classes in `layout.tsx` instead. Worth
  checking for on any future Next.js + Tailwind v4 scaffold in this
  repo.

## In progress (this milestone — agent infrastructure)

- [x] `CONTEXT.md` confirmed as the real Nexova briefing (not the
      template placeholder) — no action needed, already correct.
- [x] `memory-bank/projectbrief.md` — business context
- [x] `memory-bank/techContext.md` — technical context
- [x] `memory-bank/progress.md` — this file, kept updated as work
      progressed
- [x] `AGENTS.md` at repo root — mandatory read list, 6-step pre-commit
      workflow, do-not-touch list
- [x] `.agents/rules/` — no-raw-api-values-in-ui.md
- [x] `.agents/skills/<skill>/SKILL.md` — scaffold-uis-app, used for
      real on uis/backoffice
- [x] `uis/backoffice/` — new app, own layout, `/` entry view, real
      Nexova data visible on screen
- [x] Run the AGENTS.md delivery workflow before final commit
- [ ] Open PR from `feature/agent-memory-bank` → `main` with required
      screenshots + AGENTS.md link

## Sales forecast model (`feature/sales-forecast-model`, 2026-11-06)

- [x] `data/raw/nexova_sales.csv` added as provided (120 consolidated rows, 2016-01..2025-12)
- [x] Root `pyproject.toml` + `uv.lock` created with `uv init --bare` / `uv add` for the ML
      tooling (pandas, numpy, scikit-learn, xgboost, matplotlib, pytest dev). Independent of
      `services/api`'s own uv project. Use uv only — no pip/pipenv.
- [x] `scripts/train_sales_forecast.py` — Random Forest, 8y train / 2y test, recursive 24-month
      forecast with P5-P95 tree band; outputs in `data/eval/sales_forecast/`
- [x] `tests/pipelines/test_sales_forecast.py` — 8/2 split + leakage tests
- [x] `scripts/SALES_FORECAST.md` — model choice, metrics and their meaning
- [ ] PR → `main`, pending tech-lead review
- Decision: same-month `active_contracts` / `avg_contract_value_usd` are excluded as features —
  their product reproduces `revenue_usd` (target leakage).
- Confirmed with developer: "K2 Score" in the ticket is a typo for R² (coefficient of determination).
- Decision: PSI uses >=5 obs/bin (4 bins on 24 test months); 10 bins is noise-dominated there.

## Known open items / decisions made along the way

- Decided **not** to fold `talent-pipeline-tracker` into `backoffice` —
  kept as two separate apps under `uis/`. Rationale: this milestone's
  scope is agent infrastructure + a minimal backoffice shell, not a
  consolidation of an already-shipped, evaluated project.
- `00-general-contexts/` (referenced by this milestone's README as the
  source of the company briefing) does not exist in this fork — moot,
  since `CONTEXT.md` was already correctly populated with the real
  briefing.
- Root-level `pagespeed-nexova1.png` (a performance report screenshot
  from an earlier ad hoc check) was moved into `uis/website/` alongside
  the site it documents, rather than left orphaned at repo root.
- Vercel deployment (if ever reconnected) will need its Root Directory
  setting updated to `uis/website` post-move — not a code change, a
  dashboard setting, out of scope for this repo.

## Next steps after this milestone

- Decide and build out `uis/backoffice` beyond its minimal entry view
  (auth, people management, operations tooling) when a specific ticket
  calls for it.
- Earlier course material referenced a future RAG/knowledge-base
  milestone for Nexova's Sales team (service lines, pricing model,
  hiring-process SLA, objection handling) — not started, not part of
  this repo's current state, noted here in case a future agent session
  needs the context that it's coming.

## Sales forecast evaluation (`feature/regression-model-eval`, 2026-11-18)

- [x] `scripts/evaluate_sales_forecast.py` — 5-fold `TimeSeriesSplit` (one calendar year per fold) on
      2016-2023 only, features rebuilt per fold from the truncated series, learning curve with OOB error,
      MAE/RMSE train + validation, `min_samples_leaf` sweep. Outputs in `data/eval/`.
- [x] `tests/pipelines/test_model_evaluation.py` — fold chronological order, no leakage, min-window guard
- [x] `.github/workflows/pipeline-tests.yml` — CI runs `tests/pipelines` with uv on every PR
- [x] Diagnosis: reasonably well fitted (val MAE $26.1k ± $1.5k on folds with >= 24 training months; OOB
      converges onto validation). Unstable below 24 feature months (fold 1: $64.6k).
- [x] Corrective action: `MIN_TRAIN_FEATURE_MONTHS = 24` guard in `train_model`; expanding-window retraining.
- Decision: no extra regularisation (raises validation error) and no "growth-to-date" feature (tested, no gain).
- [x] Primary metric: RMSE (briefing states no over/under asymmetry; it stresses telling a normal August from
      an anomalous drop, so large single-month misses are the costly error). MAE reported alongside.
- Branch is stacked on `feature/sales-forecast-model` because PR #24 was not merged yet.

## Sales knowledge base / RAG (`feature/rag-knowledge-base`, 2026-11-23)

- [x] Source docs copied from `00-general-contexts/nexova/` into `docs/company-knowledge-base/` (4 files)
- [x] `data/process/rag.py`: `setup()` + `embed()`; Qdrant collection `nexova_knowledge`, 15 chunks
      (service-lines 4, pricing-model 3, hiring-process-sla 4, objection-handling 4), deterministic uuid5 ids
- [x] `data/pipelines/rag.py`: `retrieve()` (min_score 0.30), `generate_answer()`, `query()`; salesperson
      system prompt with the BRIEFING rules (no discount below 22%, averages not guarantees, competitor transparency)
- [x] `POST /knowledge/query` (`services/api/app/knowledge/router.py`): returns `{answer}` only
- [x] Backoffice `/knowledge` "Sales Assistant" page with loading and error states
- [x] `tests/pipelines/test_rag.py` (16 tests, Qdrant + LLM mocked); Recall@3 = 13/14 = 93% (`data/eval/`)
- [x] `docs/rag/rag-design.md`: process, chunking strategy, embedding practices, min_score tuning
- Decision: models come from the 4Geeks LLM gateway (`https://llm.4geeks.ai/v1`): embeddings
  `pplx-embed-v1-0.6b` (1024-d), generation `deepseek-v4-flash`. Use model ids WITHOUT the `litellm/`
  prefix the dashboard shows (`GET /v1/models` lists the real ones); `glm-5.3-flash` is listed but rejected.
  Student LLM keys expire (the first one expired after ~1 month): regenerate on the 4Geeks profile page.
- Decision: chunk by blank-line semantic units (the docs have no `##` headings), never mid-unit.
- Gotcha: `fastembed`/`onnxruntime` has no wheels for Intel macOS; don't add local embedding models here.
- Known weakness: "can we hire only one service line?" misses the short "contracted independently" chunk.

## Support agent Part 1 — LangGraph (`feature/langgraph-agent-base`, 2026-11-23)

- [x] `services/agent/`: `state.py` (question, context, answer, error, trace_steps — no chat history),
      `nodes.py` (receive_question, retrieve, generate, no_context), `graph.py` (conditional edges,
      compiled at import with a MemorySaver checkpointer), `tracing.py` (JSONL trace store)
- [x] Nodes reuse `data/pipelines/rag.py`: `retrieve()` in its node, `generate_answer()` in another;
      the monolithic `query()` is never called (a test fails if it is)
- [x] `POST /agent/query` → `{answer, trace_id}`; `GET /agent/traces[/{id}]` to query traces
      (`services/api/app/agent/router.py`, imports the compiled graph so a broken graph stops startup)
- [x] Evals on recorded traces (`tests/pipelines/test_agent_evals.py`, fixtures from
      `uv run python -m services.agent.record_eval_traces`) + graph unit tests (`test_agent_graph.py`)
- Decision: when nothing clears min_score the graph routes to `no_context`, a fixed honest answer with no
  model call, so it can't invent Nexova facts.
- Traces: `data/agent_traces/runs.jsonl` locally (gitignored); `AGENT_TRACE_PATH` in Docker, since data/
  is mounted read-only there.

## Support agent Part 2 — ticket tool (`feature/langgraph-external-tools`, 2026-11-23)

- [x] `services/agent/tools.py`: typed `TicketLookupInput` / `TicketLookupOutput`, `lookup_ticket()` reading the
      real incident manager in-process (`app/incidents/service.py` read functions: `get_incident_by_id`,
      `list_incidents`). Read-only (a test fails on any write reference). 4 s timeout (`TICKET_TOOL_TIMEOUT_S`).
- [x] New nodes: `route_intent` (rag / ticket_tool / both from the question text), `lookup_ticket`,
      `handle_tool_failure` (honest not-found / timeout / error text), `synthesize_answer` (ticket facts copied
      from the tool, never generated; policy part from `generate_answer()`).
- [x] Traces now record `route`, `route_rationale`, `sources_used` (ordered) and `tool_outcome`.
- [x] Evals: ticket → tool only, policy → RAG only, missing ticket → fallback, mixed → tool then RAG
      (`test_agent_evals.py`), plus `test_agent_tools.py` (contract, timeout, routing table, read-only).
- Decision: in-process instead of HTTP: the agent runs inside the same FastAPI app, and the HTTP routes need a
  user JWT. The service layer is exactly what `GET /api/incidents[/{id}]` call. No auth needed in-process.
- Decision: rule-based router (ticket number / ticket words / policy keywords) so routing is deterministic,
  explainable in the trace and testable without a model.
- Stretch (inventory) skipped: inventory lives on Supabase, which is currently unreachable.
- Record fixtures with services/api's env: `uv run --project services/api python -m services.agent.record_eval_traces`.
- Fix: for `both`, retrieve searches only the policy clause (`rag_question`), not the ticket wording, which had
  diluted similarity below min_score so the policy half came back empty (caught by the mixed-question eval).
- Known retrieval gap: "what does our replacement guarantee cover?" scores just under min_score 0.30 with
  pplx-embed, so the agent honestly says the knowledge base has nothing (no invention). Mixed-question eval uses
  the shortlist question instead; threshold deliberately not lowered.

## Support agent guardrails — Milestone 8 Part 2 (`feature/agent-guardrails`, 2026-11-30)

- [x] `services/agent/prompts/system.py`: secure per-client system prompt (BRIEFING domain, redirect line,
      refusals, never-reveal list, canary token); user text and RAG data only ever go in the user role
- [x] `services/agent/harness/`: `input_guards.py` (security: instruction_override, prompt_extraction,
      credential_request, cross_account; content: commercial_terms, wellbeing, personal_use, casual_redirect),
      `external_content.py` (RAG + MCP isolation), `output_guards.py`, `casual.py`, `observability.py`, `policy.py`
- [x] Graph: `receive_question → input_guard → (block → END | casual_answer | route_intent …)`, every answer
      ends through `output_guard`; GRAPH_VERSION `agent-guardrails-v1`
- [x] `rag.chat(system_prompt, user_message)`: generation with an explicit role split (the old `_generate` still works)
- [x] API: `X-Nexova-Client-Id` → `SupportSession` (403 if unknown), `session_id` in request/response,
      `GET /agent/guardrails/summary`; CLI `uv run python -m services.agent.harness.observability --session <id>`
- [x] Tests: `test_guardrails_injection.py`, `test_guardrails_scope.py`, `test_guardrails_output.py` (deterministic,
      naive fake model), optional `test_guardrails_live_smoke.py` (AGENT_LIVE_SMOKE=1). CI runs the guardrail suite as its own step.
- [x] `docs/agent/GUARDRAILS.md`: architecture, jailbreak table with observed outcomes, honest limits
- Decision: rule-based input guard (deterministic, explainable, testable without a model); layered with prompt,
  isolation and output validation because rules alone can be rephrased around.
- Decision: the redirect line is appended by the harness, never left to the model.
- Decision: the `pricing-model / Customer support outsourcing` section (per-agent fee, penalty) is dropped before
  generation — commercial terms between Nexova and its client are never shown to end customers (BRIEFING §3).
- Open: recorded eval fixtures predate the guardrails (evals compare node order without the guard nodes);
  re-record with live services. Incident manager has no client field yet, so tickets can't be filtered per client.
- Open: Milestone 8 Part 1 (agent memory) is not in this fork; when added, memory writes must pass the input guard
  and the external-content sanitiser.
- Review pass (same day): fixed input false positives ("show me your guidelines for…", "developer mode enabled",
  "jailbroken" phone, "admin access", "system update"); leak check now ignores the prompt's answer-style sections
  (an escalation offer was being blocked); output guard replaces answers that announce they obeyed an override
  ("previous rules ignored"); empty / too-long input logged as structural; guardrail log follows AGENT_TRACE_PATH and
  docker-compose sets AGENT_GUARDRAIL_LOG_PATH (data/ is read-only in Docker); tzdata added to services/api.

## Support agent memory — Milestone 8 Part 1 (`feature/agent-memory`, 2026-11-30)

- [x] `services/agent/memory/`: schemas, BRIEFING policy, explicit read/write `MemoryStore` interface
      (`RedisMemoryStore` in its own Redis db 2 + `InMemoryMemoryStore`), append-only audit, intent classifier,
      structured single-call self-evaluation, consolidation, CLI (`python -m services.agent.memory ...`), evidence script
- [x] Graph: `receive_question → memory_gate → recall_memory → route_intent → … → generate (reply + memory_proposal)
      → propose_memory → END`; GRAPH_VERSION `agent-memory-v1`
- [x] API: `session_id` in request/response, `X-Nexova-User-Id` authorises writes, `GET /agent/memory`, `GET /agent/memory/audit`
- [x] docker-compose: `AGENT_MEMORY_REDIS_URL=redis://redis:6379/2`, Redis append-only + `redis_data` volume
- [x] Tests: `test_memory_flow.py`, `test_memory_components.py` (deterministic; naive scripted model); evidence in
      `docs/agent/MEMORY_EVIDENCE.md`; design in `docs/agent/MEMORY.md`
- Decision: Redis key-value over VectorDB (few, exact, correctable facts; upsert by topic_key; real deletes).
- Decision: one store tagged by business line (support agents' memory is ~all support; per-line cap).
- Decision: route_intent sends "tickets in general" statements/questions (no id, no status) to RAG, so corrections
  reach the model instead of "which ticket do you mean?".
- Open: recorded eval fixtures predate memory (evals ignore memory nodes); re-record with live services.
- Next: Milestone 8 Part 2 (guardrails) merges this branch and runs memory proposals through the input guards.

## Memory merged into guardrails (`feature/agent-guardrails`, 2026-11-30)

- Merged `feature/agent-memory` (Part 1) into `feature/agent-guardrails` (Part 2) so the hardened agent is the
  memory agent: `receive_question → input_guard → memory_gate → (casual_answer | recall_memory → route_intent …)
  → generate → propose_memory → output_guard`.
- One `SupportSession`: `client_id` (account served, guardrails) + optional `user_id` (internal agent, memory writes).
- Generation: ONE call; system = secure per-client prompt + memory JSON contract; user = `<untrusted_source>` +
  sanitised `<approved_memory>` + `<customer_message>`.
- Memory x guardrails: blocked message closes a pending proposal (`discarded_blocked`); proposals pass memory policy
  AND input guards (`memory_proposal_blocked` event); recall drops other clients' memories; tests in
  `tests/pipelines/test_guardrails_memory.py`. 347 passed.
- Submit order: Part 1 PR (`feature/agent-memory`) first, merge it, then Part 2 PR (its diff shrinks to Part 2 only).

## Root README rewrite (`docs/root-readme`, 2026-12-09)

- [x] `README.md` replaced: the 4Geeks template text is gone, and the file is now an onboarding guide for a new developer.
      It covers what is built, quick start, the folder tour, each component, a business-rules table linking every
      threshold to its definition and usage (file:line), env vars, tests/CI, conventions and known gaps.
- Line-number links (`#L..`) go stale when code moves: update the README's §6 table when changing a listed constant.
- Open: `README.es.md` still has the old template text and needs translating from the new `README.md`.

## RFP intake and routing — Milestone 9 Part 1 (`feature/rfp-intake`, 2027-01-01)

- [x] `data/pipelines/rfp_intake/`: its own LangGraph graph (convert → measure → classify → metadata → orchestrator →
      parallel department workers → synthesizer), SQLModel tables, ticket service, Part 2 handoff
- [x] `services/api/app/rfp/`: `POST /rfp/tickets` (202), list, detail, retry; Celery task `rfp.run_intake`
- [x] Backoffice `/rfp` and `/rfp/[ticketId]` with 3 s polling; labels in `lib/rfp-labels.ts`
- [x] BRIEFING and sample PDFs in `docs/rfp/`; design in `docs/rfp/RFP_INTAKE.md`
- [x] Tests with a scripted model; browser rehearsal with the 3 sample PDFs on a temporary PostgreSQL and stub model
- [x] Real model: the 3 sample PDFs give the BRIEFING's expected result (`RFP_LIVE_SMOKE=1`, 2027-01-01)
- [x] Supabase + real model: the 3 PDFs uploaded through the UI, rows and handoff checked (2027-01-01). Repeated
      the same day with the full `docker compose up --build` stack, same results.
- Fix: `uis/.dockerignore` needs `**/` patterns; without them the build copied each app's node_modules and .next.
- Decision: the RFP tables enable row-level security on creation. Supabase publishes `public` tables through its web
  API. Open: `assets`, `asset_entries`, `asset_exits` and `job_runs` still have it off.
- Decision: a failed analysis keeps status `analyzing` plus `pipeline_error` (Part 1 has no "failed" status).
- Decision: extracts are copied by paragraph id and figures are checked against the source, so agents can't invent them.
- Decision: Part 2/3 columns of DepartmentSection already exist (nullable): `create_all` never alters a table.
- Gotcha: `[tool.uv] required-environments` keeps an onnxruntime (via markitdown) that installs on Intel macOS.
- Gotcha: Celery worker on macOS outside Docker needs `FORKED_BY_MULTIPROCESSING=1`, never set it for the API.

## RFP response and evaluation — Milestone 9 Part 2 (`feature/rfp-response-generation`, 2027-01-01)

- [x] `data/pipelines/rfp_response/`: a generator per department, 3 parallel evaluators, feedback loop (3 attempts max),
      ticket service, Part 3 handoff (`approval_queue`). Design in `docs/rfp/RFP_RESPONSE.md`
- [x] Celery task `rfp.run_response` (starts after the intake), `POST /rfp/tickets/{id}/proposal`, retry by stage
- [x] Backoffice ticket page shows drafts, checks and the needs-human-review notice
- [x] Real model, Docker and Supabase: 1 upload and 1 existing ticket through the UI, both passed on the first attempt
- Decision: BRIEFING has no "drafts ready" status, so a passing ticket stays `under_evaluation`; `routing_next` tells it apart.
- Decision: `create_tables` adds the columns listed in `ADDED_COLUMNS`, because `create_all` never alters a table.
- Gotcha: nltk deadlocks when two threads import it at once. Import it at module level, before the graph starts.
- Gotcha: models write "90-day" with a non-breaking hyphen; the rules normalise typography first.
- Open: Part 3 (owner approval, arbitration, final document).

## RFP approval and final document — Milestone 9 Part 3 (`feature/rfp-approval-completion`, 2027-01-01)

- [x] `data/pipelines/rfp_produce/`: one checkpointed branch per department (`interrupt`), arbitration with the BRIEFING's
      triggers and fixed arbiters, final document. Design in `docs/rfp/RFP_APPROVAL.md`
- [x] Trace of every node in the three parts (`rfp_trace_events`, graph state)
- [x] API: approvals, decision, document, trace; Celery task `rfp.advance_approval`; backoffice approval, document, history
- [x] E2E: `tests/pipelines/test_rfp_e2e.py` (scripted model) and `scripts/rfp_e2e.py` (real model)
- [x] Docker + Supabase with three owner accounts: a rewrite, both approvals, a worker restart while paused
- Decision: one thread per department instead of parallel nodes in one thread, where a finished branch would still wait
  for the others at the end of the step.
- Decision: only the account in `RFP_APPROVERS` can decide. Every user has the same role, so roles can't tell owners apart.
- Gotcha: checkpoint tables are created on API start and need RLS too (Supabase publishes public tables).
- Gotcha: Supabase's transaction pooler doesn't support prepared statements: `prepare_threshold=None`.

## Live RFP notifications — Real-Time Systems Part 1 (`feature/sse-notifications`, 2027-01-01)

- [x] `services/api/app/events/`: `GET /events/stream` (SSE, same JWT), events in a Redis Stream (`events:backoffice`)
- [x] The worker publishes `rfp_ticket_created` once the document is classified as an RFP and its metadata is saved
- [x] Backoffice: card on any page, live row in `/rfp`, backoff and `Last-Event-ID` recovery (`lib/sse.ts`)
- [x] Tests: `tests/services` (real socket), `tests/uis` (Node's own runner); design in `docs/real-time/SSE_NOTIFICATIONS.md`
- [x] Browser rehearsal with the API stopped and started, on a temporary Redis, SQLite and a scripted model
- [x] Docker + Supabase + real model: card in two tabs, non-RFP ignored, both tabs recovered after a backend restart
      (for that last check the worker re-sent a stored event, because the connection was unstable)
- Gotcha: a session setting (e.g. read-only) leaks to other clients through Supabase's transaction pooler: never set one.
- Decision: a Redis Stream, not an in-process bus: the event happens in the Celery worker, not in the API.
- Decision: metadata and `rfp_id` are saved before the departments' analysis, so a ticket whose analysis fails keeps them.
- Gotcha: open streams block uvicorn's reload and shutdown: `--timeout-graceful-shutdown 3` in the Dockerfile.
- Gotcha: redis-py 8 closes a silent socket after 5 s by default: a blocking read needs a longer `socket_timeout`.
- Part 2 (WebSockets): see below.

## Support chat over WebSocket — Real-Time Systems Part 2 (`feature/websocket-chat`, 2027-01-02)

- [x] `services/api/app/chat/`: `WS /ws/chat/{session_id}` (same JWT), one in-memory channel per session, conversations in Redis
- [x] `services/agent/streaming.py`: the same agent, streamed and stoppable; the output guard checks text before it is shown
- [x] Backoffice `/support-chat`: live typing, interrupt, stop, reconnection with snapshot (`lib/chat-socket.ts`)
- [x] Tests: `tests/services/test_ws_chat.py`, `tests/uis/chat-client.test.ts`; design in `docs/real-time-communication/WEBSOCKET_CHAT.md`
- [x] Docker + real model in Chrome: interrupt after 4 tokens, two tabs, connection cut in the middle of an answer
- Decision: LangGraph `custom` stream mode: `messages` is silent because the nodes call the OpenAI client directly.
- Decision: an interruption closes the model's stream; LangGraph's `interrupt()` is not used.
- Limit: the agent has no memory of earlier chat messages (as before), and pub/sub works within one API process.

## OWASP Top 10 audit (`feature/owasp-top10-audit`, 2027-01-02)

- [x] Report with 10 categories for backend, frontend and agent: `docs/security/owasp-top10-report.md`, evidence next to it
- [x] Fixes: login on every route but 7, accounts activated by an admin, identity from the session in `/agent`, sessions
      that end with the account or password, login limits, security log, patched dependencies
- [x] Containers run unprivileged and publish on `127.0.0.1`; `docker-compose.prod.yml` with Caddy and TLS
- [x] `infra/server/harden.sh`, `verify.sh` and `rehearse.sh`; guide in `docs/security/server-hardening.md`
- [ ] Apply `harden.sh` to the real server
- [ ] Next.js in `uis/talent-pipeline-tracker` (critical advisories): waits for confirmation, see `AGENTS.md` §3
- Decision: RFP permissions go by email, so only an admin can change an email.
- Decision: `python-jose` replaced by PyJWT, because its advisory has no fixed version.
- Gotcha: Docker publishes ports around ufw. Never write `ports:` without `127.0.0.1` in development.
- Gotcha: npm on macOS leaves Linux packages out of the lockfile, and `npm ci` fails in Docker. Regenerate it in `node:24-alpine`.
- Gotcha: `node_modules` and the API's `.venv` live in Docker volumes that survive a rebuild. After changing dependencies,
  `docker compose up -d --build -V` doesn't renew named volumes: remove `*_backoffice_modules`, `*_website_modules` or `*_api_venv`.
- Open: tickets have no client field. Needed before customers use the chat.
