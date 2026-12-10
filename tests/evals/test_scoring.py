from datetime import UTC, datetime

from evals.audit import unsupported_in_report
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
    assert "| c | full | ERROR: TimeoutError |" in markdown
    assert "- Errors: 1" in markdown


def test_each_setup_gets_its_own_summary() -> None:
    runs = [
        EvalRun(scenario="a", attempt=1, setup=setup, result=r, score=score(r, TRUTH, None))
        for setup, r in [("full", result()), ("single_agent", result(service="orders"))]
    ]
    eval_report = EvalReport(
        label="compare",
        commit="abc1234",
        started_at=datetime(2026, 12, 7, tzinfo=UTC),
        cooldown_s=90,
        settings={},
        runs=runs,
    )

    markdown = to_markdown(eval_report)

    full, single = markdown.split("## full")[1].split("## single_agent")
    assert "Root cause correct (service and category): 1/1 (100%)" in full
    assert "Root cause correct (service and category): 0/1 (0%)" in single


def test_report_evidence_needs_a_verified_check_behind_it() -> None:
    verified = Evidence(tool="loki_query", query="q1", snippet="payment failed")
    rejected = Evidence(tool="loki_query", query="q2", snippet="made up")
    invented = Evidence(tool="loki_query", query="q3", snippet="never cited by a worker")
    checks = [
        EvidenceCheck(worker="logs", round=0, evidence=verified, verified=True, reason=""),
        EvidenceCheck(worker="logs", round=0, evidence=rejected, verified=False, reason=""),
    ]
    rca = report("payments", "dependency_latency").model_copy(
        update={"evidence": [verified, rejected, invented]}
    )

    assert unsupported_in_report(rca, checks) == 2


def test_checks_run_after_the_investigation_replace_the_judges() -> None:
    # A setup without a Judge has no checks of its own; the runner passes the audit's.
    no_judge = result().model_copy(update={"evidence_checks": []})
    evidence = Evidence(tool="t", query="q", snippet="s")
    audited = [EvidenceCheck(worker="logs", round=0, evidence=evidence, verified=False, reason="")]

    scored = score(no_judge, TRUTH, None, audited)

    assert (scored.evidence_rejected, scored.evidence_total) == (1, 1)
