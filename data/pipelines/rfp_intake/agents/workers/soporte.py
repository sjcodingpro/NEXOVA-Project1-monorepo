"""Customer Support (outsourcing) worker (Roberto Díaz)."""
from data.pipelines.rfp_intake.agents.workers.base import analyse
from data.pipelines.rfp_intake.briefing import DEPARTMENTS
from data.pipelines.rfp_intake.schemas import WorkerOutput

FOCUS = """\
Look for how many agents, the coverage hours or shifts, the response time expected, the channels and
languages, the contact volume and the start date. The client's own headcount is not the number of
agents."""


def run(metadata: dict, extract: str) -> WorkerOutput:
    return analyse(DEPARTMENTS["soporte"], FOCUS, metadata, extract)
