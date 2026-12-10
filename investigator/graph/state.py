"""Everything the agents pass to each other, as typed models, plus the shared graph state."""

import operator
from datetime import datetime
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from pydantic import BaseModel, ConfigDict, Field

# Fields with defaults are always present in API responses, so output schemas (and the UI's
# generated types) mark them required. Input schemas, like the ones sent to Claude, don't change.
OUTPUT_DEFAULTS_REQUIRED = ConfigDict(json_schema_serialization_defaults_required=True)

# "generalist" is the single agent of the comparison study (D44): one agent with every tool.
WorkerKind = Literal["logs", "metrics", "deploy", "generalist"]
# The specialists the Planner assigns work to.
WORKER_KINDS: tuple[WorkerKind, ...] = ("logs", "metrics", "deploy")

RootCauseCategory = Literal[
    "code_change",
    "config_change",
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


class ToolRecord(BaseModel):
    """A tool call a worker actually made, so the Judge can re-run exactly what it cited."""

    tool: str
    args: dict[str, Any]  # the validated arguments, defaults filled in


class Finding(BaseModel):
    model_config = OUTPUT_DEFAULTS_REQUIRED

    worker: WorkerKind
    status: Literal["ok", "failed"]
    # 0 = the Planner's round, 1+ = follow-ups requested by the Judge.
    round: int = 0
    claim: str = ""
    confidence: float = 0.0
    evidence: list[Evidence] = []
    error: str | None = None
    tool_calls: int = 0
    calls: list[ToolRecord] = []


class EvidenceCheck(BaseModel):
    """The Judge's deterministic verdict on one evidence item."""

    worker: WorkerKind
    round: int
    evidence: Evidence
    verified: bool
    reason: str


class JudgeReview(BaseModel):
    """What the Judge model must return after reading the checked findings."""

    model_config = OUTPUT_DEFAULTS_REQUIRED

    decision: Literal["accept", "needs_more"] = Field(
        description="accept if the verified evidence supports one root cause well enough, "
        "or if more digging would not change the answer"
    )
    assessment: str = Field(
        description="2-4 sentences for the report writer: what is established by verified "
        "evidence, what is not, and which explanations were ruled out"
    )
    follow_ups: list[Task] = Field(
        default=[],
        max_length=3,
        description="Only with needs_more: one concrete check per worker that would settle "
        "the open question",
    )


class TimelineEvent(BaseModel):
    time: str = Field(description="Timestamp or relative time, as shown in the evidence")
    event: str


class RCAReport(BaseModel):
    root_cause_service: str = Field(
        description="Where the problem starts, named as in the topology: a service (gateway, "
        "orders, payments), a datastore (postgres), or an external dependency (payment provider)"
    )
    category: RootCauseCategory = Field(
        description="code_change: a deploy changed code behaviour. config_change: a deploy or "
        "rollout changed configuration (timeouts, limits, URLs, flags). resource_exhaustion: "
        "a pool, memory or similar limit ran out. dependency_latency / dependency_error: a "
        "dependency became slow / started failing. infrastructure: a datastore, host or network "
        "is down. unknown: the evidence doesn't say."
    )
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
    fired_at: datetime
    started_at: datetime
    round: int


class InvestigationState(TypedDict):
    alert: str
    # When the alert started firing, as real alerts report it. Agents compare before vs after.
    fired_at: datetime
    # Tools anchor their time windows here, so a query re-run later covers the same window.
    started_at: datetime
    hypotheses: NotRequired[list[Hypothesis]]
    tasks: NotRequired[list[Task]]
    # Reducers: parallel workers each return one item, and LangGraph appends them all.
    findings: NotRequired[Annotated[list[Finding], operator.add]]
    evidence_checks: NotRequired[Annotated[list[EvidenceCheck], operator.add]]
    # How many times the Judge has reviewed. Written only by the Judge node.
    judge_rounds: NotRequired[int]
    verdict: NotRequired[JudgeReview]
    usage: NotRequired[Annotated[list[LLMCall], operator.add]]
    report: NotRequired[RCAReport]


# The only classes a checkpoint may contain. Restoring arbitrary classes from stored data
# is how deserialization attacks work, so the checkpointer refuses anything else (D37).
CHECKPOINT_TYPES: tuple[type[BaseModel], ...] = (
    Hypothesis,
    Task,
    Evidence,
    ToolRecord,
    Finding,
    EvidenceCheck,
    JudgeReview,
    TimelineEvent,
    RCAReport,
    LLMCall,
)
