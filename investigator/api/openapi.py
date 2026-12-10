"""The API's OpenAPI schema, including the event types sent over SSE.

FastAPI documents a stream's frame (id, event, data) but not what's inside `data`, so the event
models are added here. The UI generates its TypeScript types from this schema.

Print it: uv run python -m investigator.api.openapi
"""

import json
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

from investigator.events import EVENT_ADAPTER

EVENTS_PATH = "/investigations/{id}/events"
_REF = "#/components/schemas/{model}"


def openapi_schema(app: FastAPI) -> dict[str, Any]:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
    events = EVENT_ADAPTER.json_schema(ref_template=_REF, mode="serialization")
    components = schema.setdefault("components", {}).setdefault("schemas", {})
    for name, model in events.pop("$defs").items():
        components.setdefault(name, model)
    components["InvestigationEvent"] = events

    stream = schema["paths"][EVENTS_PATH]["get"]["responses"]["200"]["content"]
    stream["text/event-stream"]["itemSchema"]["properties"]["data"] = {
        "contentMediaType": "application/json",
        "contentSchema": {"$ref": _REF.format(model="InvestigationEvent")},
    }
    app.openapi_schema = schema
    return schema


def main() -> None:
    from investigator.api.app import create_app

    print(json.dumps(create_app().openapi(), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
