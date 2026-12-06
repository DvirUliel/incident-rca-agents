"""Everything the agents pass to each other, as typed models, plus the shared graph state."""

import operator
from datetime import datetime
from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import BaseModel, Field

WorkerKind = Literal["logs", "metrics", "deploy"]
WORKER_KINDS: tuple[WorkerKind, ...] = ("logs", "metrics", "deploy")

RootCauseCategory = Literal[
    "code_change",
    "resource_exhaustion",
    "dependency_latency",
    "dependency_error",
    "infrastructure",
    "unknown",
]


class Hypothesis(BaseModel):
    service: str
    description: str


class Task(BaseModel):
    worker: WorkerKind
    objective: str


class PlannerOutput(BaseModel):
    """What the Planner model must return. One field per worker guarantees each gets a task."""

    hypotheses: list[Hypothesis] = Field(description="2-4 candidate root causes, most likely first")
    logs_task: str = Field(description="What the Logs agent should look for, and where")
    metrics_task: str = Field(description="What the Metrics agent should check, and where")
    deploy_task: str = Field(description="What the Deploy agent should check")

    def tasks(self) -> list[Task]:
        return [
            Task(worker="logs", objective=self.logs_task),
            Task(worker="metrics", objective=self.metrics_task),
            Task(worker="deploy", objective=self.deploy_task),
        ]


class Evidence(BaseModel):
    tool: str = Field(description="Name of the tool that returned the snippet")
    query: str = Field(
        description="The exact query or id passed to the tool (LogQL, PromQL or deploy id)"
    )
    snippet: str = Field(description="Text copied verbatim from the tool result")


class FindingSubmission(BaseModel):
    """What a worker model submits at the end of its investigation."""

    claim: str = Field(description="One or two sentences: what you found")
    confidence: float = Field(ge=0, le=1, description="0 = guess, 1 = certain")
    evidence: list[Evidence] = Field(description="Every fact the claim relies on")


class Finding(BaseModel):
    worker: WorkerKind
    status: Literal["ok", "failed"]
    claim: str = ""
    confidence: float = 0.0
    evidence: list[Evidence] = []
    error: str | None = None
    tool_calls: int = 0


class TimelineEvent(BaseModel):
    time: str = Field(description="Timestamp or relative time, as shown in the evidence")
    event: str


class RCAReport(BaseModel):
    root_cause_service: str
    category: RootCauseCategory
    summary: str = Field(description="2-4 sentences a human on-call engineer can act on")
    timeline: list[TimelineEvent]
    evidence: list[Evidence] = Field(description="The evidence the conclusion rests on")
    confidence: float = Field(ge=0, le=1)
    suggested_fix: str


class LLMCall(BaseModel):
    node: str
    model: str
    input_tokens: int
    output_tokens: int


class WorkerInput(TypedDict):
    """What `Send` gives one worker run: its own task, not the whole state."""

    task: Task
    alert: str
    started_at: datetime


class InvestigationState(TypedDict):
    alert: str
    # Tools anchor their time windows here, so a query re-run later covers the same window.
    started_at: datetime
    hypotheses: NotRequired[list[Hypothesis]]
    tasks: NotRequired[list[Task]]
    # Reducers: parallel workers each return one item, and LangGraph appends them all.
    findings: NotRequired[Annotated[list[Finding], operator.add]]
    usage: NotRequired[Annotated[list[LLMCall], operator.add]]
    report: NotRequired[RCAReport]
