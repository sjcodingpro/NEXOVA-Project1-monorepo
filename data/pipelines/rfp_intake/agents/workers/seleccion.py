"""Talent Selection Operations worker (Javier Almeida)."""
from data.pipelines.rfp_intake.agents.workers.base import analyse
from data.pipelines.rfp_intake.briefing import DEPARTMENTS
from data.pipelines.rfp_intake.schemas import WorkerOutput

FOCUS = """\
Look for the profiles to fill and how many, their seniority and location, and the timeline the
client expects for the shortlist and for closing the roles. Keep those two timelines apart."""


def run(metadata: dict, extract: str) -> WorkerOutput:
    return analyse(DEPARTMENTS["seleccion"], FOCUS, metadata, extract)
