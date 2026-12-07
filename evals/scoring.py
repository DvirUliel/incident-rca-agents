"""Scores one investigation against its scenario's ground truth.

Service and category are exact matches (the headline accuracy). The explanation is graded by
an LLM, because a correct mechanism can be worded in many ways.
"""

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from evals.scenario import GroundTruth
from investigator.graph.llm import structured
from investigator.graph.state import LLMCall, RCAReport
from investigator.run import InvestigationResult

GRADER_SYSTEM = """\
You grade an incident root-cause analysis against the known cause of the incident.

The explanation is correct if it identifies the same mechanism: the same component failing \
in the same way, causing the symptoms. Wording, extra detail and the suggested fix don't \
matter. It is incorrect if it names a different mechanism, blames an unrelated change or \
warning, or stays too vague to act on (e.g. "payments has errors")."""

GRADER_USER = """\
Known cause: {mechanism}

Report:
Root cause: {service} ({category})
Summary: {summary}"""


class ExplanationGrade(BaseModel):
    reason: str = Field(description="One sentence: why it matches or not")
    correct: bool


class Score(BaseModel):
    service_correct: bool
    category_correct: bool
    explanation_correct: bool | None  # None when grading was skipped or failed
    explanation_reason: str
    evidence_total: int
    evidence_rejected: int
    judge_rounds: int
    cost_usd: float | None
    duration_s: float

    @property
    def correct(self) -> bool:
        return self.service_correct and self.category_correct


def match(report: RCAReport, truth: GroundTruth) -> tuple[bool, bool]:
    service = report.root_cause_service.strip().lower()
    return (
        service in {s.lower() for s in truth.services},
        report.category in truth.categories,
    )


async def grade_explanation(
    model: BaseChatModel, report: RCAReport, truth: GroundTruth
) -> tuple[ExplanationGrade, LLMCall]:
    messages = [
        SystemMessage(GRADER_SYSTEM),
        HumanMessage(
            GRADER_USER.format(
                mechanism=truth.mechanism,
                service=report.root_cause_service,
                category=report.category,
                summary=report.summary,
            )
        ),
    ]
    return await structured(model, ExplanationGrade, messages, "grader")


def score(result: InvestigationResult, truth: GroundTruth, grade: ExplanationGrade | None) -> Score:
    service_ok, category_ok = match(result.report, truth)
    return Score(
        service_correct=service_ok,
        category_correct=category_ok,
        explanation_correct=grade.correct if grade else None,
        explanation_reason=grade.reason if grade else "not graded",
        evidence_total=len(result.evidence_checks),
        evidence_rejected=sum(not c.verified for c in result.evidence_checks),
        judge_rounds=result.judge_rounds,
        cost_usd=result.cost_usd,
        duration_s=result.duration_s,
    )
