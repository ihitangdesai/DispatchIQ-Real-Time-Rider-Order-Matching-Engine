"""Unit tests for app.geohash module."""

from __future__ import annotations

import pytest

from app.geohash import decode, encode, neighbors


class TestEncode:
    """Test geohash encoding accuracy."""

    def test_san_francisco(self) -> None:
        """Known geohash for San Francisco (37.7749, -122.4194)."""
        result = encode(37.7749, -122.4194, precision=7)
        assert len(result) == 7
        # SF should start with '9q8y'
        assert result.startswith("9q8y"), f"Expected prefix '9q8y', got {result!r}"

    def test_london(self) -> None:
        """Known geohash for London (51.5074, -0.1278)."""
        result = encode(51.5074, -0.1278, precision=7)
        assert len(result) == 7
        # London should start with 'gcpvj'
        assert result.startswith("gcpvj"), f"Expected prefix 'gcpvj', got {result!r}"

    def test_precision_6(self) -> None:
        """Encoding with precision 6 returns 6-char string."""
        result = encode(0.0, 0.0, precision=6)
        assert len(result) == 6
        assert result == "s00000"

    def test_precision_1(self) -> None:
        """Minimum precision."""
        result = encode(45.0, 90.0, precision=1)
        assert len(result) == 1

    def test_equator_prime_meridian(self) -> None:
        """(0, 0) should produce geohash starting with 's000'."""
        result = encode(0.0, 0.0, precision=7)
        assert result.startswith("s0000"), f"Got {result!r}"

    def test_negative_coords(self) -> None:
        """Negative coordinates (southern / western hemispheres)."""
        result = encode(-33.8688, 151.2093, precision=7)  # Sydney
        assert len(result) == 7
        assert result.startswith("r3gx"), f"Expected prefix 'r3gx', got {result!r}"


class TestDecode:
    """Test geohash decoding (round-trip accuracy)."""

    @pytest.mark.parametrize(
        "lat,lon,precision",
        [
            (37.7749, -122.4194, 7),
            (51.5074, -0.1278, 7),
            (0.0, 0.0, 6),
            (-33.8688, 151.2093, 7),
            (35.6762, 139.6503, 7),   # Tokyo
        ],
    )
    def test_roundtrip(self, lat: float, lon: float, precision: int) -> None:
        """Encoding then decoding should return a value close to original."""
        ghash = encode(lat, lon, precision)
        decoded_lat, decoded_lon = decode(ghash)

        # At precision 7, cell ≈ 153m, so tolerance ~0.002°
        assert abs(decoded_lat - lat) < 0.01, (
            f"Latitude mismatch: {decoded_lat} vs {lat}"
        )
        assert abs(decoded_lon - lon) < 0.01, (
            f"Longitude mismatch: {decoded_lon} vs {lon}"
        )


class TestValidation:
    """Test input validation."""

    def test_lat_out_of_range(self) -> None:
        with pytest.raises(ValueError, match="latitude"):
            encode(91.0, 0.0)

    def test_lon_out_of_range(self) -> None:
        with pytest.raises(ValueError, match="longitude"):
            encode(0.0, 181.0)

    def test_precision_zero(self) -> None:
        with pytest.raises(ValueError, match="precision"):
            encode(0.0, 0.0, precision=0)


class TestNeighbors:
    """Test neighbor calculation."""

    def test_returns_eight_neighbors(self) -> None:
        ghash = encode(51.5074, -0.1278, precision=6)
        nbrs = neighbors(ghash)
        assert len(nbrs) == 8
        assert all(len(n) == 6 for n in nbrs)

    def test_neighbors_are_distinct(self) -> None:
        ghash = encode(37.7749, -122.4194, precision=6)
        nbrs = neighbors(ghash)
        assert len(set(nbrs)) == 8  # all unique


class TestPydanticModels:
    """Test Pydantic model validation."""

    def test_order_request_valid(self) -> None:
        from app.models import OrderRequest

        order = OrderRequest(
            customer_id="cust_123",
            pickup_lat=51.5074,
            pickup_lon=-0.1278,
            dropoff_lat=51.5155,
            dropoff_lon=-0.1419,
        )
        assert order.customer_id == "cust_123"
        assert order.priority.value == "normal"

    def test_order_request_invalid_lat(self) -> None:
        from app.models import OrderRequest

        with pytest.raises(Exception):
            OrderRequest(
                customer_id="cust_123",
                pickup_lat=200.0,  # invalid
                pickup_lon=0.0,
                dropoff_lat=0.0,
                dropoff_lon=0.0,
            )

    def test_rider_location_valid(self) -> None:
        from app.models import RiderLocationUpdate

        update = RiderLocationUpdate(
            rider_id="f47ac10b-58cc-4372-a567-0e02b2c3d479",
            latitude=51.5074,
            longitude=-0.1278,
            timestamp="2026-03-21T18:00:00Z",
        )
        assert update.latitude == 51.5074

    def test_rider_location_invalid_heading(self) -> None:
        from app.models import RiderLocationUpdate

        with pytest.raises(Exception):
            RiderLocationUpdate(
                rider_id="f47ac10b-58cc-4372-a567-0e02b2c3d479",
                latitude=51.5074,
                longitude=-0.1278,
                heading=400.0,  # invalid: > 360
                timestamp="2026-03-21T18:00:00Z",
            )
