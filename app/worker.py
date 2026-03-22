"""DispatchIQ — Async dispatch worker loop.

Continuously polls Redis zone queues, batches co-located orders, offloads
the Hungarian assignment to a ``ProcessPoolExecutor``, and persists the
results to PostgreSQL.

The CPU-heavy matching is wrapped in ``loop.run_in_executor()`` so it
never blocks the main async event loop.
Fully typed for mypy --strict compliance.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from typing import Any, Optional

import asyncpg

from app.batching import build_batches
from app.config import Settings
from app.matcher import match_batches_to_riders
from app.models import (
    Assignment,
    DeliveryBatch,
    DispatchResult,
    OrderInQueue,
    RiderInZone,
)
from app.redis_state import RedisStateManager
from app.telemetry import TelemetryCollector

logger = logging.getLogger("dispatchiq.worker")

# ── SQL ───────────────────────────────────────────────────────────────────────

_ASSIGN_ORDER_SQL: str = """
    UPDATE orders
       SET status           = 'assigned',
           assigned_rider_id = $1,
           assigned_at       = $2,
           updated_at        = $2
     WHERE id = $3
       AND status = 'pending'
"""

_MARK_RIDER_BUSY_SQL: str = """
    UPDATE riders
       SET status     = 'busy',
           updated_at = $1
     WHERE id = $2
"""


class DispatchWorker:
    """Background async worker that orchestrates the dispatch pipeline.

    Lifecycle
    ---------
    1. ``run()`` is launched as an ``asyncio.Task``.
    2. Each iteration: discover active zones → per zone, drain orders,
       batch them, find riders, solve assignment, persist.
    3. ``stop()`` sets the cancellation event for graceful shutdown.
    """

    __slots__ = (
        "_redis",
        "_db_pool",
        "_executor",
        "_settings",
        "_stop_event",
        "_task",
        "_telemetry",
    )

    def __init__(
        self,
        redis_state: RedisStateManager,
        db_pool: asyncpg.Pool,  # type: ignore[type-arg]
        executor: ProcessPoolExecutor,
        settings: Settings,
        telemetry: TelemetryCollector | None = None,
    ) -> None:
        self._redis: RedisStateManager = redis_state
        self._db_pool: asyncpg.Pool = db_pool  # type: ignore[type-arg]
        self._executor: ProcessPoolExecutor = executor
        self._settings: Settings = settings
        self._stop_event: asyncio.Event = asyncio.Event()
        self._task: Optional[asyncio.Task[None]] = None
        self._telemetry: TelemetryCollector | None = telemetry

    # ── Control ───────────────────────────────────────────────────────────

    def start(self) -> asyncio.Task[None]:
        """Spawn the worker as a background ``asyncio.Task``."""
        self._task = asyncio.create_task(self.run(), name="dispatch-worker")
        logger.info("Dispatch worker started")
        return self._task

    def stop(self) -> None:
        """Signal the worker to stop after the current cycle."""
        self._stop_event.set()
        logger.info("Dispatch worker stop requested")

    # ── Main Loop ─────────────────────────────────────────────────────────

    async def run(self) -> None:
        """Main dispatch loop — polls Redis, batches, matches, persists."""
        poll_s: float = self._settings.dispatch_poll_interval_ms / 1000.0

        logger.info(
            "Dispatch loop running  poll_interval=%.0fms  threshold=%.0fm  "
            "max_batch=%d  drain_limit=%d",
            self._settings.dispatch_poll_interval_ms,
            self._settings.batch_distance_threshold_m,
            self._settings.max_batch_size,
            self._settings.dispatch_zone_drain_limit,
        )

        while not self._stop_event.is_set():
            try:
                zones: list[str] = await self._redis.get_active_zones()

                if zones:
                    # Dispatch all active zones concurrently
                    results = await asyncio.gather(
                        *(self._dispatch_zone(zone) for zone in zones),
                        return_exceptions=True,
                    )

                    for zone, res in zip(zones, results):
                        if isinstance(res, Exception):
                            logger.error(
                                "Zone %s dispatch failed: %s",
                                zone,
                                res,
                                exc_info=res,
                            )
                        elif res is not None and res.assignments:
                            logger.info(
                                "Zone %s dispatched  assignments=%d  "
                                "unmatched_batches=%d  unmatched_riders=%d  "
                                "elapsed_ms=%.1f",
                                zone,
                                len(res.assignments),
                                res.unmatched_batches,
                                res.unmatched_riders,
                                res.elapsed_ms,
                            )

            except Exception:
                logger.exception("Dispatch cycle error")

            # Wait before next poll (interruptible)
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=poll_s
                )
            except asyncio.TimeoutError:
                pass

        logger.info("Dispatch loop exited")

    # ── Per-Zone Dispatch ─────────────────────────────────────────────────

    async def _dispatch_zone(self, zone: str) -> Optional[DispatchResult]:
        """Run a single dispatch cycle for one zone.

        1. Drain pending orders from Redis.
        2. Build spatial batches.
        3. Fetch available riders in the zone.
        4. Offload matcher to ProcessPoolExecutor.
        5. Persist assignments to DB.

        Returns:
            ``DispatchResult`` or ``None`` if there was nothing to do.
        """
        t0: float = time.perf_counter()

        # ① Drain orders
        orders: list[OrderInQueue] = await self._redis.drain_zone_orders(
            zone, self._settings.dispatch_zone_drain_limit
        )
        if not orders:
            return None

        # ② Batch
        batches: list[DeliveryBatch] = build_batches(
            orders,
            self._settings.batch_distance_threshold_m,
            self._settings.max_batch_size,
            zone=zone,
        )

        # ③ Riders
        riders: list[RiderInZone] = await self._redis.get_zone_riders(zone)
        if not riders:
            # No riders available — re-enqueue orders so they aren't lost
            for order in orders:
                await self._redis.enqueue_order(zone, order)
            logger.debug(
                "Zone %s: no riders available, re-enqueued %d orders",
                zone,
                len(orders),
            )
            return None

        # ④ Offload matching to executor (CPU-heavy)
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()

        batches_data: list[dict[str, Any]] = [
            b.model_dump(mode="json") for b in batches
        ]
        riders_data: list[dict[str, Any]] = [
            r.model_dump(mode="json") for r in riders
        ]

        assignment_dicts: list[dict[str, Any]] = await loop.run_in_executor(
            self._executor,
            match_batches_to_riders,
            batches_data,
            riders_data,
        )

        # Reconstruct Assignment models
        assignments: list[Assignment] = [
            Assignment.model_validate(d) for d in assignment_dicts
        ]

        # ⑤ Persist to DB
        if assignments:
            await self._persist_assignments(assignments)

        elapsed_ms: float = (time.perf_counter() - t0) * 1000.0

        # ⑥ Record telemetry (non-blocking)
        if self._telemetry is not None:
            try:
                await self._telemetry.record_latency(zone, elapsed_ms)
                if assignments:
                    await self._telemetry.increment_assignments(
                        len(assignments)
                    )
            except Exception:
                logger.debug("Telemetry recording failed for zone %s", zone)

        return DispatchResult(
            cycle_id=uuid.uuid4(),
            zone=zone,
            assignments=assignments,
            unmatched_batches=len(batches) - len(assignments),
            unmatched_riders=len(riders) - len(assignments),
            elapsed_ms=elapsed_ms,
        )

    # ── DB Persistence ────────────────────────────────────────────────────

    async def _persist_assignments(
        self, assignments: list[Assignment]
    ) -> None:
        """Batch-persist assignments to PostgreSQL.

        For each assignment:
        - Update all orders in the batch: status → 'assigned'.
        - Mark the rider as 'busy'.
        - Remove the rider from the Redis zone index.
        """
        now: datetime = datetime.now(timezone.utc)

        async with self._db_pool.acquire() as conn:
            async with conn.transaction():
                for assignment in assignments:
                    rider_id: uuid.UUID = assignment.rider.id

                    # Assign each order in the batch
                    for order in assignment.batch.orders:
                        await conn.execute(
                            _ASSIGN_ORDER_SQL,
                            rider_id,
                            now,
                            order.id,
                        )

                    # Mark rider busy
                    await conn.execute(
                        _MARK_RIDER_BUSY_SQL,
                        now,
                        rider_id,
                    )

        # Remove assigned riders from Redis index (outside DB transaction)
        for assignment in assignments:
            zone: str = assignment.batch.zone
            await self._redis.remove_rider(zone, str(assignment.rider.id))

        logger.debug(
            "Persisted %d assignments (%d orders total)",
            len(assignments),
            sum(len(a.batch.orders) for a in assignments),
        )
