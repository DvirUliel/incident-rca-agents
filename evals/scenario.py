"""Eval scenarios: a fault to inject, the alert an on-call engineer would get, and the answer.

The ground truth lives here and in the sandbox only. Nothing under investigator/ may import
this package (tests/investigator/test_boundaries.py checks it).
"""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from investigator.graph.state import RootCauseCategory

SCENARIOS_DIR = Path(__file__).parent / "scenarios"


class GroundTruth(BaseModel):
    # Accepted names for the root cause. A provider fault may fairly be named after payments
    # (the service we own) or the provider itself.
    services: list[str] = Field(min_length=1)
    categories: list[RootCauseCategory] = Field(min_length=1)
    # What a correct explanation must say, for the LLM grader.
    mechanism: str


# tuned: used while improving the prompts. held_out: written before any agent ran on it and
# never used for tuning, so its score is the honest one (D46). hard: also never tuned on,
# built with decoys to find where one agent stops being enough (D48).
Split = Literal["tuned", "held_out", "hard"]


class EvalScenario(BaseModel):
    name: str
    fault: str  # a chaos scenario name
    split: Split = "tuned"
    alert: str
    warmup_seconds: int = Field(gt=0)
    ground_truth: GroundTruth


def load_scenarios(directory: Path = SCENARIOS_DIR) -> list[EvalScenario]:
    return [
        EvalScenario.model_validate({"name": path.stem, **tomllib.loads(path.read_text())})
        for path in sorted(directory.glob("*.toml"))
    ]
