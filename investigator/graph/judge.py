from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from investigator.graph.deps import Deps
from investigator.graph.llm import structured
from investigator.graph.prompts import judge as prompts
from investigator.graph.render import findings_text, hypotheses_text, timing_text
from investigator.graph.state import InvestigationState, JudgeReview
from investigator.graph.verify import check_findings


async def judge(state: InvestigationState, deps: Deps) -> dict[str, Any]:
    # The round whose findings just arrived equals the number of reviews so far.
    round_ = state.get("judge_rounds", 0)
    findings = state.get("findings", [])
    kits = deps.toolbox(state["started_at"], state["fired_at"])
    tools = {tool.name: tool for kit in kits.values() for tool in kit}
    new = [f for f in findings if f.round == round_ and f.status == "ok"]
    checks = await check_findings(new, tools, deps.settings)
    update: dict[str, Any] = {"evidence_checks": checks, "judge_rounds": round_ + 1}

    if not any(f.status == "ok" for f in findings):
        # Every worker failed: asking them again won't help and there's nothing to weigh.
        update["verdict"] = JudgeReview(
            decision="accept", assessment="No specialist returned a finding to review."
        )
        return update

    messages = [
        SystemMessage(prompts.SYSTEM),
        HumanMessage(
            prompts.USER.format(
                alert=state["alert"],
                timing=timing_text(state["fired_at"], state["started_at"]),
                rounds_left=max(deps.settings.judge_max_iterations - round_, 0),
                hypotheses=hypotheses_text(state.get("hypotheses", [])),
                findings=findings_text(findings, [*state.get("evidence_checks", []), *checks]),
            )
        ),
    ]
    review, call = await structured(deps.judge_model, JudgeReview, messages, "judge")
    return update | {"verdict": review, "usage": [call]}
