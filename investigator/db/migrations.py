"""Forward-only SQL migrations, the same pattern as the orders service (D16).

Each file in migrations/ is applied once, in filename order, and recorded in
schema_migrations. LangGraph's checkpoint tables are managed by the checkpointer itself.
"""

import logging
from pathlib import Path
from typing import Any

from psycopg import AsyncConnection

logger = logging.getLogger("investigator.migrations")

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# Arbitrary constant: API replicas starting together take turns migrating.
_ADVISORY_LOCK_ID = 7_340_101


async def migrate(conn: AsyncConnection[Any]) -> list[str]:
    """Apply pending migrations and return the versions that were applied."""
    applied_now: list[str] = []
    async with conn.transaction():
        # Released automatically at the end of the transaction.
        await conn.execute("SELECT pg_advisory_xact_lock(%s)", (_ADVISORY_LOCK_ID,))
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "  version TEXT PRIMARY KEY,"
            "  applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
        cursor = await conn.execute("SELECT version FROM schema_migrations")
        done = {row["version"] for row in await cursor.fetchall()}

        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.stem in done:
                continue
            # A file holds several statements, which can't be one prepared statement.
            await conn.execute(path.read_text(), prepare=False)
            await conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,))
            applied_now.append(path.stem)

    if applied_now:
        logger.info("migrations applied", extra={"versions": applied_now})
    return applied_now
