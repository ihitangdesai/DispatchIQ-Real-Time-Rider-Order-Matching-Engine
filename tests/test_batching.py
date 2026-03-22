"""Unit tests for app.batching module — adaptive spatial clustering."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from app.batching import build_batches, haversine
from app.models import DeliveryBatch, OrderInQueue, OrderPriority


# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_order(
    lat: float,
    lon: float,
    *,
    order_id: uuid.UUID | None = None,
) -> OrderInQueue:
    """Factory for test order instances."""
    return OrderInQueue(
        id=order_id or uuid.uuid4(),
        customer_id="test_cust",
        pickup_lat=lat,
        pickup_lon=lon,
        dropoff_lat=lat + 0.01,
        dropoff_lon=lon + 0.01,
        pickup_geohash="gcpvj0d",
        priority=OrderPriority.NORMAL,
        created_at=datetime.now(timezone.utc),
    )


# ── Haversine Tests ───────────────────────────────────────────────────────────


class TestHaversine:
    """Verify the Haversine distance function."""

    def test_zero_distance(self) -> None:
        """Same point → 0 metres."""
        assert haversine(51.5, -0.1, 51.5, -0.1) == pytest.approx(0.0)

    def test_known_distance(self) -> None:
        """London King's Cross to London Bridge ≈ 3.2 km."""
        dist: float = haversine(51.5308, -0.1238, 51.5055, -0.0862)
        assert 2_800 < dist < 4_000, f"Expected ~3.5 km, got {dist:.0f} m"

    def test_antipodal(self) -> None:
        """Diametrically opposite points → ~20,000 km half-circumference."""
        dist: float = haversine(0.0, 0.0, 0.0, 180.0)
        assert 20_000_000 < dist < 20_100_000


# ── Batching Tests ────────────────────────────────────────────────────────────


class TestBuildBatches:
    """Verify the greedy nearest-neighbour batching algorithm."""

    def test_empty_input(self) -> None:
        """No orders → no batches."""
        assert build_batches([], 500.0, 5) == []

    def test_single_order(self) -> None:
        """One order → one batch with a single member."""
        order = _make_order(51.50, -0.12)
        batches: list[DeliveryBatch] = build_batches(
            [order], 500.0, 5, zone="gcpvj0d"
        )
        assert len(batches) == 1
        assert len(batches[0].orders) == 1
        assert batches[0].zone == "gcpvj0d"

    def test_all_within_threshold(self) -> None:
        """All orders close together → single batch (within max_size)."""
        orders = [
            _make_order(51.500, -0.120),
            _make_order(51.501, -0.121),
            _make_order(51.502, -0.119),
        ]
        batches = build_batches(orders, 1_000.0, 10)
        assert len(batches) == 1
        assert len(batches[0].orders) == 3

    def test_distant_orders_split(self) -> None:
        """Orders far apart → separate batches."""
        orders = [
            _make_order(51.50, -0.12),   # London
            _make_order(48.85, 2.35),    # Paris
        ]
        batches = build_batches(orders, 500.0, 5)
        assert len(batches) == 2

    def test_max_size_respected(self) -> None:
        """Batch should not exceed max_size even if all orders are close."""
        orders = [_make_order(51.500 + i * 0.0001, -0.120) for i in range(10)]
        batches = build_batches(orders, 5_000.0, 3)
        for batch in batches:
            assert len(batch.orders) <= 3

    def test_centroid_calculation(self) -> None:
        """Centroid should be the average of member pickup locations."""
        orders = [
            _make_order(10.0, 20.0),
            _make_order(30.0, 40.0),
        ]
        batches = build_batches(orders, 10_000_000.0, 10)
        assert len(batches) == 1
        assert batches[0].centroid_lat == pytest.approx(20.0)
        assert batches[0].centroid_lon == pytest.approx(30.0)

    def test_all_orders_assigned(self) -> None:
        """Every input order must appear in exactly one batch."""
        orders = [_make_order(51.50 + i * 0.01, -0.12) for i in range(7)]
        batches = build_batches(orders, 800.0, 3)
        all_ids = {o.id for batch in batches for o in batch.orders}
        assert all_ids == {o.id for o in orders}
