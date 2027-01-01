"""Corporate Training worker (Elena Vargas)."""
from data.pipelines.rfp_intake.agents.workers.base import analyse
from data.pipelines.rfp_intake.briefing import DEPARTMENTS
from data.pipelines.rfp_intake.schemas import WorkerOutput

FOCUS = """\
Look for the program or topic, who takes it and how many people, its duration or frequency, and
whether it is in person, online or hybrid. "Quarterly" alone can mean a program that lasts a quarter
or one that repeats every quarter: if the text doesn't settle it, ask."""


def run(metadata: dict, extract: str) -> WorkerOutput:
    return analyse(DEPARTMENTS["capacitacion"], FOCUS, metadata, extract)
