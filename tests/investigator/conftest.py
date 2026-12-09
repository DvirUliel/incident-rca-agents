from collections.abc import AsyncIterator
from typing import Any

import psycopg
import pytest
from psycopg_pool import AsyncConnectionPool

from investigator.config import Settings
from investigator.db.migrations import migrate
from investigator.db.pool import make_pool
from tests.investigator.graph.fakes import make_settings

TEST_DB = "rca_test"


@pytest.fixture
async def db_settings() -> Settings:
    """A fresh, empty rca_test database on rca-db, so tests never touch real history."""
    admin = make_settings().database_url
    async with await psycopg.AsyncConnection.connect(admin, autocommit=True) as conn:
        await conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
        await conn.execute(f"CREATE DATABASE {TEST_DB}")
    return make_settings(database_url=admin.rsplit("/", 1)[0] + f"/{TEST_DB}")


@pytest.fixture
async def db_pool(db_settings: Settings) -> AsyncIterator[AsyncConnectionPool[Any]]:
    async with make_pool(db_settings) as pool:
        async with pool.connection() as conn:
            await migrate(conn)
        yield pool
