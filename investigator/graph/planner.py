from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage

from investigator.graph.deps import Deps
from investigator.graph.llm import structured
from investigator.graph.prompts import planner as prompts
from investigator.graph.render import timing_text
from investigator.graph.state import InvestigationState, PlannerOutput


async def plan(state: InvestigationState, deps: Deps) -> dict[str, Any]:
    messages = [
        SystemMessage(prompts.SYSTEM),
        HumanMessage(
            prompts.USER.format(
                alert=state["alert"],
                timing=timing_text(state["fired_at"], state["started_at"]),
                topology=deps.topology.model_dump_json(indent=2),
            )
        ),
    ]
    output, call = await structured(deps.planner_model, PlannerOutput, messages, "planner")
    return {"hypotheses": output.hypotheses, "tasks": output.tasks(), "usage": [call]}
