"""DispatchIQ — Hungarian algorithm matcher for batch → rider assignment.

Builds a Haversine-based cost matrix and solves the optimal bipartite
matching using ``scipy.optimize.linear_sum_assignment``.

All public functions are **pure, synchronous, and pickle-safe** so they
can be dispatched to a ``ProcessPoolExecutor`` without issue.
Fully typed for mypy --strict compliance.
"""

from __future__ import annotations

import math
from typing import Any, Final

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import linear_sum_assignment

# ── Constants ─────────────────────────────────────────────────────────────────

_EARTH_RADIUS_M: Final[float] = 6_371_000.0
_SENTINEL_COST: Final[float] = 1.0e9  # prohibitively large cost for padding


# ── Vectorised Haversine ──────────────────────────────────────────────────────


def _haversine_matrix(
    lats_a: NDArray[np.float64],
    lons_a: NDArray[np.float64],
    lats_b: NDArray[np.float64],
    lons_b: NDArray[np.float64],
) -> NDArray[np.float64]:
    """Compute an N×M Haversine distance matrix (metres).

    Each element ``[i, j]`` is the great-circle distance between
    point-set A's *i*-th entry and point-set B's *j*-th entry.

    Broadcasting is used so no explicit Python loop is required.

    Args:
        lats_a: (N,) latitudes  for set A (degrees).
        lons_a: (N,) longitudes for set A (degrees).
        lats_b: (M,) latitudes  for set B (degrees).
        lons_b: (M,) longitudes for set B (degrees).

    Returns:
        (N, M) distance matrix in metres.
    """
    # Convert to radians and reshape for broadcasting
    rlat_a: NDArray[np.float64] = np.radians(lats_a)[:, np.newaxis]
    rlon_a: NDArray[np.float64] = np.radians(lons_a)[:, np.newaxis]
    rlat_b: NDArray[np.float64] = np.radians(lats_b)[np.newaxis, :]
    rlon_b: NDArray[np.float64] = np.radians(lons_b)[np.newaxis, :]

    dlat: NDArray[np.float64] = rlat_b - rlat_a
    dlon: NDArray[np.float64] = rlon_b - rlon_a

    a: NDArray[np.float64] = (
        np.sin(dlat / 2.0) ** 2
        + np.cos(rlat_a) * np.cos(rlat_b) * np.sin(dlon / 2.0) ** 2
    )
    c: NDArray[np.float64] = 2.0 * np.arctan2(np.sqrt(a), np.sqrt(1.0 - a))

    return _EARTH_RADIUS_M * c  # type: ignore[return-value]


# ── Cost Matrix Builder ───────────────────────────────────────────────────────


def build_cost_matrix(
    batch_centroids: list[tuple[float, float]],
    rider_positions: list[tuple[float, float]],
) -> NDArray[np.float64]:
    """Build an N×M Haversine cost matrix (batches × riders).

    Args:
        batch_centroids: List of ``(lat, lon)`` for each delivery batch.
        rider_positions: List of ``(lat, lon)`` for each available rider.

    Returns:
        (N, M) numpy array of distances in metres.
    """
    b_lats: NDArray[np.float64] = np.array(
        [c[0] for c in batch_centroids], dtype=np.float64
    )
    b_lons: NDArray[np.float64] = np.array(
        [c[1] for c in batch_centroids], dtype=np.float64
    )
    r_lats: NDArray[np.float64] = np.array(
        [p[0] for p in rider_positions], dtype=np.float64
    )
    r_lons: NDArray[np.float64] = np.array(
        [p[1] for p in rider_positions], dtype=np.float64
    )

    return _haversine_matrix(b_lats, b_lons, r_lats, r_lons)


# ── Solver ────────────────────────────────────────────────────────────────────


def solve_assignment(
    cost_matrix: NDArray[np.float64],
) -> list[tuple[int, int]]:
    """Solve the linear sum assignment problem (Hungarian algorithm).

    Handles rectangular matrices by padding the smaller dimension with
    ``_SENTINEL_COST`` rows/columns so the solver receives a square
    matrix.  Padded pairings are filtered out of the result.

    Args:
        cost_matrix: (N, M) cost array.  N = batches, M = riders.

    Returns:
        List of ``(batch_index, rider_index)`` optimal pairings.
        Only real (non-padded) pairings are returned.
    """
    n_rows, n_cols = cost_matrix.shape
    size: int = max(n_rows, n_cols)

    if n_rows == n_cols:
        padded: NDArray[np.float64] = cost_matrix
    else:
        padded = np.full((size, size), _SENTINEL_COST, dtype=np.float64)
        padded[:n_rows, :n_cols] = cost_matrix

    row_ind: NDArray[np.intp]
    col_ind: NDArray[np.intp]
    row_ind, col_ind = linear_sum_assignment(padded)

    # Filter out padding artefacts
    pairs: list[tuple[int, int]] = [
        (int(r), int(c))
        for r, c in zip(row_ind, col_ind)
        if r < n_rows and c < n_cols
    ]

    return pairs


# ── Top-Level Matcher (ProcessPoolExecutor entry-point) ───────────────────────


def match_batches_to_riders(
    batches_data: list[dict[str, Any]],
    riders_data: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Match delivery batches to riders — CPU-heavy, pickle-safe.

    This is the function invoked by ``loop.run_in_executor()`` inside
    a ``ProcessPoolExecutor``.  It accepts and returns plain dicts
    (Pydantic models are rebuilt internally) to avoid pickling issues.

    Algorithm:
        1. Deserialise inputs → Pydantic models.
        2. Build N×M Haversine cost matrix.
        3. Solve optimal assignment via the Hungarian method.
        4. Serialise ``Assignment`` results → dicts.

    Args:
        batches_data: List of serialised ``DeliveryBatch`` dicts.
        riders_data:  List of serialised ``RiderInZone`` dicts.

    Returns:
        List of serialised ``Assignment`` dicts.
    """
    from app.models import Assignment, DeliveryBatch, RiderInZone

    if not batches_data or not riders_data:
        return []

    # Reconstruct models
    batches: list[DeliveryBatch] = [
        DeliveryBatch.model_validate(d) for d in batches_data
    ]
    riders: list[RiderInZone] = [
        RiderInZone.model_validate(d) for d in riders_data
    ]

    # Build cost matrix
    centroids: list[tuple[float, float]] = [
        (b.centroid_lat, b.centroid_lon) for b in batches
    ]
    positions: list[tuple[float, float]] = [
        (r.latitude, r.longitude) for r in riders
    ]
    cost: NDArray[np.float64] = build_cost_matrix(centroids, positions)

    # Solve
    pairs: list[tuple[int, int]] = solve_assignment(cost)

    # Build assignments
    assignments: list[dict[str, Any]] = []
    for batch_idx, rider_idx in pairs:
        assignment = Assignment(
            batch=batches[batch_idx],
            rider=riders[rider_idx],
            cost=float(cost[batch_idx, rider_idx]),
        )
        assignments.append(assignment.model_dump())

    return assignments
