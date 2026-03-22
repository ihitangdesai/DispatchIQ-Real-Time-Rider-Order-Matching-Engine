"""DispatchIQ — High-performance geohash encoder.

Pure-Python implementation with zero external dependencies.
Encodes (latitude, longitude) → base-32 geohash string in O(1) per call.

Reference:  https://en.wikipedia.org/wiki/Geohash
"""

from __future__ import annotations

from typing import Final

# Base-32 alphabet used by the geohash standard
_BASE32: Final[str] = "0123456789bcdefghjkmnpqrstuvwxyz"

# Pre-computed lookup: character → 5-bit integer
_DECODE_MAP: Final[dict[str, int]] = {c: i for i, c in enumerate(_BASE32)}


def encode(
    latitude: float,
    longitude: float,
    precision: int = 7,
) -> str:
    """Encode a (lat, lon) pair into a geohash string.

    Args:
        latitude:  Decimal degrees, range [-90, 90].
        longitude: Decimal degrees, range [-180, 180].
        precision: Number of characters in the output hash.
                   Precision 6 ≈ 1.2 km × 0.6 km cell.
                   Precision 7 ≈ 153 m × 153 m cell.

    Returns:
        A geohash string of length ``precision``.

    Raises:
        ValueError: If coordinates are out of range or precision < 1.
    """
    if not (-90.0 <= latitude <= 90.0):
        raise ValueError(f"latitude must be in [-90, 90], got {latitude}")
    if not (-180.0 <= longitude <= 180.0):
        raise ValueError(f"longitude must be in [-180, 180], got {longitude}")
    if precision < 1:
        raise ValueError(f"precision must be >= 1, got {precision}")

    lat_range: list[float] = [-90.0, 90.0]
    lon_range: list[float] = [-180.0, 180.0]

    result: list[str] = []
    bits: int = 0
    bit_count: int = 0
    is_lon: bool = True  # longitude bit comes first in geohash encoding

    while len(result) < precision:
        if is_lon:
            mid = (lon_range[0] + lon_range[1]) / 2.0
            if longitude >= mid:
                bits = (bits << 1) | 1
                lon_range[0] = mid
            else:
                bits = bits << 1
                lon_range[1] = mid
        else:
            mid = (lat_range[0] + lat_range[1]) / 2.0
            if latitude >= mid:
                bits = (bits << 1) | 1
                lat_range[0] = mid
            else:
                bits = bits << 1
                lat_range[1] = mid

        is_lon = not is_lon
        bit_count += 1

        if bit_count == 5:
            result.append(_BASE32[bits])
            bits = 0
            bit_count = 0

    return "".join(result)


def decode(geohash: str) -> tuple[float, float]:
    """Decode a geohash string back to (latitude, longitude).

    Returns the center point of the geohash bounding box.

    Args:
        geohash: A valid geohash string.

    Returns:
        Tuple of (latitude, longitude) as floats.

    Raises:
        ValueError: If the geohash contains invalid characters.
    """
    lat_range: list[float] = [-90.0, 90.0]
    lon_range: list[float] = [-180.0, 180.0]
    is_lon: bool = True

    for char in geohash:
        val = _DECODE_MAP.get(char)
        if val is None:
            raise ValueError(f"Invalid geohash character: {char!r}")

        for i in range(4, -1, -1):
            bit = (val >> i) & 1
            if is_lon:
                mid = (lon_range[0] + lon_range[1]) / 2.0
                if bit:
                    lon_range[0] = mid
                else:
                    lon_range[1] = mid
            else:
                mid = (lat_range[0] + lat_range[1]) / 2.0
                if bit:
                    lat_range[0] = mid
                else:
                    lat_range[1] = mid
            is_lon = not is_lon

    latitude = (lat_range[0] + lat_range[1]) / 2.0
    longitude = (lon_range[0] + lon_range[1]) / 2.0
    return latitude, longitude


def neighbors(geohash: str) -> list[str]:
    """Return the 8 neighboring geohash cells (N, NE, E, SE, S, SW, W, NW).

    Useful for cross-boundary dispatch queries.

    Args:
        geohash: A valid geohash string.

    Returns:
        List of 8 geohash strings of the same precision.
    """
    lat, lon = decode(geohash)
    precision = len(geohash)

    # Approximate half-cell dimensions (degrees) for the given precision
    lat_err = 90.0
    lon_err = 180.0
    is_lon = True
    for _ in range(precision * 5):
        if is_lon:
            lon_err /= 2.0
        else:
            lat_err /= 2.0
        is_lon = not is_lon

    # Full cell size = 2 × half-cell error
    dlat = lat_err * 2.0
    dlon = lon_err * 2.0

    # Offset by full cell width / height in each direction
    offsets: list[tuple[float, float]] = [
        (dlat, 0.0),       # N
        (dlat, dlon),      # NE
        (0.0, dlon),       # E
        (-dlat, dlon),     # SE
        (-dlat, 0.0),      # S
        (-dlat, -dlon),    # SW
        (0.0, -dlon),      # W
        (dlat, -dlon),     # NW
    ]

    result: list[str] = []
    for dlat, dlon in offsets:
        nlat = max(-90.0, min(90.0, lat + dlat))
        nlon = max(-180.0, min(180.0, lon + dlon))
        result.append(encode(nlat, nlon, precision))
    return result
