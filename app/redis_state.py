"""DispatchIQ — Async Redis state manager for dispatch queues.

Manages transient dispatch state in Redis:
- Geohash-partitioned order queues  (``dispatch:orders:{zone}``)
- Real-time rider location index    (``dispatch:riders:{zone}``)

All multi-step operations are pipelined to minimise network round-trips.
Fully typed for mypy --strict compliance.
"""

from __future__ import annotations

import logging
from typing import Final, Optional

import redis.asyncio as aioredis

from app.models import OrderInQueue, RiderInZone

logger = logging.getLogger("dispatchiq.redis_state")

# ── Key prefixes ──────────────────────────────────────────────────────────────

_ORDER_QUEUE_PREFIX: Final[str] = "dispatch:orders:"
_RIDER_INDEX_PREFIX: Final[str] = "dispatch:riders:"


class RedisStateManager:
    """Async Redis state manager for the dispatch pipeline.

    Maintains two families of keys per geohash zone:
    - **Order queues** (Redis List): FIFO of serialised ``OrderInQueue``.
    - **Rider indexes** (Redis Hash): rider-id → serialised ``RiderInZone``.

    All public methods are async and safe for concurrent use from the
    FastAPI event loop.
    """

    __slots__ = ("_pool", "_client", "_url", "_max_connections")

    def __init__(self, url: str, max_connections: int = 50) -> None:
        self._url: str = url
        self._max_connections: int = max_connections
        self._pool: Optional[aioredis.ConnectionPool] = None
        self._client: Optional[aioredis.Redis] = None  # type: ignore[type-arg]

    # ── Lifecycle ─────────────────────────────────────────────────────────

    async def init_pool(self) -> None:
        """Create the async connection pool and client."""
        logger.info(
            "Initialising Redis pool  url=%s  max_connections=%d",
            self._url,
            self._max_connections,
        )
        self._pool = aioredis.ConnectionPool.from_url(
            self._url,
            max_connections=self._max_connections,
            decode_responses=True,
        )
        self._client = aioredis.Redis(connection_pool=self._pool)

        # Verify connectivity
        pong: str = await self._client.ping()  # type: ignore[assignment]
        logger.info("Redis pool ready  ping=%s", pong)

    async def close(self) -> None:
        """Gracefully shut down the Redis client and pool."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        if self._pool is not None:
            await self._pool.aclose()
            self._pool = None
        logger.info("Redis pool closed")

    @property
    def client(self) -> aioredis.Redis:  # type: ignore[type-arg]
        """Return the active Redis client (raises if not initialised)."""
        if self._client is None:
            raise RuntimeError(
                "Redis client not initialised. Call init_pool() first."
            )
        return self._client

    # ── Order Queue Operations ────────────────────────────────────────────

    async def enqueue_order(self, zone: str, order: OrderInQueue) -> int:
        """Push an order onto the zone's dispatch queue.

        Args:
            zone:  Geohash string identifying the pickup zone.
            order: The order to enqueue.

        Returns:
            The new length of the queue after the push.
        """
        key: str = f"{_ORDER_QUEUE_PREFIX}{zone}"
        payload: str = order.model_dump_json()
        length: int = await self.client.lpush(key, payload)
        logger.debug("enqueue_order  zone=%s  queue_len=%d", zone, length)
        return length

    async def drain_zone_orders(
        self, zone: str, limit: int
    ) -> list[OrderInQueue]:
        """Atomically drain up to *limit* orders from a zone queue.

        Uses a pipeline (``LRANGE`` + ``LTRIM``) so the pop is atomic
        with respect to concurrent readers.

        Args:
            zone:  Geohash zone to drain.
            limit: Maximum number of orders to return.

        Returns:
            List of drained orders (oldest first).
        """
        key: str = f"{_ORDER_QUEUE_PREFIX}{zone}"

        async with self.client.pipeline(transaction=True) as pipe:
            # Orders are LPUSH'd, so newest at head.  We drain from the
            # tail (oldest first) to respect FIFO ordering.
            pipe.lrange(key, -limit, -1)   # type: ignore[union-attr]
            pipe.ltrim(key, 0, -(limit + 1))  # type: ignore[union-attr]
            results: list[object] = await pipe.execute()

        raw_items: list[str] = results[0]  # type: ignore[assignment]

        if not raw_items:
            return []

        orders: list[OrderInQueue] = [
            OrderInQueue.model_validate_json(item) for item in raw_items
        ]
        logger.debug(
            "drain_zone_orders  zone=%s  count=%d", zone, len(orders)
        )
        return orders

    # ── Rider Index Operations ────────────────────────────────────────────

    async def register_rider(self, zone: str, rider: RiderInZone) -> None:
        """Register (or update) a rider in the zone's availability index.

        Args:
            zone:  Geohash zone the rider occupies.
            rider: Rider snapshot to store.
        """
        key: str = f"{_RIDER_INDEX_PREFIX}{zone}"
        field: str = str(rider.id)
        payload: str = rider.model_dump_json()
        await self.client.hset(key, field, payload)
        logger.debug("register_rider  zone=%s  rider=%s", zone, field)

    async def remove_rider(self, zone: str, rider_id: str) -> None:
        """Remove a rider from a zone's availability index.

        Args:
            zone:     Geohash zone.
            rider_id: UUID string of the rider to remove.
        """
        key: str = f"{_RIDER_INDEX_PREFIX}{zone}"
        await self.client.hdel(key, rider_id)
        logger.debug("remove_rider  zone=%s  rider=%s", zone, rider_id)

    async def get_zone_riders(self, zone: str) -> list[RiderInZone]:
        """Retrieve all available riders in a zone.

        Args:
            zone: Geohash zone to query.

        Returns:
            List of ``RiderInZone`` snapshots.
        """
        key: str = f"{_RIDER_INDEX_PREFIX}{zone}"
        raw: dict[str, str] = await self.client.hgetall(key)  # type: ignore[assignment]

        if not raw:
            return []

        riders: list[RiderInZone] = [
            RiderInZone.model_validate_json(v) for v in raw.values()
        ]
        logger.debug(
            "get_zone_riders  zone=%s  count=%d", zone, len(riders)
        )
        return riders

    # ── Zone Discovery ────────────────────────────────────────────────────

    async def get_active_zones(self) -> list[str]:
        """Discover zones that have pending orders in their queue.

        Performs an async ``SCAN`` for ``dispatch:orders:*`` keys and
        returns the zone portion of each key.

        Returns:
            Sorted list of geohash zone strings with non-empty queues.
        """
        pattern: str = f"{_ORDER_QUEUE_PREFIX}*"
        prefix_len: int = len(_ORDER_QUEUE_PREFIX)

        zones: list[str] = []
        cursor: int = 0

        while True:
            cursor, keys = await self.client.scan(
                cursor=cursor, match=pattern, count=100
            )
            for key in keys:
                zone: str = key[prefix_len:] if isinstance(key, str) else key.decode()[prefix_len:]
                zones.append(zone)
            if cursor == 0:
                break

        zones.sort()
        logger.debug("get_active_zones  count=%d", len(zones))
        return zones
