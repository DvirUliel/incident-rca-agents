from typing import Any

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg_pool import AsyncConnectionPool

from investigator.graph.state import CHECKPOINT_TYPES


def checkpoint_serializer() -> JsonPlusSerializer:
    # An explicit allowlist: other classes come back as plain data, never as objects.
    return JsonPlusSerializer(allowed_msgpack_modules=CHECKPOINT_TYPES)


def make_checkpointer(pool: AsyncConnectionPool[Any]) -> AsyncPostgresSaver:
    """Saves graph state to Postgres. Call setup() once before use (it creates its tables)."""
    return AsyncPostgresSaver(pool, serde=checkpoint_serializer())
