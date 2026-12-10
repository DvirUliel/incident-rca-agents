from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from investigator.graph.deps import Deps
from investigator.graph.llm import structured
from investigator.graph.prompts import reporter as prompts
from investigator.graph.render import findings_text, hypotheses_text, timing_text
from investigator.graph.state import Finding, InvestigationState, RCAReport


async def report(state: InvestigationState, deps: Deps) -> dict[str, Any]:
    findings = state.get("findings", [])
    if not any(f.status == "ok" for f in findings):
        # Nothing to reason about, so don't pay a model to guess.
        return {"report": _no_evidence_report(findings)}

    verdict = state.get("verdict")
    common = {
        "alert": state["alert"],
        "timing": timing_text(state["fired_at"], state["started_at"]),
        "hypotheses": hypotheses_text(state.get("hypotheses", [])),
    }
    if verdict is None:
        # No Judge ran (a comparison setup, D44): show every finding, and don't claim it was
        # verified or reviewed.
        messages = [
            SystemMessage(prompts.SYSTEM_UNREVIEWED),
            HumanMessage(
                prompts.USER_UNREVIEWED.format(**common, findings=findings_text(findings, []))
            ),
        ]
    else:
        messages = [
            SystemMessage(prompts.SYSTEM),
            HumanMessage(
                prompts.USER.format(
                    **common,
                    # Rejected evidence never reaches the report, so it can't be cited.
                    findings=findings_text(
                        findings, state.get("evidence_checks", []), verified_only=True
                    ),
                    assessment=verdict.assessment,
                )
            ),
        ]
    rca, call = await structured(deps.reporter_model, RCAReport, messages, "reporter")
    return {"report": rca, "usage": [call]}


def _no_evidence_report(findings: list[Finding]) -> RCAReport:
    errors = "; ".join(f"{f.worker}: {f.error}" for f in findings) or "no workers ran"
    return RCAReport(
        root_cause_service="unknown",
        category="unknown",
        summary=f"The investigation failed: no specialist returned a finding ({errors}).",
        timeline=[],
        evidence=[],
        confidence=0.0,
        suggested_fix="Check that Loki, Prometheus and the deploy log are reachable, then rerun.",
    )
