"""The timeline of an investigation: typed events, saved in order and streamed to clients."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

from investigator.graph.state import (
    OUTPUT_DEFAULTS_REQUIRED,
    EvidenceCheck,
    Finding,
    Hypothesis,
    JudgeReview,
    RCAReport,
    Task,
    WorkerKind,
)
from investigator.graph.workers import ToolCallEvent

Status = Literal["queued", "running", "succeeded", "failed"]
FINISHED: frozenset[Status] = frozenset({"succeeded", "failed"})


class _Event(BaseModel):
    model_config = OUTPUT_DEFAULTS_REQUIRED


class StatusChanged(_Event):
    type: Literal["status"] = "status"
    status: Status
    error: str | None = None


class PlannerDone(_Event):
    type: Literal["planner.hypotheses"] = "planner.hypotheses"
    hypotheses: list[Hypothesis]
    # What each worker was asked to do. Events saved before this field existed have none.
    tasks: list[Task] = []


class WorkerToolCall(_Event):
    type: Literal["worker.tool_call"] = "worker.tool_call"
    worker: WorkerKind
    tool: str
    # Each tool has its own arguments (a LogQL query, a deploy id...), shown as sent.
    args: dict[str, Any]
    ok: bool


class WorkerFinding(_Event):
    type: Literal["worker.finding"] = "worker.finding"
    finding: Finding


class JudgeVerdict(_Event):
    type: Literal["judge.verdict"] = "judge.verdict"
    verdict: JudgeReview
    evidence_checks: list[EvidenceCheck]


class ReportWritten(_Event):
    type: Literal["report"] = "report"
    report: RCAReport


InvestigationEvent = Annotated[
    StatusChanged | PlannerDone | WorkerToolCall | WorkerFinding | JudgeVerdict | ReportWritten,
    Field(discriminator="type"),
]
EVENT_ADAPTER: TypeAdapter[InvestigationEvent] = TypeAdapter(InvestigationEvent)


def from_stream(mode: str, chunk: Any) -> list[InvestigationEvent]:
    """Turn one LangGraph stream chunk into timeline events (most chunks give one)."""
    if mode == "custom" and isinstance(chunk, ToolCallEvent):
        return [WorkerToolCall(**chunk.model_dump())]
    if mode != "updates" or not isinstance(chunk, dict):
        return []
    events: list[InvestigationEvent] = []
    for node, update in chunk.items():
        update = update or {}
        if node == "planner":
            events.append(
                PlannerDone(hypotheses=update.get("hypotheses", []), tasks=update.get("tasks", []))
            )
        # The single agent (D44) returns a finding like a worker does.
        elif node in ("worker", "single_agent"):
            events += [WorkerFinding(finding=f) for f in update.get("findings", [])]
        elif node == "judge":
            checks = update.get("evidence_checks", [])
            events.append(JudgeVerdict(verdict=update["verdict"], evidence_checks=checks))
        elif node == "reporter":
            events.append(ReportWritten(report=update["report"]))
    return events
