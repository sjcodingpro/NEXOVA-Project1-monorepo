# Nexova Monorepo

The engineering monorepo for **Nexova**, a human-resources consulting and talent-acquisition firm
(founded 2011, HQ in Valencia, Spain, office in Miami, ~120 employees). Nexova has three business
lines: executive headhunting, customer-support outsourcing for tech companies, and corporate training.

This repo replaces Nexova's manual processes (CVs by email, a hiring spreadsheet, tribal knowledge)
with real software: a public website, internal web apps, one central API, data pipelines, a sales
forecast model, a sales knowledge-base assistant (RAG), and a customer-support AI agent with memory
and guardrails.

> _Spanish version: [README.es.md](./README.es.md) (not yet updated to match this file)._
>
> The project started from the 4Geeks Academy AI Engineering monorepo template. Each feature was
> built as a course milestone, which is why docs mention "Milestone 7", "Ticket #SEC-114", etc.

---

## Contents

1. [Read these first](#1-read-these-first)
2. [What is built, at a glance](#2-what-is-built-at-a-glance)
3. [Quick start](#3-quick-start)
4. [Repository tour](#4-repository-tour)
5. [Components in detail](#5-components-in-detail)
6. [Business rules and thresholds: where they live](#6-business-rules-and-thresholds-where-they-live)
7. [Configuration (environment variables)](#7-configuration-environment-variables)
8. [Testing and CI](#8-testing-and-ci)
9. [Working in this repo (conventions)](#9-working-in-this-repo-conventions)
10. [Known gaps and open items](#10-known-gaps-and-open-items)
11. [Further reading](#11-further-reading)

---

## 1. Read these first

| File | Why |
|---|---|
| [CONTEXT.md](./CONTEXT.md) | The company briefing. Source of truth for every business fact, label, and form rule. Do not edit without approval. |
| [memory-bank/projectbrief.md](./memory-bank/projectbrief.md) | Why each part of the repo exists and which business problem it solves. |
| [memory-bank/techContext.md](./memory-bank/techContext.md) | Stacks and architectural decisions per app. |
| [memory-bank/progress.md](./memory-bank/progress.md) | Running log: what is done, decisions made, gotchas, open items. The most up-to-date history of the project. |
| [AGENTS.md](./AGENTS.md) | Required workflow for anyone (human or AI coding agent) committing here. |
| [docs/ARCHITECTURE_PROPOSAL.md](./docs/ARCHITECTURE_PROPOSAL.md) | Why the backend is a single "modular monolith" FastAPI app. |

---

## 2. What is built, at a glance

```mermaid
flowchart LR
  subgraph Browser
    W[uis/website<br/>public site + talent form]
    B[uis/backoffice<br/>internal Next.js app]
    T[uis/talent-pipeline-tracker<br/>candidate pipeline]
  end
  B -->|JWT| API[services/api<br/>FastAPI :8000]
  T --> EXT[(4Geeks Talent Tracker<br/>sandbox API)]
  API --> TDB[(TinyDB db.json<br/>users, suppliers, incidents)]
  API --> PG[(Postgres / Supabase<br/>inventory, telemetry, reporting)]
  API --> Q[(Qdrant<br/>nexova_knowledge)]
  API --> AG[services/agent<br/>LangGraph support agent]
  AG --> Q
  AG -->|OAuth client-credentials| MCP[mcps/company-tools<br/>MCP server :8010]
  MCP --> API
  AG --> R[(Redis db 2<br/>agent memory)]
  API --> CW[Celery worker<br/>Redis db 0]
  PIPE[data/pipelines<br/>Prefect weekly KPIs] --> PG
  NJ[scripts/nightly_export.py<br/>cron 02:00] --> PIPE
```

| Component | What it does | Stack | Folder |
|---|---|---|---|
| Public website | Landing page + talent registration form (EN/ES) | Static HTML, Tailwind 3, vanilla JS | [uis/website](./uis/website) |
| Backoffice | Internal app: login, incidents, inventory, suppliers, weekly reporting, Sales Assistant | Next.js 16, React 19, Tailwind 4 | [uis/backoffice](./uis/backoffice) |
| Talent Pipeline Tracker | Nexova's own internal hiring pipeline | Next.js 16, React 19 | [uis/talent-pipeline-tracker](./uis/talent-pipeline-tracker) |
| Nexova API | One central backend for every domain | FastAPI, uv, TinyDB + Postgres (SQLModel), Celery | [services/api](./services/api) |
| Support agent | First-line customer-support agent with RAG, ticket lookup, memory and guardrails | LangGraph | [services/agent](./services/agent) |
| Sales knowledge base (RAG) | Answers sales questions from 4 company docs | Qdrant + OpenAI-compatible 4Geeks LLM gateway | [data/process/rag.py](./data/process/rag.py), [data/pipelines/rag.py](./data/pipelines/rag.py) |
| company-tools MCP server | Gives AI agents scoped, OAuth-protected access to incidents and inventory | FastMCP, mcpauth | [mcps/company-tools](./mcps/company-tools) |
| Weekly KPI pipeline | Turns telemetry events into weekly office/programme performance | Prefect, pandas, Postgres | [data/pipelines/pipeline.py](./data/pipelines/pipeline.py) |
| Nightly export job | Backs up yesterday's telemetry to CSV, then runs the KPI pipeline | Python + cron | [scripts/nightly_export.py](./scripts/nightly_export.py) |
| Sales forecast | 24-month revenue forecast (Random Forest) + time-aware evaluation | scikit-learn | [scripts/train_sales_forecast.py](./scripts/train_sales_forecast.py) |

---

## 3. Quick start

### Prerequisites

- Docker + Docker Compose
- [uv](https://docs.astral.sh/uv/) for all Python work. **Use uv only, not pip or pipenv** (see [progress.md](./memory-bank/progress.md)).
- Node.js 20+ if you run a UI outside Docker

### Run the full stack

```bash
cp .env.example .env          # then fill in the values, see section 7
docker compose up --build
```

[docker-compose.yml](./docker-compose.yml) starts:

| Service | URL / port | Notes |
|---|---|---|
| `backend` | http://localhost:8000 (Swagger at `/docs`) | FastAPI, hot reload. Mounts `data/` and `services/agent/` read-only. |
| `ui` | http://localhost:3000 (website), http://localhost:3001 (backoffice) | Started by [uis/start.sh](./uis/start.sh). The talent tracker is **not** in this container. |
| `worker` | – | Celery worker, queues `default,dlq` |
| `flower` | http://localhost:5555 | Celery monitoring |
| `redis` | 6379 | db 0 = Celery broker, db 2 = agent memory. Append-only, persisted in `redis_data`. |
| `qdrant` | http://localhost:6333 | Vector store, persisted in `qdrant_data` |

**The API will not start without `DATABASE_URL`** (Supabase Postgres). See [services/api/app/database.py:61](./services/api/app/database.py#L61).

### One-time setup after the stack is up

```bash
# Index the sales knowledge base into Qdrant (needs RAG_* vars in .env)
uv run python -m data.process.rag

# Seed the API's data
cd services/api && uv run seed                                       # base data (services/api/seed.py)
cd services/api && uv run python ../../scripts/seed_incidents.py     # incidents from scripts/incidents-nexova.csv
cd services/api && uv run python ../../scripts/seed_inventory.py     # Supabase inventory tables
```

### Run pieces individually

```bash
# API only
cd services/api && uv run uvicorn app.main:app --reload --port 8000

# MCP server (not part of docker compose)
cd mcps/company-tools && uv sync && uv run uvicorn server:app --host 127.0.0.1 --port 8010

# Any UI
cd uis/<app> && npm install && npm run dev
```

---

## 4. Repository tour

Folders that contain real code are listed first. The rest still hold only the template README.

| Folder | What is actually in it |
|---|---|
| [uis/](./uis) | Three independent frontends, each with its own `package.json` and README. No shared build. |
| [services/api/](./services/api) | The FastAPI app. One sub-package per domain under [app/](./services/api/app). Own `pyproject.toml` and tests. |
| [services/agent/](./services/agent) | The LangGraph support agent. It is imported by the API, not run on its own. |
| [services/job_runner.py](./services/job_runner.py) | Locking and idempotency for the nightly job (Postgres `public.job_runs`). |
| [mcps/company-tools/](./mcps/company-tools) | MCP server exposing incident and inventory tools to AI agents. |
| [data/raw/](./data/raw) | `nexova_sales.csv` (forecast input) and `telemetry_*.csv` (backups written by the nightly export). |
| [data/process/](./data/process) | Pure transforms: weekly KPI logic and RAG indexing. |
| [data/pipelines/](./data/pipelines) | Prefect flow, DB helpers, RAG retrieval and generation, and [sql/](./data/pipelines/sql) schemas. |
| [data/eval/](./data/eval) | RAG recall test set and report, forecast metrics and plots, pipeline snapshot. |
| [scripts/](./scripts) | Seeders, incident CSV analyzer, nightly export + crontab, forecast training and evaluation. |
| [tests/](./tests) | Root test suite: [tests/pipelines](./tests/pipelines) (data, forecast, RAG, agent) and [tests/mcps](./tests/mcps). |
| [docs/](./docs) | Architecture, auth plan, RAG design, agent guardrails and memory, telemetry plan, knowledge-base source docs. |
| [memory-bank/](./memory-bank) | Persistent project context for coding agents (and humans). |
| [.agents/](./.agents) | Config for **coding** agents: [rules](./.agents/rules) and [skills](./.agents/skills). Not product code. |
| [.github/workflows/](./.github/workflows) | CI ([pipeline-tests.yml](./.github/workflows/pipeline-tests.yml)). |
| [packages/shared/](./packages/shared) | `@repo/shared-types`. Placeholder `Id` / `BaseEntity` types only. |
| [skills/](./skills) | Product skills. Only [data-analysis](./skills/data-analysis) has content. |
| `agents/`, `workflows/`, `infra/`, `internal/`, `shared/` | Template placeholders, nothing built yet. The real agent lives in `services/agent/`. |

**Two Python projects, two lockfiles.** The root [pyproject.toml](./pyproject.toml) / `uv.lock` covers the data, ML,
agent and test tooling. [services/api/pyproject.toml](./services/api/pyproject.toml) is the API's own uv project.
Some commands therefore use `uv run --project services/api ...`.

---

## 5. Components in detail

### 5.1 Public website: `uis/website`

Business owner: Carmen Ruiz, Head of Marketing. The spec is in [CONTEXT.md](./CONTEXT.md).

- Pages: [index.html](./uis/website/index.html) (landing page, includes Schema.org `Organization` JSON-LD)
  and [application.html](./uis/website/application.html) (talent registration form). Spanish versions are
  `index.es.html` and `application.es.html`.
- Form validation: [validation.js](./uis/website/validation.js). The form only **simulates** submission
  and sends nothing to the API yet.
- Commands: `npm run build` (Tailwind), `npm run dev` (watcher + server on :3000), `npm run build:vercel`
  (writes `public/`, see [vercel.json](./uis/website/vercel.json)).

### 5.2 Backoffice: `uis/backoffice`

The internal home for operations tooling.

- Screens under [app/](./uis/backoffice/app): login, register, forgot and reset password, account,
  `incidents`, `inventory/products`, `inventory/orders/{inbound,outbound}`, `suppliers`, `reporting`,
  and `knowledge` (labelled **Sales Assistant** in the nav).
- API access: [lib/api-client.ts](./uis/backoffice/lib/api-client.ts). `apiFetch`
  ([:75](./uis/backoffice/lib/api-client.ts#L75)) adds `Authorization: Bearer <token>` and redirects to
  `/login` on a 401. The token is kept in `localStorage` ([lib/auth.ts](./uis/backoffice/lib/auth.ts)).
  Inventory uses its own base URL ([lib/inventory.ts](./uis/backoffice/lib/inventory.ts)).
- Route guards: [components/RequireAuth.tsx](./uis/backoffice/components/RequireAuth.tsx) and
  [lib/useRequireAuth.ts](./uis/backoffice/lib/useRequireAuth.ts).
- Client telemetry: [lib/telemetry.ts](./uis/backoffice/lib/telemetry.ts) and
  [lib/telemetry-domain.ts](./uis/backoffice/lib/telemetry-domain.ts). Event design is in
  [docs/telemetry/](./docs/telemetry).

### 5.3 Talent Pipeline Tracker: `uis/talent-pipeline-tracker`

Nexova's own internal hiring pipeline (owner: Elena Vargas, L&D). It talks to the external **4Geeks Talent
Tracker sandbox API**, not to `services/api`. See [lib/api.ts](./uis/talent-pipeline-tracker/lib/api.ts).
Raw status and stage values always go through [lib/labels.ts](./uis/talent-pipeline-tracker/lib/labels.ts).
**This app is a delivered milestone. Change it only as a deliberate task** ([AGENTS.md §3](./AGENTS.md)).

### 5.4 Nexova API: `services/api`

Entry point: [app/main.py](./services/api/app/main.py) (`app.main:app`). Routers are registered at
[main.py:51-61](./services/api/app/main.py#L51-L61).

| Prefix | Purpose | Router |
|---|---|---|
| `/auth` | Login, `/me`, forgot, reset and change password | [auth/router.py](./services/api/app/auth/router.py) |
| `/users`, `/profiles` | User CRUD; profile of the current user | [users/router.py](./services/api/app/users/router.py), [profiles/router.py](./services/api/app/profiles/router.py) |
| `/suppliers` | Supplier directory, rating, status | [suppliers/router.py](./services/api/app/suppliers/router.py) |
| `/api/incidents` | Incident manager, CSV analyze/export, summary, status changes | [incidents/router.py](./services/api/app/incidents/router.py) |
| `/inventory` | Products, inbound and outbound orders, stock | [inventory/router.py](./services/api/app/inventory/router.py) |
| `/telemetry` | Ingest events; build reports (async via Celery) | [telemetry/router.py](./services/api/app/telemetry/router.py) |
| `/reporting` | Weekly office/programme KPIs; trigger the pipeline | [reporting/router.py](./services/api/app/reporting/router.py) |
| `/tasks` | Celery task status, dead-letter queue | [tasks/router.py](./services/api/app/tasks/router.py) |
| `/knowledge` | `POST /query`: Sales Assistant (RAG) | [knowledge/router.py](./services/api/app/knowledge/router.py) |
| `/agent` | `POST /query`, guardrail summary, memory, traces | [agent/router.py](./services/api/app/agent/router.py) |

- **Auth**: local JWT (HS256) with bcrypt passwords. See [auth/security.py](./services/api/app/auth/security.py):
  algorithm at [:22](./services/api/app/auth/security.py#L22), `get_current_user` at
  [:126](./services/api/app/auth/security.py#L126). Reset emails go through Resend
  ([auth/email.py](./services/api/app/auth/email.py)). Design notes: [docs/AUTH_IMPLEMENTATION_PLAN.md](./docs/AUTH_IMPLEMENTATION_PLAN.md).
- **Storage** ([app/database.py](./services/api/app/database.py)) is split in two. TinyDB (`services/api/db.json`)
  holds users, profiles, suppliers and incidents. Postgres on Supabase via SQLModel holds inventory, telemetry
  and reporting. There are no migrations: tables are created on startup, and pipeline tables come from
  [data/pipelines/sql/](./data/pipelines/sql).
- **Background jobs**: Celery ([app/celery_app.py](./services/api/app/celery_app.py)), explained in
  [services/api/ASYNC_TASKS.md](./services/api/ASYNC_TASKS.md).
- **Config**: no settings class. Values are read from the environment after `load_dotenv()`.

### 5.5 Support agent: `services/agent`

Nexova's first-line customer-support agent (Customer Support, Roberto Díaz). It is the first Nexova system open
to **external** users, so nothing a user sends is trusted. It answers from the knowledge base (RAG) and looks up
tickets through the MCP server. It is served by `POST /agent/query`.

Graph ([graph.py](./services/agent/graph.py), version `agent-guardrails-v1` at
[:43](./services/agent/graph.py#L43)), simplified:

```
receive_question → input_guard → memory_gate → (casual_answer | recall_memory → route_intent
  → retrieve / lookup_ticket → generate → propose_memory) → output_guard → answer
```

| Piece | File | Docs |
|---|---|---|
| Graph and entry point (`run_agent`) | [graph.py:116](./services/agent/graph.py#L116) | docstring at top of file |
| Nodes | [nodes.py](./services/agent/nodes.py) | |
| Ticket tool (MCP client, read-only) | [tools.py](./services/agent/tools.py), OAuth token in [auth.py](./services/agent/auth.py) | |
| Guardrails | [harness/](./services/agent/harness): `input_guards.py`, `external_content.py`, `output_guards.py`, `policy.py`, `observability.py` | [docs/agent/GUARDRAILS.md](./docs/agent/GUARDRAILS.md) |
| System prompt | [prompts/system.py](./services/agent/prompts/system.py) | |
| Memory | [memory/](./services/agent/memory): policy, store (Redis or in-memory), confirm, consolidate, audit | [docs/agent/MEMORY.md](./docs/agent/MEMORY.md), [MEMORY_EVIDENCE.md](./docs/agent/MEMORY_EVIDENCE.md) |
| LLM call | [llm.py](./services/agent/llm.py) → `chat()` in [data/pipelines/rag.py:139](./data/pipelines/rag.py#L139) | |
| Traces | [tracing.py](./services/agent/tracing.py) → `data/agent_traces/runs.jsonl` (gitignored) | |

Every `/agent` route needs a login, and the user comes from it. Only an admin can choose another client account with
`X-Nexova-Client-Id`. Security: [docs/security/owasp-top10-report.md](./docs/security/owasp-top10-report.md). Known clients are in `DEMO_CLIENTS`
([harness/policy.py:48](./services/agent/harness/policy.py#L48)) and can be overridden with `NEXOVA_SUPPORT_CLIENTS`.

Useful CLIs:

```bash
uv run python -m services.agent.memory list|pending|audit|consolidate
uv run python -m services.agent.harness.observability --session <id>
uv run --project services/api python -m services.agent.record_eval_traces   # re-record eval fixtures (live services)
```

### 5.6 Sales knowledge base (RAG)

Users: Nexova's sales team. Full design: [docs/rag/rag-design.md](./docs/rag/rag-design.md).

1. Source docs: [docs/company-knowledge-base/](./docs/company-knowledge-base) (service lines, pricing model,
   hiring-process SLA, objection handling).
2. Indexing: [data/process/rag.py](./data/process/rag.py) chunks them and writes 15 points to the Qdrant collection
   `nexova_knowledge`. Run `uv run python -m data.process.rag` again after any doc change.
3. Query: [data/pipelines/rag.py](./data/pipelines/rag.py) provides `retrieve()`
   ([:84](./data/pipelines/rag.py#L84)), `generate_answer()` and `query()`. It is called by
   `POST /knowledge/query` and by the agent.
4. Models come from the 4Geeks LLM gateway: embeddings `pplx-embed-v1-0.6b`, generation `deepseek-v4-flash`.
   Student API keys expire, so regenerate one if calls start failing with auth errors.

### 5.7 company-tools MCP server: `mcps/company-tools`

Lets AI agents use company systems without direct database access. Full README:
[mcps/company-tools/README.md](./mcps/company-tools/README.md).

| Tool | Scope | Defined at |
|---|---|---|
| `get_incident` | `incidents:read` | [tools.py:95](./mcps/company-tools/tools.py#L95) |
| `list_incidents` | `incidents:read` | [tools.py:114](./mcps/company-tools/tools.py#L114) |
| `create_incident` | `incidents:write` | [tools.py:137](./mcps/company-tools/tools.py#L137) |
| `update_incident_status` | `incidents:write` | [tools.py:165](./mcps/company-tools/tools.py#L165) |
| `query_inventory` (read-only) | `inventory:read` | [tools.py:194](./mcps/company-tools/tools.py#L194) |

- Auth: [auth.py](./mcps/company-tools/auth.py) validates bearer JWTs (for example from Auth0) against the issuer's
  JWKS. Scopes are at [auth.py:50](./mcps/company-tools/auth.py#L50). There is deliberately **no inventory write scope**.
- App factory: [server.py:121](./mcps/company-tools/server.py#L121). Error codes: [errors.py](./mcps/company-tools/errors.py).
- The support agent only uses the two `incidents:read` tools.

### 5.8 Weekly KPI pipeline and nightly job

- **Flow**: [data/pipelines/pipeline.py:112](./data/pipelines/pipeline.py#L112) (`weekly_office_performance_flow`).
  It runs extract → transform → load → snapshot. The transform is
  [data/process/weekly_office_performance.py](./data/process/weekly_office_performance.py) and the DB helpers are
  in [pipeline_db.py](./data/pipelines/pipeline_db.py).
- **Input**: rows in Postgres `public.telemetry_events`, **not** the CSVs in `data/raw/`.
  **Output**: `reporting.weekly_office_program_performance` plus a run log in `reporting.pipeline_runs`
  ([sql/001_reporting_schema.sql](./data/pipelines/sql/001_reporting_schema.sql)).
- **Run**: `cd services/api && uv run python ../../data/pipelines/pipeline.py [--weeks-back N] [--trigger manual]`,
  or `POST /reporting/pipeline-runs`. Design: [PIPELINE_DESIGN.md](./data/pipelines/PIPELINE_DESIGN.md).
- **Nightly job**: [scripts/nightly_export.py](./scripts/nightly_export.py) exports yesterday's telemetry to
  `data/raw/telemetry_<date>.csv`, then runs the flow. Locking and "already done" checks are in
  [services/job_runner.py](./services/job_runner.py) and
  [sql/002_job_runs.sql](./data/pipelines/sql/002_job_runs.sql). Schedule:
  [scripts/nightly_export.crontab](./scripts/nightly_export.crontab) (02:00 daily).

### 5.9 Sales forecast

- Train: `uv run python scripts/train_sales_forecast.py`. Random Forest, 8 years train / 2 years test, recursive
  24-month forecast with a P5–P95 band. Input: [data/raw/nexova_sales.csv](./data/raw/nexova_sales.csv). Output:
  [data/eval/sales_forecast/](./data/eval/sales_forecast).
- Evaluate: `uv run python scripts/evaluate_sales_forecast.py`. 5-fold time-series CV, learning curve and a
  `min_samples_leaf` sweep. Output: [data/eval/model_evaluation/](./data/eval/model_evaluation) and
  [data/eval/evaluation_report.md](./data/eval/evaluation_report.md).
- Model choice and what each metric means: [scripts/SALES_FORECAST.md](./scripts/SALES_FORECAST.md). The primary
  metric is RMSE.

---

## 6. Business rules and thresholds: where they live

Each row gives the rule, the file and line where it is **defined**, and where it is **enforced or used**.
Change a rule at its definition. Tests that pin it are in [tests/](./tests).

### Website talent form (spec: [CONTEXT.md](./CONTEXT.md))

| Rule | Defined / enforced in |
|---|---|
| Full name has at least 2 words | [validation.js:39](./uis/website/validation.js#L39) `validateFullName` |
| Email format | [validation.js:47](./uis/website/validation.js#L47) `validateEmail` |
| Phone starts with `+` and a country code | [validation.js:55](./uis/website/validation.js#L55) `validatePhone` |
| Years of experience between 0 and 50 | [validation.js:72](./uis/website/validation.js#L72) `validateYears` |
| LinkedIn optional, http(s) URL if given | [validation.js:105](./uis/website/validation.js#L105) `validateLinkedin` |
| Comments ≤ 500 characters, with counter | [validation.js:37](./uis/website/validation.js#L37) `COMMENTS_MAX`, used by `validateComments` at [:119](./uis/website/validation.js#L119) |
| Data-policy checkbox required | [validation.js:127](./uis/website/validation.js#L127) `validateConsent` |

### UI display rules

| Rule | Defined | Used |
|---|---|---|
| Never show raw API enum values; always map them to labels | [.agents/rules/no-raw-api-values-in-ui.md](./.agents/rules/no-raw-api-values-in-ui.md) | [talent-pipeline-tracker/lib/labels.ts:8](./uis/talent-pipeline-tracker/lib/labels.ts#L8) (`STATUS_LABELS`, `STAGE_LABELS`) |
| Low-stock badge below 10 units (0 = out of stock) | [inventory/products/page.tsx:23](./uis/backoffice/app/inventory/products/page.tsx#L23) `LOW_STOCK_THRESHOLD` | same file [:29](./uis/backoffice/app/inventory/products/page.tsx#L29) |
| Telemetry: stock threshold event when stock drops from ≥10 to <10 | [lib/telemetry-domain.ts:16](./uis/backoffice/lib/telemetry-domain.ts#L16) `MINIMUM_STOCK_THRESHOLD` | [inventory/orders/outbound/page.tsx:161](./uis/backoffice/app/inventory/orders/outbound/page.tsx#L161) |
| Telemetry: kit cost variance event above 10% | [lib/telemetry-domain.ts:17](./uis/backoffice/lib/telemetry-domain.ts#L17) `COST_VARIANCE_THRESHOLD` | same file [:81](./uis/backoffice/lib/telemetry-domain.ts#L81) |

### Support agent guardrails (spec: [docs/agent/GUARDRAILS.md](./docs/agent/GUARDRAILS.md))

| Rule | Defined | Used |
|---|---|---|
| Max question length 1000 chars | [nodes.py:58](./services/agent/nodes.py#L58) `MAX_QUESTION_CHARS` | [nodes.py:111](./services/agent/nodes.py#L111) |
| Input classification (override, prompt/credential extraction, cross-account, commercial terms, personal use, casual) | [harness/input_guards.py](./services/agent/harness/input_guards.py), rules listed in the module docstring | `classify` at [:265](./services/agent/harness/input_guards.py#L265), called by the `input_guard` node ([nodes.py:326](./services/agent/nodes.py#L326)) |
| Allowed support topics | [harness/policy.py:32](./services/agent/harness/policy.py#L32) `IN_DOMAIN_TOPICS` | [prompts/system.py:69](./services/agent/prompts/system.py#L69) |
| Commercial terms between Nexova and its client are never shown to end customers | [harness/policy.py:44](./services/agent/harness/policy.py#L44) `RESTRICTED_SOURCES` | [harness/external_content.py:76](./services/agent/harness/external_content.py#L76) |
| Known client accounts | [harness/policy.py:48](./services/agent/harness/policy.py#L48) `DEMO_CLIENTS` | `SupportSession` at [policy.py:74](./services/agent/harness/policy.py#L74) |
| Prompt-leak canary token | [prompts/system.py:20](./services/agent/prompts/system.py#L20) `CANARY` | [harness/output_guards.py:87](./services/agent/harness/output_guards.py#L87) |
| Answer ≤ 3000 chars, casual answer ≤ 400 chars | [harness/output_guards.py:33-34](./services/agent/harness/output_guards.py#L33-L34) | `validate_output` at [:121](./services/agent/harness/output_guards.py#L121), node at [nodes.py:372](./services/agent/nodes.py#L372) |
| Secrets that must never appear in an answer | [harness/output_guards.py:40](./services/agent/harness/output_guards.py#L40) `SECRET_ENV_VARS` | `validate_output` |
| Ticket tool timeout 4 s; list at most 5 tickets | [tools.py:36-37](./services/agent/tools.py#L36-L37) | [tools.py](./services/agent/tools.py) |

### Support agent memory (spec: [docs/agent/MEMORY.md](./docs/agent/MEMORY.md))

| Rule | Defined | Used |
|---|---|---|
| What may and may not be remembered | [memory/policy.py:64](./services/agent/memory/policy.py#L64) `forbidden_reason`, [:80](./services/agent/memory/policy.py#L80) `validate_proposal` | `propose_memory` node in [nodes.py](./services/agent/nodes.py) |
| Confirmation classifier confidence ≥ 0.75 | [memory/confirm.py:26](./services/agent/memory/confirm.py#L26) | [confirm.py:124](./services/agent/memory/confirm.py#L124) |
| Recall needs ≥ 2 shared content words | [memory/store.py:55](./services/agent/memory/store.py#L55) `MIN_OVERLAP` | [store.py:80](./services/agent/memory/store.py#L80) |
| Pending proposal expires after 30 min | [memory/schemas.py:18](./services/agent/memory/schemas.py#L18) `PENDING_TTL` | [schemas.py:96](./services/agent/memory/schemas.py#L96) |
| Memory TTL 120 days, max 150 per business line, near-duplicate similarity 0.6 | [memory/consolidate.py:31-33](./services/agent/memory/consolidate.py#L31-L33) | same file, e.g. [:60](./services/agent/memory/consolidate.py#L60) |

### RAG

| Rule | Defined | Used |
|---|---|---|
| Minimum similarity 0.30 (env `RAG_MIN_SCORE`); below it the agent says it has no answer instead of guessing | [data/pipelines/rag.py:23](./data/pipelines/rag.py#L23) | [rag.py:91](./data/pipelines/rag.py#L91) |
| Max chunk size 1400 chars, never split mid-line | [data/process/rag.py:39](./data/process/rag.py#L39) | same file |
| Indexed source documents | [data/process/rag.py:31](./data/process/rag.py#L31) `SOURCE_FILES` | `setup()` in the same file |
| Retrieval quality target: Recall@3 ≥ 80% (current 92.9%) | [data/eval/rag_recall.py:5](./data/eval/rag_recall.py#L5) | [rag_recall_report.json](./data/eval/rag_recall_report.json), test set [test-queries.json](./data/eval/test-queries.json) |

### MCP server

| Rule | Defined |
|---|---|
| Incident lifecycle: open → in_progress → resolved; open or in_progress → discarded | [tools.py:38](./mcps/company-tools/tools.py#L38) |
| Inventory is read-only: write operations are rejected before the scope check | [tools.py:28-29](./mcps/company-tools/tools.py#L28-L29) |
| Only `operation`, `product_id`, `office`, `search` accepted for inventory | [server.py:62](./mcps/company-tools/server.py#L62) |
| OAuth scopes | [auth.py:50](./mcps/company-tools/auth.py#L50) |

### Data pipeline and jobs

| Rule | Defined | Used |
|---|---|---|
| Office currency (valencia = EUR, miami = USD) | [weekly_office_performance.py:6](./data/process/weekly_office_performance.py#L6) `OFFICE_CURRENCY` | row validation at [:50-58](./data/process/weekly_office_performance.py#L50-L58) |
| Rejected rows are counted, never silently dropped | [weekly_office_performance.py:59](./data/process/weekly_office_performance.py#L59) | `rows_rejected` in the run log |
| Telemetry event types used by the pipeline | [pipeline_db.py:25](./data/pipelines/pipeline_db.py#L25) `EVENT_TYPES` | extract step |
| One run at a time; a run stuck over 30 min is marked failed | [pipeline_db.py:24](./data/pipelines/pipeline_db.py#L24) `STALE_RUN_MINUTES` | [pipeline_db.py:86](./data/pipelines/pipeline_db.py#L86) |
| Incident CSV validation rules | [scripts/analyze.py:36](./scripts/analyze.py#L36) `RULES`, API copy in [incidents/logic.py:50](./services/api/app/incidents/logic.py#L50) | [scripts/seed_incidents.py](./scripts/seed_incidents.py) |

### Sales forecast

| Rule | Defined | Used |
|---|---|---|
| 8 years train / 2 years test | [train_sales_forecast.py:70](./scripts/train_sales_forecast.py#L70) | `split_train_test` at [:143](./scripts/train_sales_forecast.py#L143) |
| Refuse to train on under 24 feature months | [train_sales_forecast.py:76](./scripts/train_sales_forecast.py#L76) `MIN_TRAIN_FEATURE_MONTHS` | `train_model` at [:238](./scripts/train_sales_forecast.py#L238), [evaluate_sales_forecast.py:280](./scripts/evaluate_sales_forecast.py#L280) |
| Input data checks and seasonality checks | [train_sales_forecast.py:102](./scripts/train_sales_forecast.py#L102) `load_sales`, [:155](./scripts/train_sales_forecast.py#L155) `validate_patterns` | `run()` |
| Metrics (RMSE, MAE, MAPE, R², Gini, PSI, band coverage) | [train_sales_forecast.py:321](./scripts/train_sales_forecast.py#L321) `compute_metrics` | [data/eval/sales_forecast/metrics.json](./data/eval/sales_forecast) |
| Time-series CV: 5 folds of 12 months | [evaluate_sales_forecast.py:82](./scripts/evaluate_sales_forecast.py#L82) | same file |

---

## 7. Configuration (environment variables)

Copy [.env.example](./.env.example) to `.env` at the repo root. **Never commit `.env` or any `.env.local`.**
The comments in `.env.example` explain why browser-facing URLs use `localhost` rather than Docker service names.

| Group | Variables | Read by |
|---|---|---|
| Database | `DATABASE_URL` (Supabase Postgres, required) | [services/api/app/database.py](./services/api/app/database.py), pipelines, nightly job |
| Auth | `JWT_SECRET_KEY`, `ACCESS_TOKEN_EXPIRE_MINUTES`, `RESET_TOKEN_EXPIRE_MINUTES` | [auth/security.py](./services/api/app/auth/security.py) |
| Email | `RESEND_API_KEY`, `RESEND_FROM_ADDRESS`, `FRONTEND_URL` | [auth/email.py](./services/api/app/auth/email.py) |
| CORS | `CORS_ORIGIN_REGEX` | [app/main.py](./services/api/app/main.py) |
| Frontends | `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_INVENTORY_API_URL`, `NEXT_PUBLIC_TELEMETRY_ENDPOINT`, `TELEMETRY_ENDPOINT` | backoffice, tracker (each also has its own `.env.example`) |
| RAG / LLM | `RAG_BASE_URL`, `RAG_API_KEY`, `RAG_EMBED_MODEL`, `RAG_GEN_MODEL`, `QDRANT_URL`, `RAG_MIN_SCORE` | [data/pipelines/rag.py](./data/pipelines/rag.py), [data/process/rag.py](./data/process/rag.py) |
| Agent → MCP | `AGENT_MCP_URL`, `AGENT_OAUTH_TOKEN_URL`, `AGENT_OAUTH_CLIENT_ID`, `AGENT_OAUTH_CLIENT_SECRET`, `AGENT_OAUTH_AUDIENCE`, `TICKET_TOOL_TIMEOUT_S` | [services/agent/tools.py](./services/agent/tools.py), [services/agent/auth.py](./services/agent/auth.py) |
| Agent storage | `AGENT_TRACE_PATH`, `AGENT_GUARDRAIL_LOG_PATH`, `AGENT_MEMORY_REDIS_URL`, `AGENT_MEMORY_AUDIT_PATH`, `NEXOVA_SUPPORT_CLIENTS` | set for Docker in [docker-compose.yml](./docker-compose.yml) |
| Celery | `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND` | [app/celery_app.py](./services/api/app/celery_app.py) |
| MCP server | `MCP_AUTH_ISSUER`, `MCP_AUTH_AUDIENCE`, `MCP_RESOURCE_URL`, `INCIDENTS_API_URL`, `INCIDENTS_API_EMAIL`, `INCIDENTS_API_PASSWORD`, `INVENTORY_API_URL`, … | [mcps/company-tools/.env.example](./mcps/company-tools/.env.example) |
| Test/demo switches | `AGENT_LIVE_SMOKE`, `NIGHTLY_FORCE_FAILURE`, `TARGET_DATE`, `ALLOW_TASK_FAILURE_DEMO` | tests and scripts |

---

## 8. Testing and CI

```bash
# Data, forecast, RAG, agent, guardrail and memory tests (models and Qdrant are mocked)
uv run pytest tests/pipelines -v

# MCP server
uv run --project mcps/company-tools --with pytest --with cryptography pytest tests/mcps -v

# API (auth, password flows, inventory, tasks); see services/api/TESTING.md
cd services/api && uv run pytest

# Optional live smoke test against real services
AGENT_LIVE_SMOKE=1 uv run --project services/api pytest tests/pipelines/test_guardrails_live_smoke.py -v

# UIs
cd uis/backoffice && npm run build && npm run lint
```

**CI** ([.github/workflows/pipeline-tests.yml](./.github/workflows/pipeline-tests.yml)) runs on every PR and on every
push to `main`. It runs `uv sync --frozen`, then the guardrail suite, the memory suite, all of `tests/pipelines`,
and `tests/mcps`. A guardrail regression fails the build. **CI does not run `services/api/tests` or the UI builds**,
so run those locally.

Agent evals ([test_agent_evals.py](./tests/pipelines/test_agent_evals.py)) check recorded traces in
[tests/pipelines/fixtures/agent_traces/](./tests/pipelines/fixtures/agent_traces) and make no live model calls.

---

## 9. Working in this repo (conventions)

The full rules are in [AGENTS.md](./AGENTS.md). In short:

- **Before committing**: check [memory-bank/progress.md](./memory-bank/progress.md) and [.agents/rules/](./.agents/rules),
  keep the change scoped, run the relevant build and tests, update `progress.md` if project state changed, and write a
  commit message that names the workstream.
- **Don't modify without approval**: `CONTEXT.md` / `CONTEXT.es.md`, `uis/talent-pipeline-tracker/`, any `.env.local`,
  hand-edited `package-lock.json`, or shared git history.
- **Python**: uv only.
- **UI copy** must use Nexova's real terminology from `CONTEXT.md`. Placeholder text counts as unfinished work.
- **`.agents/` vs `agents/`**: `.agents/` configures coding assistants; `agents/` and `skills/` are product code.
- **New UI app**: follow [.agents/skills/scaffold-uis-app/SKILL.md](./.agents/skills/scaffold-uis-app/SKILL.md).
- **Branches**: one `feature/*` branch and PR per piece of work, merged into `main`.

---

## 10. Known gaps and open items

Kept current in [memory-bank/progress.md](./memory-bank/progress.md). The main ones:

- The website form validates but **does not submit** anywhere yet.
- The talent tracker still uses the external 4Geeks sandbox API, not `services/api`.
- The incident manager has no client field, so the agent cannot yet filter tickets per client account.
- Recorded agent eval fixtures predate the guardrail and memory nodes. Re-record them with live services.
- `agents/`, `workflows/`, `infra/`, `internal/`, `shared/` are still template placeholders. `infra/` has no deploy config.
- [README.es.md](./README.es.md) and several folder READMEs are still the original template text.

---

## 11. Further reading

| Topic | Document |
|---|---|
| Backend architecture | [docs/ARCHITECTURE_PROPOSAL.md](./docs/ARCHITECTURE_PROPOSAL.md) |
| Auth (login, register, password reset) | [docs/AUTH_IMPLEMENTATION_PLAN.md](./docs/AUTH_IMPLEMENTATION_PLAN.md) |
| RAG design and tuning | [docs/rag/rag-design.md](./docs/rag/rag-design.md) |
| Agent guardrails (with jailbreak test table) | [docs/agent/GUARDRAILS.md](./docs/agent/GUARDRAILS.md) |
| Agent memory | [docs/agent/MEMORY.md](./docs/agent/MEMORY.md) |
| Telemetry events and schemas | [docs/telemetry/telemetry-plan.md](./docs/telemetry/telemetry-plan.md), [event-schemas.json](./docs/telemetry/event-schemas.json) |
| Weekly pipeline design | [data/pipelines/PIPELINE_DESIGN.md](./data/pipelines/PIPELINE_DESIGN.md) |
| Sales forecast | [scripts/SALES_FORECAST.md](./scripts/SALES_FORECAST.md) |
| Async tasks (Celery) | [services/api/ASYNC_TASKS.md](./services/api/ASYNC_TASKS.md) |
| API testing | [services/api/TESTING.md](./services/api/TESTING.md) |
| MCP server | [mcps/company-tools/README.md](./mcps/company-tools/README.md) |

---

_Based on the [4Geeks Academy AI Engineering](https://4geeksacademy.com/es/programas-de-carrera/ingenieria-ia) monorepo template._
