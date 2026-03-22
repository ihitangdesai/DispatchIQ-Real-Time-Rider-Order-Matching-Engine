"""DispatchIQ — Pydantic v2 request/response models.

Strict validation schemas for the ingestion API.
All models are fully typed for mypy --strict compliance.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator


# ── Enums ─────────────────────────────────────────────────────────────────────


class OrderPriority(str, Enum):
    """Priority level for dispatch ordering."""

    LOW = "low"
    NORMAL = "normal"
    HIGH = "high"
    URGENT = "urgent"


class OrderStatus(str, Enum):
    """Lifecycle status of an order."""

    PENDING = "pending"
    ASSIGNED = "assigned"
    PICKED_UP = "picked_up"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class RiderStatus(str, Enum):
    """Current availability status of a rider."""

    AVAILABLE = "available"
    BUSY = "busy"
    OFFLINE = "offline"


# ── Request Models ────────────────────────────────────────────────────────────


class OrderRequest(BaseModel):
    """Incoming order creation payload.

    Validates that all coordinate fields are within valid WGS-84 bounds.
    """

    customer_id: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Unique identifier of the customer placing the order.",
    )

    pickup_lat: float = Field(
        ...,
        ge=-90.0,
        le=90.0,
        description="Pickup latitude in decimal degrees.",
    )
    pickup_lon: float = Field(
        ...,
        ge=-180.0,
        le=180.0,
        description="Pickup longitude in decimal degrees.",
    )

    dropoff_lat: float = Field(
        ...,
        ge=-90.0,
        le=90.0,
        description="Dropoff latitude in decimal degrees.",
    )
    dropoff_lon: float = Field(
        ...,
        ge=-180.0,
        le=180.0,
        description="Dropoff longitude in decimal degrees.",
    )

    priority: OrderPriority = Field(
        default=OrderPriority.NORMAL,
        description="Dispatch priority for this order.",
    )

    model_config = {"json_schema_extra": {
        "examples": [
            {
                "customer_id": "cust_abc123",
                "pickup_lat": 51.5074,
                "pickup_lon": -0.1278,
                "dropoff_lat": 51.5155,
                "dropoff_lon": -0.1419,
                "priority": "normal",
            }
        ]
    }}


class RiderLocationUpdate(BaseModel):
    """Incoming rider telemetry payload.

    Sent at high frequency (~1 Hz) from the rider's mobile device.
    """

    rider_id: uuid.UUID = Field(
        ...,
        description="UUID of the rider sending the location update.",
    )

    latitude: float = Field(
        ...,
        ge=-90.0,
        le=90.0,
        description="Current latitude in decimal degrees.",
    )
    longitude: float = Field(
        ...,
        ge=-180.0,
        le=180.0,
        description="Current longitude in decimal degrees.",
    )

    heading: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=360.0,
        description="Travel heading in degrees (0 = North, clockwise).",
    )

    speed: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Ground speed in metres per second.",
    )

    timestamp: datetime = Field(
        ...,
        description="ISO-8601 timestamp from the rider's device.",
    )

    @field_validator("timestamp", mode="before")
    @classmethod
    def _parse_timestamp(cls, v: object) -> object:
        """Accept both ISO strings and datetime objects."""
        return v

    model_config = {"json_schema_extra": {
        "examples": [
            {
                "rider_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
                "latitude": 51.5074,
                "longitude": -0.1278,
                "heading": 90.0,
                "speed": 5.2,
                "timestamp": "2026-03-21T18:00:00Z",
            }
        ]
    }}


# ── Response Models ───────────────────────────────────────────────────────────


class OrderResponse(BaseModel):
    """Response after successful order creation."""

    id: uuid.UUID
    customer_id: str
    status: OrderStatus
    pickup_geohash: str
    dropoff_geohash: str
    priority: OrderPriority
    created_at: datetime


class RiderLocationResponse(BaseModel):
    """Response after successful rider location update."""

    rider_id: uuid.UUID
    current_geohash: str
    status: RiderStatus
    updated_at: datetime


class HealthResponse(BaseModel):
    """Health check response."""

    status: str
    version: str
    db_connected: bool


# ── Phase 2: Dispatch Domain Models ──────────────────────────────────────────


class OrderInQueue(BaseModel):
    """Lightweight order representation stored in Redis zone queues."""

    id: uuid.UUID
    customer_id: str
    pickup_lat: float
    pickup_lon: float
    dropoff_lat: float
    dropoff_lon: float
    pickup_geohash: str
    priority: OrderPriority
    created_at: datetime


class RiderInZone(BaseModel):
    """Rider snapshot stored in the Redis zone rider index."""

    id: uuid.UUID
    latitude: float
    longitude: float
    geohash: str


class DeliveryBatch(BaseModel):
    """A group of co-located orders to be assigned to a single rider."""

    batch_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    orders: list[OrderInQueue]
    centroid_lat: float
    centroid_lon: float
    zone: str  # geohash of the pickup zone


class Assignment(BaseModel):
    """A single batch → rider pairing produced by the matcher."""

    batch: DeliveryBatch
    rider: RiderInZone
    cost: float  # Haversine distance in metres


class DispatchResult(BaseModel):
    """Full result of one dispatch cycle across all zones."""

    cycle_id: uuid.UUID = Field(default_factory=uuid.uuid4)
    zone: str
    assignments: list[Assignment]
    unmatched_batches: int
    unmatched_riders: int
    elapsed_ms: float


# ── Phase 3: Telemetry Models ────────────────────────────────────────────────


class ZoneTelemetry(BaseModel):
    """Per-zone real-time telemetry snapshot."""

    zone: str
    queue_depth: int
    rider_count: int
    p95_latency_ms: float
    saturation_ratio: float  # queue_depth / max(1, rider_count)


class TelemetrySnapshot(BaseModel):
    """Full telemetry broadcast payload sent to WebSocket clients."""

    timestamp: datetime
    zones: list[ZoneTelemetry]
    total_pending_orders: int
    total_available_riders: int
    total_assignments_last_60s: int
