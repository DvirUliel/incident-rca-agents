"""Scores one investigation against its scenario's ground truth.

Service and category are exact matches (the headline accuracy). The explanation is graded by
an LLM, because a correct mechanism can be worded in many ways.
"""

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from evals.audit import unsupported_in_report
from evals.scenario import GroundTruth
from investigator.graph.llm import structured
from investigator.graph.state import EvidenceCheck, LLMCall, RCAReport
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
    # Every evidence item the agents cited, checked by re-running its query (in-run by the
    # Judge, or afterwards for setups without one).
    evidence_total: int
    evidence_rejected: int
    # Evidence in the final report that no verified check backs (D44). Defaults keep results
    # saved before the comparison study loadable.
    report_evidence_total: int = 0
    report_evidence_unsupported: int = 0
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


def score(
    result: InvestigationResult,
    truth: GroundTruth,
    grade: ExplanationGrade | None,
    checks: list[EvidenceCheck] | None = None,
) -> Score:
    checks = result.evidence_checks if checks is None else checks
    service_ok, category_ok = match(result.report, truth)
    return Score(
        service_correct=service_ok,
        category_correct=category_ok,
        explanation_correct=grade.correct if grade else None,
        explanation_reason=grade.reason if grade else "not graded",
        evidence_total=len(checks),
        evidence_rejected=sum(not c.verified for c in checks),
        report_evidence_total=len(result.report.evidence),
        report_evidence_unsupported=unsupported_in_report(result.report, checks),
        judge_rounds=result.judge_rounds,
        cost_usd=result.cost_usd,
        duration_s=result.duration_s,
    )
