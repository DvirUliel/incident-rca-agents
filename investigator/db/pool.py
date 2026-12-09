from typing import Any

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from investigator.config import Settings


def make_pool(settings: Settings) -> AsyncConnectionPool[Any]:
    """One pool for our tables and the LangGraph checkpointer. Opened by the caller."""
    return AsyncConnectionPool(
        settings.database_url,
        max_size=settings.db_pool_max_size,
        open=False,
        # The connection settings LangGraph's checkpointer is built for: autocommit (it
        # manages its own transactions), statements prepared from their first use, rows
        # as dicts.
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
    )
