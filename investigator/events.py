"""The timeline of an investigation: typed events, saved in order and streamed to clients."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

from investigator.graph.state import EvidenceCheck, Finding, Hypothesis, JudgeReview, RCAReport
from investigator.graph.workers import ToolCallEvent

Status = Literal["queued", "running", "succeeded", "failed"]
FINISHED: frozenset[Status] = frozenset({"succeeded", "failed"})


class StatusChanged(BaseModel):
    type: Literal["status"] = "status"
    status: Status
    error: str | None = None


class PlannerDone(BaseModel):
    type: Literal["planner.hypotheses"] = "planner.hypotheses"
    hypotheses: list[Hypothesis]


class WorkerToolCall(BaseModel):
    type: Literal["worker.tool_call"] = "worker.tool_call"
    worker: str
    tool: str
    # Each tool has its own arguments (a LogQL query, a deploy id...), shown as sent.
    args: dict[str, Any]
    ok: bool


class WorkerFinding(BaseModel):
    type: Literal["worker.finding"] = "worker.finding"
    finding: Finding


class JudgeVerdict(BaseModel):
    type: Literal["judge.verdict"] = "judge.verdict"
    verdict: JudgeReview
    evidence_checks: list[EvidenceCheck]


class ReportWritten(BaseModel):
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
            events.append(PlannerDone(hypotheses=update.get("hypotheses", [])))
        elif node == "worker":
            events += [WorkerFinding(finding=f) for f in update.get("findings", [])]
        elif node == "judge":
            checks = update.get("evidence_checks", [])
            events.append(JudgeVerdict(verdict=update["verdict"], evidence_checks=checks))
        elif node == "reporter":
            events.append(ReportWritten(report=update["report"]))
    return events
