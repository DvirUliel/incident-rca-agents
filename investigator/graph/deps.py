from dataclasses import dataclass

from langchain_core.language_models import BaseChatModel

from investigator.config import Settings
from investigator.graph.toolbox import ToolboxFactory
from investigator.tools.topology import Topology


@dataclass(frozen=True)
class Deps:
    """Everything the nodes need from outside. Tests pass fake models and tools here."""

    settings: Settings
    planner_model: BaseChatModel
    worker_model: BaseChatModel
    judge_model: BaseChatModel
    reporter_model: BaseChatModel
    toolbox: ToolboxFactory
    topology: Topology
