"""Minimal forward-only SQL migrations.

Each file in migrations/ is applied once, in filename order, and recorded in
schema_migrations. A full tool like Alembic would be overkill for one table, but the
pattern is the same: versioned schema changes instead of "create if missing" at startup.
"""

import logging
from pathlib import Path

import asyncpg

logger = logging.getLogger("orders.migrations")

MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# Arbitrary constant: every orders replica uses the same lock id so only one migrates at a time.
_ADVISORY_LOCK_ID = 7_340_001


async def migrate(conn: asyncpg.Connection) -> list[str]:
    """Apply pending migrations and return the versions that were applied."""
    applied_now: list[str] = []
    async with conn.transaction():
        # Released automatically at the end of the transaction.
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _ADVISORY_LOCK_ID)
        await conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "  version TEXT PRIMARY KEY,"
            "  applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
        )
        done = {row["version"] for row in await conn.fetch("SELECT version FROM schema_migrations")}

        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.stem in done:
                continue
            await conn.execute(path.read_text())
            await conn.execute("INSERT INTO schema_migrations (version) VALUES ($1)", path.stem)
            applied_now.append(path.stem)

    if applied_now:
        logger.info("migrations applied", extra={"versions": applied_now})
    return applied_now
