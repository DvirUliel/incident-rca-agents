"""The OpenAPI schema the UI generates its types from."""

from typing import Any

from investigator.api.app import create_app
from investigator.graph.state import JudgeReview
from tests.investigator.graph.fakes import make_settings


def schema() -> dict[str, Any]:
    return create_app(make_settings()).openapi()


def test_the_event_stream_documents_its_event_types() -> None:
    spec = schema()
    events = spec["components"]["schemas"]["InvestigationEvent"]
    stream = spec["paths"]["/investigations/{id}/events"]["get"]["responses"]["200"]["content"]
    data = stream["text/event-stream"]["itemSchema"]["properties"]["data"]

    assert set(events["discriminator"]["mapping"]) == {
        "status",
        "planner.hypotheses",
        "worker.tool_call",
        "worker.finding",
        "judge.verdict",
        "report",
    }
    assert data["contentSchema"] == {"$ref": "#/components/schemas/InvestigationEvent"}


def test_fields_with_defaults_are_required_in_responses() -> None:
    components = schema()["components"]["schemas"]

    assert "type" in components["StatusChanged"]["required"]
    assert {"claim", "evidence", "confidence"} <= set(components["Finding"]["required"])


def test_the_schema_claude_fills_in_is_unchanged() -> None:
    # The Judge may leave follow_ups out; only response schemas mark defaults required.
    assert "follow_ups" not in JudgeReview.model_json_schema().get("required", [])
