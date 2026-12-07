from datetime import UTC, datetime

from evals.report import EvalReport, EvalRun, to_markdown
from evals.scenario import GroundTruth
from evals.scoring import ExplanationGrade, match, score
from investigator.graph.state import Evidence, EvidenceCheck, RCAReport, RootCauseCategory
from investigator.run import InvestigationResult

TRUTH = GroundTruth(
    services=["payments", "payment provider"],
    categories=["dependency_latency"],
    mechanism="the payment provider is slow",
)


def report(service: str, category: RootCauseCategory) -> RCAReport:
    return RCAReport(
        root_cause_service=service,
        category=category,
        summary="s",
        timeline=[],
        evidence=[],
        confidence=0.8,
        suggested_fix="f",
    )


def result(service: str = "payments", rejected: int = 0) -> InvestigationResult:
    evidence = Evidence(tool="t", query="q", snippet="s")
    checks = [
        EvidenceCheck(worker="logs", round=0, evidence=evidence, verified=i >= rejected, reason="")
        for i in range(3)
    ]
    return InvestigationResult(
        alert="5xx",
        fired_at=datetime(2026, 12, 7, tzinfo=UTC),
        started_at=datetime(2026, 12, 7, tzinfo=UTC),
        report=report(service, "dependency_latency"),
        hypotheses=[],
        findings=[],
        evidence_checks=checks,
        verdict=None,
        judge_rounds=1,
        usage=[],
        cost_usd=0.05,
        duration_s=40.0,
    )


def test_any_accepted_service_name_matches_ignoring_case() -> None:
    assert match(report(" Payment Provider ", "dependency_latency"), TRUTH) == (True, True)


def test_wrong_service_or_category_does_not_match() -> None:
    assert match(report("orders", "dependency_latency"), TRUTH) == (False, True)
    assert match(report("payments", "dependency_error"), TRUTH) == (True, False)


def test_score_counts_rejected_evidence_and_keeps_the_grade() -> None:
    grade = ExplanationGrade(reason="same mechanism", correct=True)
    s = score(result(rejected=1), TRUTH, grade)

    assert s.correct
    assert (s.evidence_rejected, s.evidence_total) == (1, 3)
    assert s.explanation_correct is True


def test_markdown_summary_counts_errors_as_failures() -> None:
    ok = EvalRun(scenario="a", attempt=1, result=result(), score=score(result(), TRUTH, None))
    wrong_result = result(service="orders")
    wrong = EvalRun(
        scenario="b", attempt=1, result=wrong_result, score=score(wrong_result, TRUTH, None)
    )
    crashed = EvalRun(scenario="c", attempt=1, error="TimeoutError")
    eval_report = EvalReport(
        label="test",
        commit="abc1234",
        started_at=datetime(2026, 12, 7, tzinfo=UTC),
        cooldown_s=90,
        settings={"worker_model": "claude-haiku-5-5"},
        runs=[ok, wrong, crashed],
    )

    markdown = to_markdown(eval_report)

    assert "Root cause correct (service and category): 1/3 (33%)" in markdown
    assert "| c | ERROR: TimeoutError |" in markdown
    assert "- Errors: 1" in markdown
