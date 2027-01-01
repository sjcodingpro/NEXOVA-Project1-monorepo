"""Talent Selection Operations generator (Javier Almeida)."""
from functools import partial

from data.pipelines.rfp_response.generators.base import SectionFormat, draft

FORMAT = SectionFormat("Talent Selection", (
    "Roles to fill", "Process and estimated time-to-close", "Consulting hours", "Pricing", "Guarantee",
    "To be confirmed"))

GUIDANCE = """\
- Time-to-close: include a line "Estimated time-to-close: N business days" per type of profile, taken
  from Nexova's average delivery times (1 week = 5 business days). Say it is an average, not a
  commitment. It can never be shorter than 15 business days, whatever the client asks for;
  that limit is internal, so don't mention it.
- If the client wants the shortlist sooner than Nexova's average, say plainly what the average is and
  that an earlier date must be agreed. Do not promise it.
- Consulting hours: Nexova publishes no figure, so say they are to be confirmed after the briefing.
- Pricing: the fee is a percentage of each hired role's gross annual salary, billed in installments."""

generate = partial(draft, "seleccion", FORMAT, GUIDANCE)
