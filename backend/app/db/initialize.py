from __future__ import annotations

import asyncio

from sqlalchemy import text

from app.db import models  # noqa: F401 - register all ORM tables before creating the schema
from app.db.base import Base
from app.db.session import dispose_engine, get_engine


async def initialize_database() -> None:
    """Create the PostgreSQL schema for a fresh installation without altering existing tables."""
    engine = get_engine()
    try:
        if engine.dialect.name != "postgresql":
            raise RuntimeError("Database initialization requires PostgreSQL with pgvector.")
        async with engine.begin() as connection:
            await connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await connection.run_sync(Base.metadata.create_all)
    finally:
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(initialize_database())
