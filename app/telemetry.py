"""DispatchIQ — Telemetry collector for real-time dispatch metrics.

Reads queue depths, rider counts, and per-zone P95 dispatch latency
from Redis.  All data is assembled into a ``TelemetrySnapshot`` for
WebSocket broadcast.

Fully typed for mypy --strict compliance.
"""

from __future__ import annotations

import logging
import time
from typing import Final

import redis.asyncio as aioredis

from app.models import TelemetrySnapshot, ZoneTelemetry
from app.redis_state import RedisStateManager

logger = logging.getLogger("dispatchiq.telemetry")

# ── Redis key patterns ────────────────────────────────────────────────────────

_ORDER_QUEUE_PREFIX: Final[str] = "dispatch:orders:"
_RIDER_INDEX_PREFIX: Final[str] = "dispatch:riders:"
_LATENCY_PREFIX: Final[str] = "dispatch:latency:"
_ASSIGNMENT_COUNTER: Final[str] = "dispatch:stats:assignments_60s"


class TelemetryCollector:
    """Collects real-time dispatch metrics from Redis.

    Uses pipelined commands to minimise round-trips.  Each call to
    ``collect_snapshot()`` produces a complete ``TelemetrySnapshot``.
    """

    __slots__ = ("_redis",)

    def __init__(self, redis_state: RedisStateManager) -> None:
        self._redis: RedisStateManager = redis_state

    async def collect_snapshot(self) -> TelemetrySnapshot:
        """Gather all dispatch metrics and return a snapshot.

        Steps:
        1. SCAN for active order queue keys.
        2. Pipeline LLEN (queue depth) + HLEN (rider count) for each zone.
        3. Compute P95 latency from sorted sets.
        4. Assemble ZoneTelemetry objects.
        """
        from datetime import datetime, timezone

        client: aioredis.Redis = self._redis.client  # type: ignore[type-arg]
        now: float = time.time()

        # ① Discover all zones (order queues + rider indexes)
        zones: set[str] = set()
        prefix_len_orders: int = len(_ORDER_QUEUE_PREFIX)
        prefix_len_riders: int = len(_RIDER_INDEX_PREFIX)

        cursor: int = 0
        while True:
            cursor, keys = await client.scan(
                cursor=cursor, match=f"{_ORDER_QUEUE_PREFIX}*", count=200
            )
            for k in keys:
                key_str: str = k if isinstance(k, str) else k.decode()
                zones.add(key_str[prefix_len_orders:])
            if cursor == 0:
                break

        cursor = 0
        while True:
            cursor, keys = await client.scan(
                cursor=cursor, match=f"{_RIDER_INDEX_PREFIX}*", count=200
            )
            for k in keys:
                key_str = k if isinstance(k, str) else k.decode()
                zones.add(key_str[prefix_len_riders:])
            if cursor == 0:
                break

        if not zones:
            return TelemetrySnapshot(
                timestamp=datetime.now(timezone.utc),
                zones=[],
                total_pending_orders=0,
                total_available_riders=0,
                total_assignments_last_60s=0,
            )

        sorted_zones: list[str] = sorted(zones)

        # ② Pipeline: LLEN + HLEN + ZRANGEBYSCORE for each zone
        async with client.pipeline(transaction=False) as pipe:
            for zone in sorted_zones:
                pipe.llen(f"{_ORDER_QUEUE_PREFIX}{zone}")       # type: ignore[union-attr]
                pipe.hlen(f"{_RIDER_INDEX_PREFIX}{zone}")       # type: ignore[union-attr]
                # Latency samples from last 60s (scores = timestamps)
                pipe.zrangebyscore(                             # type: ignore[union-attr]
                    f"{_LATENCY_PREFIX}{zone}",
                    min=now - 60.0,
                    max=now,
                )
            # Global assignment counter
            pipe.get(_ASSIGNMENT_COUNTER)                       # type: ignore[union-attr]
            results: list[object] = await pipe.execute()

        # ③ Parse results (3 results per zone + 1 global)
        zone_telemetries: list[ZoneTelemetry] = []
        total_orders: int = 0
        total_riders: int = 0

        for i, zone in enumerate(sorted_zones):
            base: int = i * 3
            queue_depth: int = int(results[base])               # type: ignore[arg-type]
            rider_count: int = int(results[base + 1])           # type: ignore[arg-type]
            latency_samples: list[str] = results[base + 2]      # type: ignore[assignment]

            # Compute P95
            p95: float = 0.0
            if latency_samples:
                values: list[float] = sorted(
                    float(s) for s in latency_samples
                )
                idx: int = max(0, int(len(values) * 0.95) - 1)
                p95 = values[idx]

            saturation: float = queue_depth / max(1, rider_count)

            zone_telemetries.append(
                ZoneTelemetry(
                    zone=zone,
                    queue_depth=queue_depth,
                    rider_count=rider_count,
                    p95_latency_ms=round(p95, 2),
                    saturation_ratio=round(saturation, 2),
                )
            )

            total_orders += queue_depth
            total_riders += rider_count

        # Global assignment count
        raw_count: object = results[-1]
        total_assignments: int = int(raw_count) if raw_count else 0  # type: ignore[arg-type]

        return TelemetrySnapshot(
            timestamp=datetime.now(timezone.utc),
            zones=zone_telemetries,
            total_pending_orders=total_orders,
            total_available_riders=total_riders,
            total_assignments_last_60s=total_assignments,
        )

    async def record_latency(
        self, zone: str, latency_ms: float
    ) -> None:
        """Record a dispatch latency sample for a zone.

        Stored as a sorted set where:
        - member = latency value (ms)
        - score  = current timestamp (for TTL windowing)
        """
        client: aioredis.Redis = self._redis.client  # type: ignore[type-arg]
        now: float = time.time()
        key: str = f"{_LATENCY_PREFIX}{zone}"

        async with client.pipeline(transaction=False) as pipe:
            pipe.zadd(key, {str(latency_ms): now})              # type: ignore[union-attr]
            # Prune samples older than 60s
            pipe.zremrangebyscore(key, "-inf", now - 60.0)       # type: ignore[union-attr]
            await pipe.execute()

    async def increment_assignments(self, count: int) -> None:
        """Increment the rolling assignment counter."""
        client: aioredis.Redis = self._redis.client  # type: ignore[type-arg]
        async with client.pipeline(transaction=False) as pipe:
            pipe.incrby(_ASSIGNMENT_COUNTER, count)              # type: ignore[union-attr]
            pipe.expire(_ASSIGNMENT_COUNTER, 120)                # type: ignore[union-attr]
            await pipe.execute()
