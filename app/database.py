"""DispatchIQ — Async database connection pool (asyncpg).

Manages a high-performance asyncpg connection pool with lifecycle
tied to the FastAPI application lifespan.
"""

from __future__ import annotations

import logging
from typing import Optional

import asyncpg

from app.config import settings

logger = logging.getLogger("dispatchiq.database")

# Module-level pool reference
_pool: Optional[asyncpg.Pool] = None  # type: ignore[type-arg]


async def init_pool() -> asyncpg.Pool:  # type: ignore[type-arg]
    """Initialise the asyncpg connection pool.

    Called once during application startup.  The pool is configured for
    high-throughput: aggressive min/max sizing and connection recycling.

    Returns:
        The initialised ``asyncpg.Pool`` instance.
    """
    global _pool  # noqa: PLW0603

    logger.info(
        "Initialising asyncpg pool  min=%d  max=%d",
        settings.db_pool_min_size,
        settings.db_pool_max_size,
    )

    _pool = await asyncpg.create_pool(
        dsn=settings.database_url,
        min_size=settings.db_pool_min_size,
        max_size=settings.db_pool_max_size,
        max_queries=settings.db_pool_max_queries,
        max_inactive_connection_lifetime=settings.db_pool_max_inactive_connection_lifetime,
        command_timeout=10.0,
    )

    if _pool is None:
        raise RuntimeError("Failed to create asyncpg connection pool")

    logger.info("asyncpg pool ready")
    return _pool


async def close_pool() -> None:
    """Gracefully close the connection pool.

    Called during application shutdown.
    """
    global _pool  # noqa: PLW0603

    if _pool is not None:
        logger.info("Closing asyncpg pool…")
        await _pool.close()
        _pool = None
        logger.info("asyncpg pool closed")


def get_pool() -> asyncpg.Pool:  # type: ignore[type-arg]
    """Return the active connection pool.

    Raises:
        RuntimeError: If the pool has not been initialised yet.
    """
    if _pool is None:
        raise RuntimeError(
            "Database pool is not initialised. "
            "Ensure init_pool() is called during application startup."
        )
    return _pool
