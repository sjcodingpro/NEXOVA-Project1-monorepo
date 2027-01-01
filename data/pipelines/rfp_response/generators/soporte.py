"""Customer Support (outsourcing) generator (Roberto Díaz)."""
from functools import partial

from data.pipelines.rfp_response.generators.base import SectionFormat, draft

FORMAT = SectionFormat("Customer Support Outsourcing", (
    "Agent staffing", "Shifts and coverage", "Response SLA", "Pricing", "Guarantee", "To be confirmed"))

GUIDANCE = """\
- Staffing: use the number of agents the client asked for. Don't split it into shifts or roles with
  numbers that are not in the brief.
- Response SLA: commit to Nexova's 24-hour response SLA, in those words. Coverage hours such as 24/7
  are a different thing. Don't promise a faster response.
- Start date: if the client gave one, state it under Shifts and coverage as the date they asked for.
  Nexova still has to confirm it.
- Pricing: give the monthly fee range per agent and, if the number of agents is known, the monthly
  range for the team (agents x fee). Include the minimum contract."""

generate = partial(draft, "soporte", FORMAT, GUIDANCE)
