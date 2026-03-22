"""DispatchIQ — FastAPI ingestion routes.

Fully async, non-blocking endpoints for order creation and rider
location telemetry.  Geohash is computed on-the-fly before persistence.
After DB writes, orders and rider positions are pushed into Redis for
the Phase 2 dispatch worker.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Request, status

from app.config import settings
from app.database import get_pool
from app.geohash import encode as geohash_encode
from app.models import (
    OrderInQueue,
    OrderRequest,
    OrderResponse,
    OrderStatus,
    RiderInZone,
    RiderLocationResponse,
    RiderLocationUpdate,
    RiderStatus,
)
from app.redis_state import RedisStateManager

logger = logging.getLogger("dispatchiq.routes")

router = APIRouter(prefix="/api/v1", tags=["ingestion"])

# ── SQL Statements ────────────────────────────────────────────────────────────

_INSERT_ORDER: str = """
    INSERT INTO orders (
        id, customer_id, status, priority,
        pickup_location, pickup_geohash,
        dropoff_location, dropoff_geohash,
        created_at, updated_at
    )
    VALUES (
        $1, $2, $3, $4,
        ST_SetSRID(ST_MakePoint($5, $6), 4326), $7,
        ST_SetSRID(ST_MakePoint($8, $9), 4326), $10,
        $11, $11
    )
    RETURNING id, customer_id, status, priority, pickup_geohash,
              dropoff_geohash, created_at
"""

_UPSERT_RIDER_LOCATION: str = """
    INSERT INTO riders (id, name, status, current_location, current_geohash,
                        heading_deg, speed_mps, last_seen_at, created_at, updated_at)
    VALUES (
        $1, $2, $3,
        ST_SetSRID(ST_MakePoint($4, $5), 4326), $6,
        $7, $8, $9, $9, $9
    )
    ON CONFLICT (id) DO UPDATE SET
        current_location = ST_SetSRID(ST_MakePoint($4, $5), 4326),
        current_geohash  = $6,
        heading_deg      = COALESCE($7, riders.heading_deg),
        speed_mps        = COALESCE($8, riders.speed_mps),
        last_seen_at     = $9,
        updated_at       = $9
    RETURNING id, current_geohash, status, updated_at
"""


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.post(
    "/orders",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new delivery order",
    description=(
        "Validates the order payload, computes geohash zones for pickup and "
        "dropoff locations, and persists the order for dispatch processing."
    ),
)
async def create_order(payload: OrderRequest, request: Request) -> OrderResponse:
    """Ingest a new order into the dispatch system.

    The pickup and dropoff geohashes are computed on-the-fly using the
    configured precision level before the row is inserted.
    """
    precision: int = settings.geohash_precision

    # Compute geohash zones for spatial partitioning
    pickup_geohash: str = geohash_encode(
        payload.pickup_lat, payload.pickup_lon, precision
    )
    dropoff_geohash: str = geohash_encode(
        payload.dropoff_lat, payload.dropoff_lon, precision
    )

    order_id: uuid.UUID = uuid.uuid4()
    now: datetime = datetime.now(timezone.utc)

    pool = get_pool()

    try:
        row = await pool.fetchrow(
            _INSERT_ORDER,
            order_id,
            payload.customer_id,
            OrderStatus.PENDING.value,
            payload.priority.value,
            payload.pickup_lon,   # ST_MakePoint(lon, lat)
            payload.pickup_lat,
            pickup_geohash,
            payload.dropoff_lon,
            payload.dropoff_lat,
            dropoff_geohash,
            now,
        )
    except Exception as exc:
        logger.exception("Failed to insert order: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to create order.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Order insert returned no data.",
        )

    # ── Phase 2: push to Redis zone queue (fire-and-forget) ────────────
    redis_state: RedisStateManager | None = getattr(
        request.app.state, "redis_state", None
    )
    if redis_state is not None:
        order_in_queue = OrderInQueue(
            id=order_id,
            customer_id=payload.customer_id,
            pickup_lat=payload.pickup_lat,
            pickup_lon=payload.pickup_lon,
            dropoff_lat=payload.dropoff_lat,
            dropoff_lon=payload.dropoff_lon,
            pickup_geohash=pickup_geohash,
            priority=payload.priority,
            created_at=now,
        )
        try:
            await redis_state.enqueue_order(pickup_geohash, order_in_queue)
        except Exception:
            logger.warning("Redis enqueue failed for order %s", order_id)

    return OrderResponse(
        id=row["id"],
        customer_id=row["customer_id"],
        status=OrderStatus(row["status"]),
        pickup_geohash=row["pickup_geohash"],
        dropoff_geohash=row["dropoff_geohash"],
        priority=payload.priority,
        created_at=row["created_at"],
    )


@router.post(
    "/riders/location",
    response_model=RiderLocationResponse,
    status_code=status.HTTP_200_OK,
    summary="Update a rider's current location",
    description=(
        "Accepts high-frequency rider telemetry, computes the geohash zone, "
        "and upserts the rider's location record for dispatch matching."
    ),
)
async def update_rider_location(
    payload: RiderLocationUpdate,
    request: Request,
) -> RiderLocationResponse:
    """Ingest a rider location update.

    Uses INSERT ... ON CONFLICT for idempotent upserts.  The geohash
    is computed on-the-fly before persistence.
    """
    precision: int = settings.geohash_precision

    current_geohash: str = geohash_encode(
        payload.latitude, payload.longitude, precision
    )

    pool = get_pool()

    try:
        row = await pool.fetchrow(
            _UPSERT_RIDER_LOCATION,
            payload.rider_id,
            f"Rider-{str(payload.rider_id)[:8]}",  # placeholder name
            RiderStatus.AVAILABLE.value,
            payload.longitude,  # ST_MakePoint(lon, lat)
            payload.latitude,
            current_geohash,
            payload.heading,
            payload.speed,
            payload.timestamp,
        )
    except Exception as exc:
        logger.exception("Failed to upsert rider location: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update rider location.",
        ) from exc

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Rider upsert returned no data.",
        )

    # ── Phase 2: register rider in Redis zone index ───────────────────
    redis_state: RedisStateManager | None = getattr(
        request.app.state, "redis_state", None
    )
    if redis_state is not None:
        rider_in_zone = RiderInZone(
            id=payload.rider_id,
            latitude=payload.latitude,
            longitude=payload.longitude,
            geohash=current_geohash,
        )
        try:
            await redis_state.register_rider(current_geohash, rider_in_zone)
        except Exception:
            logger.warning(
                "Redis register_rider failed for %s", payload.rider_id
            )

    return RiderLocationResponse(
        rider_id=row["id"],
        current_geohash=row["current_geohash"],
        status=RiderStatus(row["status"]),
        updated_at=row["updated_at"],
    )
