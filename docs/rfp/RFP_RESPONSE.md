# RFP response: drafts and evaluation (Milestone 9, Part 2)

Takes a ticket that [Part 1](./RFP_INTAKE.md) finished, writes each department's section of the pricing
proposal and checks it against the rules of the [BRIEFING](./nexova-BRIEFING.md). It works from the Part 1
handoff and never opens the PDF.

```
Part 1 handoff -> Celery job rfp.run_response -> one loop per department, all in parallel:

  generate -> readability | relevance | compliance (in parallel) -> decide --pass, or 3 attempts--> save
     ^                                                                |
     +-------------------- feedback_for_generator -------------------+

-> approval handoff for Part 3
```

| Part | Where |
| --- | --- |
| Generators, one file per department | `data/pipelines/rfp_response/generators/` |
| Evaluators: readability, relevance, guidelines | `data/pipelines/rfp_response/evaluators/` |
| Loop, iteration limit, feedback | `data/pipelines/rfp_response/graph.py` |
| Nexova's prices and policies (Milestone 7 knowledge base) | `data/pipelines/rfp_response/knowledge.py` |
| Ticket status, storage, handoff | `data/pipelines/rfp_response/service.py` |
| Route and background job | `services/api/app/rfp/` |
| Screen | `uis/backoffice/components/RfpProposal.tsx` |

## Run and test it

```
docker compose up --build     # http://localhost:3001/rfp, upload rfp-requests/nexova/nexova-request-1.pdf
uv run pytest tests/pipelines -k rfp                                   # scripted model
cd services/api && uv run pytest tests/test_rfp.py                     # routes and jobs
RFP_LIVE_SMOKE=1 uv run pytest tests/pipelines/test_rfp_live_smoke.py  # real model
```

A new ticket goes on to Part 2 by itself. One analysed before Part 2 existed shows a "Write the proposal"
button (`POST /rfp/tickets/{id}/proposal`). The knowledge base must be loaded in Qdrant; without it, drafts
leave every price "to be confirmed".

## Ticket status

| Status | `routing_next` | Meaning |
| --- | --- | --- |
| `drafting` | `proposal_generation_queue` | At least one section is being written |
| `under_evaluation` | `proposal_generation_queue` | Every remaining section is being checked |
| `under_evaluation` | `approval_queue` | Every section passed; waiting for Part 3 |
| `needs_human_review` | `approval_queue` | A section used its 3 attempts. Its last draft is kept as provisional |

If the job fails, the status stays and `pipeline_error` is set. "Try again" keeps the finished sections.

## Evaluation

| Check | How | Fails when |
| --- | --- | --- |
| Readability | `py-readability-metrics`, without Markdown marks | Flesch-Kincaid grade > 12 or Gunning Fog > 14 |
| Relevance | Headings by code; the model judges every requested point | A heading is missing or a point is not answered |
| Compliance | One function per rule (below) | Any rule is broken |

| Rule id | BRIEFING rule | Applies to |
| --- | --- | --- |
| `NEXOVA_90_DAY_GUARANTEE` | 90-day satisfaction guarantee | all |
| `NEXOVA_CURRENCY_BY_HQ` | EUR for Spain, USD for Miami / US | all |
| `NEXOVA_MIN_TIME_TO_CLOSE` | Never below 15 business days | `seleccion` |
| `NEXOVA_SUPPORT_24H_SLA` | 24-hour response SLA | `soporte` |
| `NEXOVA_ANONYMOUS_REFERENCES` | No client named as a reference | all |
| `NEXOVA_NO_INVENTED_FIGURES` | No figure without a source | all |

The result is stored in `rfp_department_sections.evaluation_results`, next to `draft_content`:

```json
{"department_id": "soporte",
 "readability": {"pass": true, "score": 6.4, "details": {"flesch_kincaid_grade": 6.4, "gunning_fog": 6.9}},
 "relevance": {"pass": true, "missing_aspects": []},
 "compliance": {"pass": false, "rule_ids": ["NEXOVA_SUPPORT_24H_SLA"],
                "violations": ["The 24-hour response SLA is not stated."]},
 "overall_pass": false, "feedback_for_generator": "- [NEXOVA_SUPPORT_24H_SLA] ...", "iterations": 3}
```

## Handoff to Part 3

[Part 3](./RFP_APPROVAL.md) takes the ticket when its job ends. `service.pending_approvals(session)` returns the `approval_handoff` of every ticket in `approval_queue`, oldest
first. Provisional sections are included and listed:

```json
{"contract_version": 1, "ticket_id": "...", "rfp_id": "...", "routing_next": "approval_queue",
 "metadata": {}, "currency": "USD", "provisional_departments": [],
 "sections": [{"department": "soporte", "owner": "Roberto Díaz", "assigned_content": "## ...",
               "evaluation": {}, "status": "passed", "approval_status": "pending"}]}
```

## Design questions

**What each evaluator needs.** Readability: only the draft. Relevance: the draft and what the client asked that
department for. Compliance: the draft, the client's headquarters, the department, the sources of its figures and
the names of other clients. None of them sees another department.

**Avoiding write conflicts.** Each evaluator writes its own key of the graph state. A later step merges the
three. Each department saves only its own row, and ticket changes lock the ticket row.

**How Sales sees `needs_human_review`.** An amber badge in the list and on the ticket, a "Don't send this to the
client yet" notice naming the department, and the failed checks in plain words above the draft.

**How specific the feedback is.** Each problem names the rule, what was found and what to write instead. Hard
sentences are quoted. The generator also gets its previous draft, so it keeps what was right.

## Limits

- Training and support prices are published only in USD. For a client in Spain the amount is "to be confirmed":
  nothing is converted.
- The figures check finds numbers with no source, not a real number used in the wrong place.
- Relevance and unknown client names depend on a model's judgement. Part 3's human approval is the last check.
