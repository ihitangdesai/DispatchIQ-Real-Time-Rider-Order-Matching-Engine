"""Unit tests for app.matcher module — Hungarian algorithm matching."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pytest

from app.matcher import build_cost_matrix, match_batches_to_riders, solve_assignment
from app.models import (
    DeliveryBatch,
    OrderInQueue,
    OrderPriority,
    RiderInZone,
)


# ── Helpers ───────────────────────────────────────────────────────────────────


def _make_batch(lat: float, lon: float) -> DeliveryBatch:
    """Factory for test batch instances."""
    order = OrderInQueue(
        id=uuid.uuid4(),
        customer_id="test",
        pickup_lat=lat,
        pickup_lon=lon,
        dropoff_lat=lat + 0.01,
        dropoff_lon=lon + 0.01,
        pickup_geohash="test",
        priority=OrderPriority.NORMAL,
        created_at=datetime.now(timezone.utc),
    )
    return DeliveryBatch(
        batch_id=uuid.uuid4(),
        orders=[order],
        centroid_lat=lat,
        centroid_lon=lon,
        zone="test",
    )


def _make_rider(lat: float, lon: float) -> RiderInZone:
    """Factory for test rider instances."""
    return RiderInZone(
        id=uuid.uuid4(),
        latitude=lat,
        longitude=lon,
        geohash="test",
    )


# ── Cost Matrix Tests ────────────────────────────────────────────────────────


class TestBuildCostMatrix:
    """Verify the vectorised Haversine cost matrix builder."""

    def test_shape(self) -> None:
        """Matrix should be N batches × M riders."""
        centroids = [(51.5, -0.1), (51.6, -0.2)]
        riders = [(51.5, -0.1), (51.55, -0.15), (51.6, -0.2)]
        matrix = build_cost_matrix(centroids, riders)
        assert matrix.shape == (2, 3)

    def test_diagonal_zero(self) -> None:
        """When batch centroid == rider position, distance ≈ 0."""
        centroids = [(51.5, -0.1), (51.6, -0.2)]
        riders = [(51.5, -0.1), (51.6, -0.2)]
        matrix = build_cost_matrix(centroids, riders)
        assert matrix[0, 0] == pytest.approx(0.0, abs=1.0)
        assert matrix[1, 1] == pytest.approx(0.0, abs=1.0)

    def test_symmetric(self) -> None:
        """d(A,B) should equal d(B,A)."""
        centroids = [(51.5, -0.1)]
        riders = [(51.6, -0.2)]
        m1 = build_cost_matrix(centroids, riders)
        m2 = build_cost_matrix(riders, centroids)
        assert m1[0, 0] == pytest.approx(m2[0, 0], rel=1e-9)


# ── Solver Tests ──────────────────────────────────────────────────────────────


class TestSolveAssignment:
    """Verify the Hungarian solver wrapper."""

    def test_square_matrix(self) -> None:
        """3×3 known optimal: assign along the diagonal (cost = 0)."""
        cost = np.array(
            [
                [0.0, 100.0, 200.0],
                [100.0, 0.0, 100.0],
                [200.0, 100.0, 0.0],
            ]
        )
        pairs = solve_assignment(cost)
        assert len(pairs) == 3
        # Optimal is diagonal: (0,0), (1,1), (2,2)
        pair_set = set(pairs)
        assert pair_set == {(0, 0), (1, 1), (2, 2)}

    def test_more_batches_than_riders(self) -> None:
        """3 batches, 2 riders → only 2 pairings."""
        cost = np.array(
            [
                [10.0, 50.0],
                [50.0, 10.0],
                [30.0, 30.0],
            ]
        )
        pairs = solve_assignment(cost)
        assert len(pairs) == 2
        # All batch indices should be < 3, rider indices < 2
        for b, r in pairs:
            assert 0 <= b < 3
            assert 0 <= r < 2

    def test_more_riders_than_batches(self) -> None:
        """2 batches, 3 riders → only 2 pairings."""
        cost = np.array(
            [
                [10.0, 50.0, 30.0],
                [50.0, 10.0, 30.0],
            ]
        )
        pairs = solve_assignment(cost)
        assert len(pairs) == 2

    def test_optimal_total_cost(self) -> None:
        """Known 3×3 matrix with non-trivial optimum."""
        cost = np.array(
            [
                [25.0, 40.0, 35.0],
                [40.0, 60.0, 35.0],
                [20.0, 40.0, 25.0],
            ]
        )
        pairs = solve_assignment(cost)
        total = sum(cost[r, c] for r, c in pairs)
        # Optimal: (0,1)=40 + (1,2)=35 + (2,0)=20 = 95
        assert total == pytest.approx(95.0)


# ── End-to-End Matcher Tests ─────────────────────────────────────────────────


class TestMatchBatchesToRiders:
    """Verify the top-level pickle-safe matcher function."""

    def test_empty_inputs(self) -> None:
        """Empty batches or riders → no assignments."""
        assert match_batches_to_riders([], []) == []
        assert match_batches_to_riders([], [{"id": "x"}]) == []
        assert match_batches_to_riders([{"batch_id": "x"}], []) == []

    def test_one_to_one(self) -> None:
        """Single batch + single rider → one assignment."""
        batch = _make_batch(51.5, -0.1)
        rider = _make_rider(51.5, -0.1)

        result: list[dict[str, Any]] = match_batches_to_riders(
            [batch.model_dump(mode="json")],
            [rider.model_dump(mode="json")],
        )
        assert len(result) == 1
        assert str(result[0]["rider"]["id"]) == str(rider.id)

    def test_optimal_pairing(self) -> None:
        """Two batches + two riders: each should match the nearest rider."""
        b1 = _make_batch(51.500, -0.100)  # Near rider r1
        b2 = _make_batch(51.600, -0.200)  # Near rider r2

        r1 = _make_rider(51.501, -0.101)
        r2 = _make_rider(51.601, -0.201)

        result: list[dict[str, Any]] = match_batches_to_riders(
            [b.model_dump(mode="json") for b in [b1, b2]],
            [r.model_dump(mode="json") for r in [r1, r2]],
        )
        assert len(result) == 2

        # Build a lookup for verification (use str() for UUID keys)
        assignment_map: dict[str, str] = {
            str(a["batch"]["batch_id"]): str(a["rider"]["id"]) for a in result
        }

        assert assignment_map[str(b1.batch_id)] == str(r1.id)
        assert assignment_map[str(b2.batch_id)] == str(r2.id)
