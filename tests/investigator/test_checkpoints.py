"""Checkpoints may only restore the state's own classes."""

from datetime import UTC, datetime

from pydantic import BaseModel

from investigator.db.checkpoints import checkpoint_serializer
from investigator.graph.state import Evidence, Finding, ToolRecord


class NotAllowed(BaseModel):
    command: str


def test_state_types_round_trip() -> None:
    serde = checkpoint_serializer()
    finding = Finding(
        worker="logs",
        status="ok",
        claim="payments crashes",
        confidence=0.9,
        evidence=[Evidence(tool="loki_query", query='{service="payments"}', snippet="KeyError")],
        calls=[ToolRecord(tool="loki_query", args={"logql": "x", "since": datetime.now(UTC)})],
    )

    restored = serde.loads_typed(serde.dumps_typed([finding]))

    assert restored == [finding]


def test_other_classes_are_not_rebuilt() -> None:
    serde = checkpoint_serializer()

    restored = serde.loads_typed(serde.dumps_typed(NotAllowed(command="rm -rf /")))

    assert not isinstance(restored, NotAllowed)
