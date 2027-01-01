"""The RFP intake graph. Not connected to the support agent's graph in services/agent.

    convert -> measure -> classify --(not an RFP)--> END
                             |
                             v
                     extract_metadata -> orchestrate ==> worker_<department> (parallel) ==> synthesize -> END
"""
from __future__ import annotations

import operator
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from data.pipelines.rfp_intake import convert, metrics
from data.pipelines.rfp_intake.agents import classifier, metadata, orchestrator, synthesizer
from data.pipelines.rfp_intake.agents.workers import WORKERS
from data.pipelines.rfp_intake.trace import traced


class IntakeState(TypedDict, total=False):
    pdf_path: str
    markdown_path: str
    markdown: str
    readability: dict[str, Any]
    classifier: dict[str, Any]
    metadata: dict[str, Any]
    workstreams: list[dict[str, Any]]
    unmapped_requests: list[str]
    analyses: Annotated[list[dict[str, Any]], operator.add]  # the workers add to it in parallel
    synthesis: dict[str, Any]
    trace: Annotated[list[dict[str, Any]], operator.add]


class WorkerInput(TypedDict):
    """All a worker receives: the metadata and its department's extract, not the document."""
    metadata: dict[str, Any]
    extract: str


def convert_node(state: IntakeState) -> dict:
    markdown = convert.pdf_to_markdown(Path(state["pdf_path"]))
    Path(state["markdown_path"]).write_text(markdown, encoding="utf-8")
    return {"markdown": markdown}


def measure_node(state: IntakeState) -> dict:
    return {"readability": metrics.readability_metrics(state["markdown"])}


def classify_node(state: IntakeState) -> dict:
    return {"classifier": classifier.classify(state["markdown"]).model_dump()}


def after_classify(state: IntakeState) -> str:
    return "extract_metadata" if state["classifier"]["is_rfp"] else END


def metadata_node(state: IntakeState) -> dict:
    return {"metadata": metadata.extract_metadata(state["markdown"])}


def orchestrate_node(state: IntakeState) -> dict:
    return orchestrator.plan_workstreams(state["markdown"], state["classifier"]["detected_departments"])


def fan_out(state: IntakeState) -> list[Send]:
    return [Send(f"worker_{w['department']}",
                 WorkerInput(metadata=state["metadata"], extract=w["prompt_context"]))
            for w in state["workstreams"]]


def _worker_node(department: str):
    def node(work: WorkerInput) -> dict:
        return {"analyses": [WORKERS[department](work["metadata"], work["extract"]).model_dump()]}
    return node


def synthesize_node(state: IntakeState) -> dict:
    return {"synthesis": synthesizer.synthesize(state["metadata"], state["analyses"],
                                                state["unmapped_requests"], state["readability"])}


def build_graph():
    graph = StateGraph(IntakeState)
    graph.add_node("convert", traced("pdf_converter", convert_node, reads=("pdf_path",)))
    graph.add_node("measure", traced("readability_meter", measure_node, reads=("markdown",)))
    graph.add_node("classify", traced("classifier", classify_node, reads=("markdown",)))
    graph.add_node("extract_metadata", traced("metadata_extractor", metadata_node, reads=("markdown",)))
    graph.add_node("orchestrate", traced("intake_orchestrator", orchestrate_node, reads=("classifier", "markdown")))
    graph.add_node("synthesize", traced("intake_synthesizer", synthesize_node, reads=("metadata", "analyses")))
    graph.add_edge(START, "convert")
    graph.add_edge("convert", "measure")
    graph.add_edge("measure", "classify")
    graph.add_conditional_edges("classify", after_classify, ["extract_metadata", END])
    graph.add_edge("extract_metadata", "orchestrate")
    workers = [f"worker_{department}" for department in WORKERS]
    for department, name in zip(WORKERS, workers):
        graph.add_node(name, traced("intake_worker", _worker_node(department), reads=("extract",), department=department))
        graph.add_edge(name, "synthesize")
    graph.add_conditional_edges("orchestrate", fan_out, workers)
    graph.add_edge("synthesize", END)
    return graph.compile()


GRAPH = build_graph()
