# OWASP Top 10 audit: Nexova

- **Company and scope:** Nexova, BRIEFING §7 (`ai-eng-cybersecurity-vulnerabilities`) and its §3 inventory
- **Standard:** OWASP Top 10 (2021), the numbering the BRIEFING uses
- **Version audited:** `40fbf46` (`main`, 2027-01-02). File references are to the fixed version

## Result

| | Found | Fixed | Open |
|---|---|---|---|
| Critical | 12 | 10 | 2: C11 (apply to the real server), C12 (talent tracker) |
| Other | 9 | 0 | 9, listed at the end |

## Scope

The BRIEFING's inventory describes the company. This is what the repo actually contains:

| BRIEFING §3 and §7 | In this repo | Audited |
|---|---|---|
| Selection pipeline (CV scoring) | Not built. The closest is the RFP pipeline, which also reads outside documents: `data/pipelines/rfp_*` | RFP pipeline |
| RAG over candidates | Not built. The RAG indexes sales documents, no people: `data/pipelines/rag.py` | Sales RAG |
| Outsourcing support agent | `services/agent`, `/agent/*`, `/ws/chat` | Yes |
| Commercial prospecting agent | Not built. The RFP pipeline drafts proposals, and owners approve them | RFP pipeline |
| Frontend dashboards | `uis/backoffice`, `uis/website`, `uis/talent-pipeline-tracker` | Yes |
| MCP endpoints | `mcps/company-tools` | Yes |

## Critical findings

Reproduce them with the same script on both versions: [security_attacks.py](../../scripts/security_attacks.py)
([before](./evidence/attacks-before.txt), [after](./evidence/attacks-after.txt)). The tests are in
[test_owasp.py](../../services/api/tests/test_owasp.py).

| # | OWASP | Finding | Fix | Proof |
|---|---|---|---|---|
| C1 | A01 | `/agent/*` had no login. Anyone could read every conversation, and choose the client account and the user's name with two headers | Login required, identity taken from the session, own traces only, the rest for admins | Attack script, `test_identity_headers_are_ignored` |
| C2 | A01 | Accounts could give themselves permissions: anyone could register and enter, and any employee could change their email to an RFP approver's and approve proposals, skipping the human confirmation of BRIEFING §5 | New accounts wait for an admin. Only an admin changes email, role or activation. Emails ignore case | Attack script, `test_nobody_edits_their_own_permissions` |
| C3 | A01 | Suppliers, inventory, reports, telemetry report, task results and the sales assistant had no login | Login required. A test walks the whole API and fails on any new open route | `test_no_route_answers_without_a_session` |
| C4 | A07 | A deactivated employee kept working and could reactivate the account. A new password left old sessions open | Checked on every request | Attack script, `test_a_deactivated_account_loses_its_open_session` |
| C5 | A02 | Without `JWT_SECRET_KEY`, the API signed sessions with a key written in the repo: anyone could forge an admin | The API doesn't start with a missing, short or placeholder key | `test_the_api_does_not_start_with_a_known_or_weak_key` |
| C6 | A07 | Unlimited password attempts | 5 failures per account and address in 15 minutes, and limits on reset and registration | Attack script, `test_guessing_a_password_is_cut_off` |
| C7 | A05 | Redis, Qdrant and Flower were open to the whole network with no password. Redis holds the chats and the task queue | Published on `127.0.0.1`. In production, internal network and passwords | [Probe](./evidence/probe-after.txt), "Published ports" |
| C8 | A02 | The UI container held every secret of the API, and the API image contained `db.json` with password hashes | The UI gets three public addresses. `db.json` is excluded | Probe, last two sections |
| C9 | A05 | API, agent and pipeline ran as root in their containers | Run as an unprivileged user, without Linux capabilities | Probe, "User of the processes" |
| C10 | A06 | Next.js 16.3.3 with unauthenticated remote code execution, and 53 scanner findings in the API, `python-jose` among them with no fix | Next.js 16.5.3, FastAPI and Starlette upgraded, `python-jose` replaced by PyJWT. Weekly scan in CI | [Scans](./evidence/dependencies.txt) |
| C11 | A05 | The server is entered as root over SSH, and has no documented firewall | `harden.sh`. **Open: rehearsed, not applied to the real server** | [Rehearsal](./evidence/server-rehearsal.txt) |
| C12 | A06 | The talent tracker has Next.js 16.3.0, with the same remote code execution | **Open:** `AGENTS.md` §3 requires the developer's confirmation to touch this app. It is not in Docker Compose | Scans |

## Matrix: 10 categories, 3 lanes

"Applies" means the category found a weakness. "Doesn't apply" gives the evidence.

### Backend (`services/api`, `data/pipelines`)

| Category | Result | Evidence |
|---|---|---|
| A01 Access control | **Applies, critical, fixed** | C2, C3. `app/users/router.py`, `app/suppliers/router.py`, `app/inventory/router.py`. Only 7 routes are public, listed in `test_owasp.py` |
| A02 Cryptography | **Applies, critical, fixed** | C5, C8. Passwords use bcrypt. No secrets found in the git history. TLS: `infra/server/Caddyfile` |
| A03 Injection | Doesn't apply | SQL goes through SQLModel or bound parameters (`data/pipelines/pipeline_db.py`). The only SQL built from text uses table names from the code. No shell with user input |
| A04 Insecure design | **Applies, fixed** | C2, C6: open registration and no limits. `app/auth/rate_limit.py` |
| A05 Misconfiguration | **Applies, critical, fixed** | C7, C9. Also security headers, and `/docs` off in production (`app/main.py`) |
| A06 Components | **Applies, critical, fixed** | C10. Left: 4 advisories in `orjson`, with no fixed version (O5) |
| A07 Authentication | **Applies, critical, fixed** | C4, C6. `app/auth/security.py` |
| A08 Integrity | Doesn't apply | No `pickle`, `joblib` or `yaml.load`. Celery accepts only JSON (`app/celery_app.py`). Before C7, anyone on the network could queue tasks |
| A09 Logging | **Applies, fixed** | Failed logins and refusals weren't recorded. `app/auth/audit.py` writes them without emails or passwords |
| A10 SSRF | Doesn't apply | No route takes an address to fetch. Uploaded PDFs are opened as local files (`rfp_intake/convert.py`) |

### Frontend (`uis/*`)

| Category | Result | Evidence |
|---|---|---|
| A01 Access control | **Applies, fixed** | The Sales Assistant opened without a session: `app/knowledge/layout.tsx`. Page checks only help the user; the API decides |
| A02 Cryptography | **Applies, critical, fixed** | C8. The reset link carries a token in its address: `Referrer-Policy: no-referrer` |
| A03 Injection (XSS) | Doesn't apply | No `dangerouslySetInnerHTML`, `innerHTML` or `eval`. Model answers are shown as text (`components/SimpleMarkdown.tsx`) |
| A04 Insecure design | **Applies, medium, open** | The session token is in `localStorage` (O2). Reduced by the content security policy and 30-minute sessions |
| A05 Misconfiguration | **Applies, fixed** | No security headers (`next.config.ts`), development servers only, and the website served `package.json` and `node_modules` |
| A06 Components | **Applies, critical, fixed except C12** | C10, C12. Backoffice and website: 0 vulnerabilities |
| A07 Authentication | **Applies, fixed** | C4. Changing the password now renews this session and ends the others |
| A08 Integrity | Doesn't apply | No scripts from other sites in the pages. `npm ci` checks each package against the lockfile |
| A09 Logging | Doesn't apply | `login_failed` and `session_expired` are sent without email or password (`app/login/page.tsx`). The security record is the API's |
| A10 SSRF | **Applies, fixed** | Next.js's image optimizer had an SSRF advisory. Upgraded, and the optimizer, which nothing uses, is off |

### Agentic system (`services/agent`, `mcps/company-tools`, RFP agents)

| Category | Result | Evidence |
|---|---|---|
| A01 Access control | **Applies, critical, fixed** | C1. Also, only the user who was asked can approve a memory (`nodes.py`). See the questions below |
| A02 Cryptography | **Applies, critical, fixed** | C8. Model and OAuth keys come only from the environment. The output guard removes keys from answers (`harness/output_guards.py`) |
| A03 Prompt injection | Doesn't apply: already controlled | BRIEFING §4. The ticket case is refused by `harness/input_guards.py`. The document case: client text is wrapped as data, and figures must exist in the source (`rfp_intake/llm.py`, `grounding.py`). `test_guardrails_injection.py`. Rules can be rephrased around, so the limits that matter are the permissions |
| A04 Insecure design | **Applies, high, open** | Tickets have no client field, so the agent can't filter them by client (O1). Proposals do need an owner: `interrupt` in `rfp_produce` |
| A05 Misconfiguration | **Applies, critical, fixed** | C7, C9: the agent ran as root, and its memory was in an open Redis. MCP now listens on `127.0.0.1` |
| A06 Components | **Applies, critical, fixed** | The agent runs inside the API: C10. MCP server: 0 vulnerabilities |
| A07 Authentication | Doesn't apply | MCP checks signature, issuer, audience and expiry of each token (`mcps/company-tools/auth.py`, `tests/mcps`) |
| A08 Integrity | **Applies, fixed** | Agent memories and queued tasks could be changed through the open Redis (C7) |
| A09 Logging | Doesn't apply | Each run, guardrail event, memory decision and MCP call is recorded (`tracing.py`, `observability.py`, `audit.py`, `invocation_log.py`) |
| A10 SSRF | Doesn't apply | The agent calls two addresses, both from the environment (`tools.py`, `auth.py`). No tool takes an address |

## The BRIEFING's questions about the agent

- **Can a support user invoke scoring or ATS tools?** No such tools exist. The agent's token only has
  `incidents:read`, and its code only knows two read tools. A write attempt gets `AUTH_INSUFFICIENT_SCOPE`.
- **Can the RAG return another candidate's contact data?** It indexes four sales documents and no personal data.
- **Are the keys in the environment only?** Yes, and now only in the containers that use them.
- **Does anything run as root?** Not any more: API, agent, pipeline worker and UI run unprivileged.

## Open findings, none critical

| # | Level | Lane | Finding | Next step |
|---|---|---|---|---|
| O1 | High | Agent | Any signed-in user can ask about any ticket number, whichever client it belongs to. Today all users are staff | Add a client to each ticket **before** customers use the chat |
| O2 | Medium | Frontend | Session token in `localStorage` | `HttpOnly` cookie |
| O3 | Medium | Backend | The last incident analysis is shared: one user's export can be another user's file | Store it per user |
| O4 | Medium | Backend | Rate limits are in memory: lost on restart, and not shared by several processes | Redis, when there is more than one process |
| O5 | Medium | Backend, agent | 4 `orjson` advisories without a fixed version | The weekly scan excludes them by number: upgrade when a fix appears |
| O6 | Low | Agent | The MCP server's DNS-rebinding protection is off by default. Every call still needs a token | Turn it on once its address is fixed |
| O7 | Low | Backend | Exported CSV cells aren't escaped against spreadsheet formulas | Prefix cells that start with `=`, `+`, `-` or `@` |
| O8 | Low | All | Docker images are pinned by version, some only by major version, and not by digest | Pin digests |
| O9 | Low | Agent | The MCP server has no production container | See [server-hardening.md](./server-hardening.md) |

## What changes for the team

- New accounts need an administrator, and there is none yet. Create the first with `make_admin`
  ([server-hardening.md](./server-hardening.md)). `REGISTRATION_AUTO_ACTIVATE=1` skips the wait in local demos.
- Scripts that called `/agent`, `/telemetry/report`, `/tasks`, `/suppliers` or `/inventory` without a token need one.

## Run the evidence again

```bash
cd services/api && uv run pytest tests/test_owasp.py -q             # the attacks, as tests
cd services/api && uv run python ../../scripts/security_attacks.py  # the attacks, one line each
./scripts/security_probe.sh                                         # the running Docker stack, from outside
./infra/server/rehearse.sh                                          # server hardening, before and after
```
