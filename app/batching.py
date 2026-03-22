"""DispatchIQ — Adaptive spatial batching for co-located orders.

Groups nearby orders into *delivery batches* using a greedy
nearest-neighbour clustering strategy.  Each batch is assigned to a
single rider, reducing total travel distance.

All functions are pure, synchronous, and safe for use inside a
``ProcessPoolExecutor``.  Fully typed for mypy --strict compliance.
"""

from __future__ import annotations

import math
import uuid
from typing import Final

from app.models import DeliveryBatch, OrderInQueue

# ── Constants ─────────────────────────────────────────────────────────────────

_EARTH_RADIUS_M: Final[float] = 6_371_000.0  # mean radius in metres


# ── Haversine ─────────────────────────────────────────────────────────────────


def haversine(
    lat1: float,
    lon1: float,
    lat2: float,
    lon2: float,
) -> float:
    """Compute the great-circle distance between two points on Earth.

    Uses the Haversine formula for numerical stability at short distances.

    Args:
        lat1: Latitude of point A (decimal degrees).
        lon1: Longitude of point A (decimal degrees).
        lat2: Latitude of point B (decimal degrees).
        lon2: Longitude of point B (decimal degrees).

    Returns:
        Distance in **metres**.
    """
    rlat1: float = math.radians(lat1)
    rlat2: float = math.radians(lat2)
    dlat: float = math.radians(lat2 - lat1)
    dlon: float = math.radians(lon2 - lon1)

    a: float = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(rlat1) * math.cos(rlat2) * math.sin(dlon / 2.0) ** 2
    )
    c: float = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))

    return _EARTH_RADIUS_M * c


# ── Adaptive Batching ─────────────────────────────────────────────────────────


def build_batches(
    orders: list[OrderInQueue],
    threshold_m: float,
    max_size: int,
    zone: str = "",
) -> list[DeliveryBatch]:
    """Group co-located orders into delivery batches.

    Algorithm — *greedy nearest-neighbour clustering*:
        1. Pick the first un-assigned order as the batch seed.
        2. Iterate remaining un-assigned orders; pull any within
           ``threshold_m`` of the seed until ``max_size`` is reached.
        3. Compute the batch centroid from member pickup locations.
        4. Repeat until every order has been placed.

    The approach is O(N²) worst-case, which is fine for the per-zone
    order counts we expect (typically < 100).

    Args:
        orders:      Un-assigned orders in the zone.
        threshold_m: Maximum Haversine distance (metres) between
                     the seed and a candidate for inclusion.
        max_size:    Hard cap on orders per batch.
        zone:        Geohash of the pickup zone (for metadata).

    Returns:
        List of ``DeliveryBatch`` objects.
    """
    if not orders:
        return []

    assigned: list[bool] = [False] * len(orders)
    batches: list[DeliveryBatch] = []

    for seed_idx in range(len(orders)):
        if assigned[seed_idx]:
            continue

        # Start new batch with the seed order
        seed: OrderInQueue = orders[seed_idx]
        members: list[OrderInQueue] = [seed]
        assigned[seed_idx] = True

        # Greedily absorb nearby orders
        for cand_idx in range(seed_idx + 1, len(orders)):
            if assigned[cand_idx]:
                continue
            if len(members) >= max_size:
                break

            candidate: OrderInQueue = orders[cand_idx]
            dist: float = haversine(
                seed.pickup_lat,
                seed.pickup_lon,
                candidate.pickup_lat,
                candidate.pickup_lon,
            )

            if dist <= threshold_m:
                members.append(candidate)
                assigned[cand_idx] = True

        # Compute centroid of member pickup locations
        centroid_lat: float = sum(o.pickup_lat for o in members) / len(members)
        centroid_lon: float = sum(o.pickup_lon for o in members) / len(members)

        batches.append(
            DeliveryBatch(
                batch_id=uuid.uuid4(),
                orders=members,
                centroid_lat=centroid_lat,
                centroid_lon=centroid_lon,
                zone=zone,
            )
        )

    return batches
