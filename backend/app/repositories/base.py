from __future__ import annotations

import math
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def paginate_select(
    session: AsyncSession,
    stmt: Select[Any],
    *,
    page: int,
    page_size: int,
) -> tuple[list[Any], int, int]:
    """Execute a paginated SQLAlchemy select and return (items, total, total_pages)."""
    count_stmt = select(func.count()).select_from(stmt.order_by(None).subquery())
    total = int((await session.execute(count_stmt)).scalar_one())
    offset = (page - 1) * page_size
    rows = (await session.execute(stmt.offset(offset).limit(page_size))).scalars().all()
    total_pages = math.ceil(total / page_size) if total > 0 else 0
    return list(rows), total, total_pages
