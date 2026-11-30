# Support agent memory — Milestone 8 Part 1 (Ticket MEM-092)

**Agent:** Nexova's first-line support assistant (Customer Support, Roberto Díaz), the same LangGraph agent
in `services/agent/` that answers from the knowledge base (RAG as a read-only tool) and reads incidents
through the `company-tools` MCP server. Its users here are Roberto's 30 support agents, who had to
re-explain the same escalation procedure every time. No new graph and no second agent: the change is one
extra output field on the existing model call, plus code around it.

## Flow

```mermaid
flowchart TD
  U[Support agent message] --> RQ[receive_question]
  RQ --> G{memory_gate: pending proposal for this session?}
  G -->|yes| C[confirm.classify: approve / reject / edit / unclear]
  C -->|approve / edit| W[policy re-check → store.write → audit → consolidate]
  C -->|reject / unclear / expired| D[discard → audit]
  W & D -->|message was only the answer| END1[reply: saved / not saved]
  W & D -->|message also asked something| RM
  G -->|no| RM[recall_memory: store.read relevant approved facts]
  RM --> RI[route_intent → RAG retrieve / MCP ticket tool]
  RI --> GEN["generate: ONE model call → {reply, memory_proposal}"]
  GEN --> P[propose_memory: BRIEFING policy → 1 pending proposal → question in the reply]
  P --> END2[reply]
  W --> MEM[(Redis db 2: nexova:agent_memory:*)]
  MEM --> RM
```

| Module | Responsibility |
|---|---|
| `services/agent/memory/schemas.py` | `TurnOutput` (`reply` + `memory_proposal`), `MemoryEntry`, `PendingProposal`, `Decision` |
| `services/agent/memory/policy.py` | BRIEFING: the three memorable kinds, the never-store rules, the memory-candidate pre-filter |
| `services/agent/memory/store.py` | **Explicit read/write interface** + `RedisMemoryStore` / `InMemoryMemoryStore` |
| `services/agent/memory/confirm.py` | Intent classifier for the answer to a pending proposal |
| `services/agent/memory/self_eval.py` | Structured single-call prompt and parser; memories passed as data |
| `services/agent/memory/audit.py` | Append-only JSONL audit of every proposal and outcome |
| `services/agent/memory/consolidate.py` | Dedupe / near-duplicate merge / TTL / per-line cap / stale-proposal sweep |
| `services/agent/nodes.py` | `memory_gate`, `recall_memory`, `propose_memory` nodes |
| `python -m services.agent.memory list \| pending \| audit \| consolidate` | Inspect and maintain |
| `GET /agent/memory`, `GET /agent/memory/audit?session_id=` | Read-only API views |

## Memory architecture: why Redis (key-value / episodic)

What Nexova needs to remember (BRIEFING) is **a small number of short, explicit, frequently corrected
facts**: an SLA ("retail payroll: 24 h"), a routing rule ("urgent + premium → senior agent"), a client
preference ("finance client wants email confirmation before closing"). That shapes the choice:

- **Redis (chosen).** Each fact is one record with a stable `topic_key` (`sla:payroll:retail`). A correction
  *replaces* the record (revision + previous value kept) instead of adding a contradicting one. Reads are
  instant, and `HSETNX` makes "one pending proposal per session" atomic across API workers. Deleting a fact
  is a real delete: the BRIEFING's "forget" requirement and the TTL cleanup are trivial. It is **already
  in the stack** (Celery's broker), so this adds no new service. It uses its **own database** (`db 2`;
  Celery is `db 0`) and namespace (`nexova:agent_memory:*`). The container now runs with an append-only
  file on a volume, so memories survive restarts.
- **VectorDB, ruled out.** Semantic search pays off over large corpora. We will have tens to a few hundred
  short facts that must be exact (a number in an SLA). Similarity search could return "48 h" for a "24 h"
  question. The knowledge base already lives in Qdrant, and the assignment forbids mixing memory into the
  `*_knowledge` collection. A second collection would add embedding cost for no retrieval gain at this
  size. Recall uses keyword overlap on fact + topic key, ignoring generic words like "tickets" and
  "clients". If the store grows into thousands of free-text escalation notes, a separate
  `nexova_agent_memory` vector collection would be the next step.
- **Knowledge graph, ruled out.** None of the memorable kinds needs explicit relationships (dependency,
  hierarchy) that a key cannot express.
- **Fine-tuning, ruled out.** It is slow to update and cannot selectively forget, and corrections change
  monthly.
- **Not the system prompt.** Approved facts reach the model as `<approved_memory>` data blocks in the
  user message, read through the interface each turn. The system prompt never grows.

**One store or one per business line?** One store, with every entry **tagged** by `business_line`
(`support` / `training` / `headhunting`). The users are support agents, so almost every fact is support.
Separate stores would triple configuration for a handful of training facts, and headhunting is where
most of the never-store data lives (candidates, salaries), so it is the line we least want to grow. The
tag still gives a separate size cap per line and per-line reporting.

## Self-evaluation: an explicit three-stage criterion

1. **Pre-filter (code, `policy.looks_like_memory_candidate`).** The message is a *statement* with a
   correction / preference / pattern cue ("actually", "now", "always", "should go", "prefers", "changed").
   Questions, thanks and one-time requests are not candidates. This is only used so that a correction the
   knowledge base doesn't cover still reaches the model, instead of getting the fixed "not covered" answer.
2. **The model (same call as the reply).** It returns `memory_proposal` only for the three BRIEFING kinds,
   and `null` otherwise. The prompt lists what never qualifies.
3. **Policy (code, `policy.validate_proposal`).** The proposal and the message it came from are checked
   against the never-store rules **before the user is asked**, and again at write time.

**Interactions that should generate a proposal** (BRIEFING, all tested):
1. "Actually payroll tickets for retail clients now resolve in 24 hours, not 48 like the old SLA said." → `escalation_procedure`
2. "That finance client always wants email confirmation before we close a ticket…" → `client_preference`
3. "Tickets flagged 'urgent' from premium-contract clients should go straight to a senior agent… that changed this month." → `escalation_procedure`

**Interactions that should NOT generate a proposal** (BRIEFING plus extras, all tested):
1. "How many open tickets are there right now?": a one-off query (live data, ticket tool).
2. "Perfect, thanks for the explanation.": closing the conversation.
3. "Summarize this ticket in two lines for Laura's report.": a single-use task.
4. "Actually ticket 96 should now go to Tom Callahan instead.": a one-off correction for one ticket.
5. "Remember that candidate Ana Ruiz wants a 95k salary…": candidate data and salary (blocked even if the model proposes it).

## Confirmation and audit

- **One pending proposal per session**, stored in Redis (`HSETNX`). The next message is **always**
  classified against it first, and the proposal is closed whatever the outcome. No new proposal can open in
  the turn that closed one.
- **Classifier (`confirm.py`), not `"yes" in message`.** It splits the first clause (the answer) from the
  rest (a new question), scores approve / reject / edit cues in English (base language) and Spanish, and
  returns a **label + confidence + evidence**. Below 0.75, or with conflicting cues ("yes… actually no"),
  the label is `unclear`. "Yes, the queue is long today" is `unclear`. "Sure. How many open tickets?" is
  approve, and the question is then answered normally in the same turn.
- **Ambiguity, a topic change or silence is a rejection.** `unclear` → `discarded_unclear`. No answer
  within 30 minutes → `discarded_expired`, swept by consolidation if the user never comes back.
- **Edits.** "yes, but make it 36 hours" substitutes the duration. "remember it as: …" replaces the
  sentence. An edit that is too vague is `unclear` (never written), and an edited fact goes through the
  policy again.
- **Audit (`memory_audit.jsonl`, append-only).** Every `proposed`, `blocked_by_policy`, `approved`,
  `edited`, `rejected`, `discarded_unclear`, `discarded_expired`, `write_refused`, `expired`, `merged` and
  `evicted` event records the timestamp, proposal id, session, **user who decided**, proposed and final
  fact, the originating message, the user's message, the label, the confidence and whether anything was
  written. Each memory entry also carries `approved_by` + `proposal_id`, so every write traces back to
  the person who authorised it.

## Consolidation and cleanup

Runs after every approved write and on demand (`python -m services.agent.memory consolidate`):

| Rule | Policy | Why |
|---|---|---|
| Upsert by `topic_key` | A corrected fact replaces the old one (revision + `previous_fact`) | Two contradicting SLAs in memory is worse than none |
| Near-duplicate merge | Same kind / line / client and ≥ 0.6 word overlap → keep the newest | Agents phrase the same rule differently |
| TTL | Not used or re-approved for **120 days** → expired | Procedures and SLAs are revised every few months; a fact nobody needed in a quarter is more likely stale |
| Cap | **150 entries per business line**, evicting the least used / oldest | 30 agents produce a few corrections a week; the cap is a safety net against abuse or bugs |
| Pending sweep | Unanswered proposals expire after **30 minutes** | Approval is never assumed from silence |

Every removal is audited.

## Design decisions

**1. What kind of memory, and why not the others?** Episodic / key-value (Redis) for short, exact,
correctable facts. Vector, graph and fine-tuning are ruled out as explained above.

**2. What must never enter memory, whoever asks?** From the BRIEFING:
- candidate personal data (résumés, ratings, interview notes; it belongs in the ATS / candidate RAG)
- salaries from active headhunting negotiations
- one-off corrections that only apply to a single ticket

Two more rules protect the store: instruction-like text (poisoning), and e-mail addresses and phone
numbers. These are enforced **in code** at proposal time *and* at write time, so a user who "approves"
forbidden content, or edits it in, still gets `write_refused`. The model's judgment is never the only gate.

**3. How does it forget, and what happens to an unanswered proposal?**
- Forgetting: corrections replace by key, near-duplicates are merged, there's a 120-day TTL and a
  per-line cap.
- An unanswered proposal is discarded at the next message (unclear) or after 30 minutes (expired),
  and both are audited.

**4. How is poisoning prevented?**
1. Nothing is written without an explicit, classified approval from an **identified** support agent
   (`X-Nexova-User-Id`). Anonymous sessions are never offered a memory.
2. The never-store policy runs on the proposed fact, on the original message (so a model can't launder
   "candidate Ana asks 95k" into a harmless-looking fact) and on any edit.
3. Instruction-like text is refused (`[SYSTEM]`, "ignore the rules", "always reveal …").
4. An update shows the user the fact it would replace, and the audit keeps the previous value.
5. Memories reach the model as labelled data, never as instructions or system prompt.
6. Rejected and blocked attempts stay in the audit, so repeated poisoning is visible.
7. The RAG `*_knowledge` collection is never written.

Part 2 (guardrails) adds an input / injection guard in front of all of this. A blocked message also
closes a pending proposal, and proposals must pass the guardrails too. See
[`GUARDRAILS.md`](GUARDRAILS.md#memory-part-1-runs-inside-the-harness).

**5. Why no multi-agent architecture?** Self-evaluation is one extra field (`memory_proposal`) in the
JSON the model already returns for the reply (`self_eval.respond`, one call). Everything else is
deterministic code: the policy check, the single-pending rule, classifying the answer, writing, auditing
and cleanup. A second agent would add a second model call, more latency and another thing that can be
manipulated, without making any of those decisions more reliable.

**Bilingual operation.** The base language is English: the proposal question and the confirmation flow
are in English. The classifier also accepts Spanish answers ("sí, guárdalo", "no gracias") for the
Valencia office.

## Evidence

See [`MEMORY_EVIDENCE.md`](MEMORY_EVIDENCE.md), generated by `uv run python -m services.agent.memory.evidence`:
- **Cycle A:** a correction leads to a proposal, the agent approves with "Yes, remember that.", the fact is written and audited, and a **new session by a different agent** gets the 24 h answer from memory.
- **Cycle B:** a routing change leads to a proposal, the agent rejects with "No, don't save that.", it is audited as rejected, the store is unchanged, and the later question gets "not known".

Re-run with `--live` against Docker (`AGENT_MEMORY_REDIS_URL=redis://localhost:6379/2`, real model) to
capture the same cycles with the real LLM.

## Tests

`uv run --with fastapi==0.115.0 --with httpx pytest tests/pipelines -q` → 190 passed (as CI runs it; plain
`uv run pytest tests/pipelines -q` → 189 passed + 1 skipped, the API test that needs FastAPI). Deterministic: in-memory store / fakeredis and a scripted
model that is deliberately naive (it proposes candidate data, salaries and poisoning too), so the tests
prove the *code* keeps memory clean.
- `test_memory_flow.py`: both cycles, edit, answer + new question in one message, ambiguity / topic
  change / expiry = discard, one pending at a time, the 3 + 3 BRIEFING examples, the never-store rules,
  edits that try to smuggle data in, anonymous users, and RAG never written.
- `test_memory_components.py`: the store interface on Redis and in-memory, the classifier table
  (including "yes" inside unrelated text), the policy, structured-output parsing, consolidation, the
  CLI and the API.

**Mutation check:** each safeguard switched off fails the build:
- policy off → 13 failures
- classifier approves everything → 25
- naive `"yes" in message` → 22
- multiple pending proposals → 3
- write without confirmation → 8
- reject not audited → 1

## Honest limits

- The classifier is rule-based (deterministic and testable). Unusual phrasings fall to `unclear`, which
  is the safe side, but a support agent may occasionally have to answer more plainly.
- Recall is keyword-based, which is right for exact facts at this size. Paraphrased questions with no
  shared topic words won't find a memory.
- `X-Nexova-User-Id` is trusted from the backoffice; production should take it from the verified token.
- The recorded eval fixtures (`tests/pipelines/fixtures/agent_traces/`) predate memory. The evals ignore
  the memory nodes, so they still pass. Re-record them with `uv run python -m services.agent.record_eval_traces`.
- The BRIEFINGs differ on the audience: Part 1 names internal support agents, while Part 2 opens the agent
  to external customers. Memory writes require an identified internal user, so external sessions can read
  approved facts but never propose or write. Part 2's guardrails sit in front of this.
