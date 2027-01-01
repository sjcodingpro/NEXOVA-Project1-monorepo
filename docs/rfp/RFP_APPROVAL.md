# RFP approval and final document (Milestone 9, Part 3)

Takes the drafts of [Part 2](./RFP_RESPONSE.md), waits for each department's owner, settles the conflicts of
[BRIEFING](./nexova-BRIEFING.md) section 7 and writes the final document.

```
one branch per department, checkpoint thread rfp-<ticket_id>:<department>

  request_approval -> human_approval (interrupt) -> apply_decision --approve--> END
        ^                                                |
        +------- revise (Part 2 generator loop) <--------+  request changes, or reject

one coordinator per ticket, thread rfp-<ticket_id>, run each time a branch settles

  check_conflicts --conflict--> arbitrate      the affected branches are sent back
         |--every section approved--> synthesize      final document, ticket `done`
         +--otherwise--> END                          still waiting for owners
```

| Part | Where |
| --- | --- |
| Graphs | `data/pipelines/rfp_produce/graph.py` |
| Decision rules and rewrite limit (`MAX_REVISIONS = 3`) | `data/pipelines/rfp_produce/approval.py` |
| Checkpoints: PostgreSQL in the app, a SQLite file in tests | `data/pipelines/rfp_produce/checkpointer.py` |
| What each draft promises, as data | `data/pipelines/rfp_produce/commitments.py` |
| BRIEFING section 7 triggers and arbiters | `data/pipelines/rfp_produce/arbitration.py` |
| Final document template | `data/pipelines/rfp_produce/synthesizer.py` |
| Trace of the three parts | `data/pipelines/rfp_intake/trace.py` |
| Ticket operations | `data/pipelines/rfp_produce/service.py` |
| Routes, background job, approvers | `services/api/app/rfp/` |
| Screens | `uis/backoffice/components/RfpApproval.tsx`, `RfpFinalDocument.tsx`, `RfpTrace.tsx` |

## Who approves

Each section is decided by its owner in BRIEFING section 2.1, and by nobody else. `.env` says which account
each owner signs in with:

```
RFP_APPROVERS=seleccion:javier@example.com,capacitacion:elena@example.com,soporte:roberto@example.com
```

Without an entry, nobody can approve that department. For a demo, the three can be the same account.

## Run and test it

```
uv run pytest tests/pipelines/test_rfp_e2e.py -v     # PDF to final document, simulated approvals, scripted model
uv run python scripts/rfp_e2e.py                     # the same with the real model; prints trace and document
uv run pytest tests/pipelines -k rfp
cd services/api && uv run pytest tests/test_rfp.py   # routes, permissions and jobs
docker compose up --build                            # http://localhost:3001/rfp
```

| Required test | Where |
| --- | --- |
| Interrupt and resume, also after a restart | `test_rfp_interrupt_resume.py` |
| Approve B while A is still interrupted | `test_approve_b_while_a_is_still_interrupted` |
| Two tickets don't share checkpoints | `test_concurrent_tickets_do_not_share_checkpoints` |
| Iteration limit | `test_rewrite_limit_leaves_only_approve_or_a_final_rejection` |
| Arbitration, one test per trigger | `test_rfp_arbitration.py` |
| Parts 1 to 3 | `test_rfp_e2e.py` |

## Ticket status

| Status | Meaning |
| --- | --- |
| `waiting_for_approval` | At least one section is waiting for its owner or being rewritten |
| `done` | Every section is approved and the final document is stored |
| `needs_human_review` | Everything was decided and a section was rejected for good: there is no document |

Each section has its own `approval_status`: `pending`, `approved`, `changes_requested` or `rejected`.

## Arbitration

It compares the `commitments` stored for each section (currency, time-to-close, training start, SLA, agents),
not the text. No model takes part. It runs whenever a branch settles, so most conflicts are fixed before
anybody is asked to approve.

| Trigger | Fires when | Arbiter | Rule |
| --- | --- | --- | --- |
| `ttc-vs-training-window` | Training is for the profiles being hired and could start before they are hired. No stated start counts as starting on signing | Marcos Ibáñez | Training is rewritten to start after selection closes. If selection commits no date, or one under 15 business days, selection goes first |
| `support-sla-missing` | The support section lacks the 24-hour SLA | Roberto Díaz. Marcos Ibáñez if another section states a different number of agents | Support is rewritten with the SLA |
| `currency-mismatch` | A section uses a currency other than the headquarters' one | Marcos Ibáñez | Rewritten in that currency. Rejected if still wrong at the limit |

Owners' requests and arbitration share the limit of 3 rewrites per section.

## Design questions

**What happens when a department rejects?** The same run goes back to the Part 2 generator, and the new draft
returns to the same owner. "Request changes" keeps the draft and fixes what was asked. "Reject" writes it again
from scratch with the reason. After 3 rewrites only "approve" and a final rejection are left.

**What does the owner need to see?** What the section commits Nexova to, whether the automatic checks passed
and why not, what was changed since the last version, and the draft itself. The decision includes the version
that was read, so nobody approves a text that changed meanwhile.

**How are conflicts detected?** By code, on the stored `commitments`. See Arbitration.

## Crashes and repeated messages

A decision is saved before anything runs, and cleared only when the branch has applied it. If a job dies, the
next one continues from the last checkpoint. Only one job at a time works on a branch. "Try again" on the
ticket resumes whatever was left unfinished.

## Limits

- A section rejected for good needs a new upload. Owners can't edit the text by hand.
- Whether the training is for the people being hired is decided by words in the analysis (managers, leaders,
  new hires), not by a model.
- The document is Markdown. It repeats the approved sections word for word, including "To be confirmed".
- Nobody gets an email: owners see pending sections in the backoffice.
