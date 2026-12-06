import json
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from investigator.graph.deps import Deps
from investigator.graph.llm import structured
from investigator.graph.prompts import reporter as prompts
from investigator.graph.state import Finding, InvestigationState, RCAReport


async def report(state: InvestigationState, deps: Deps) -> dict[str, Any]:
    findings = state.get("findings", [])
    if not any(f.status == "ok" for f in findings):
        # Nothing to reason about, so don't pay a model to guess.
        return {"report": _no_evidence_report(findings)}

    messages = [
        SystemMessage(prompts.SYSTEM),
        HumanMessage(
            prompts.USER.format(
                alert=state["alert"],
                started_at=state["started_at"].isoformat(),
                hypotheses=_as_json(state.get("hypotheses", [])),
                findings=_as_json(findings),
            )
        ),
    ]
    rca, call = await structured(deps.reporter_model, RCAReport, messages, "reporter")
    return {"report": rca, "usage": [call]}


def _as_json(items: list[Any]) -> str:
    return json.dumps([item.model_dump(mode="json") for item in items], indent=1)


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
