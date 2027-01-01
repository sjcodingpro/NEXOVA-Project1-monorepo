"""Corporate Training generator (Elena Vargas)."""
from functools import partial

from data.pipelines.rfp_response.generators.base import SectionFormat, draft

FORMAT = SectionFormat("Corporate Training", (
    "Training program", "Duration and delivery format", "Pricing", "Guarantee", "To be confirmed"))

GUIDANCE = """\
- Duration: Nexova's programs last 4, 8 or 12 weeks. Recommend the one closest to what the client
  asked for, and say which point of the request is still unclear.
- Delivery format: Nexova offers in-person, virtual and hybrid. If the client hasn't chosen, say so.
- Pricing: published prices only cover groups of up to 15 people. For a larger group, say it needs a
  custom quote and give no amount, not even the price of a smaller group."""

generate = partial(draft, "capacitacion", FORMAT, GUIDANCE)
