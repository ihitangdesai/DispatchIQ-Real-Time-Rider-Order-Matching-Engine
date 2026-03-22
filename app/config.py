"""DispatchIQ — Application configuration via environment variables."""

from __future__ import annotations

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment / .env file."""

    # ── Database ──────────────────────────────────────────────────────────
    database_url: str = "postgresql://dispatch:dispatch@localhost:5432/dispatchiq"
    db_pool_min_size: int = 10
    db_pool_max_size: int = 20
    db_pool_max_queries: int = 50000
    db_pool_max_inactive_connection_lifetime: float = 300.0

    # ── Geohash ───────────────────────────────────────────────────────────
    geohash_precision: int = 7  # characters (precision 7 ≈ 153m × 153m cell)

    # ── Redis ─────────────────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    redis_max_connections: int = 50

    # ── Dispatch Worker ───────────────────────────────────────────────────
    dispatch_poll_interval_ms: int = 50       # zone polling cadence
    batch_distance_threshold_m: float = 800.0  # max intra-batch radius (metres)
    max_batch_size: int = 5                    # orders per delivery batch
    worker_executor_max_workers: int = 4       # ProcessPoolExecutor concurrency
    dispatch_zone_drain_limit: int = 50        # max orders drained per zone per cycle

    # ── Telemetry ─────────────────────────────────────────────────────────
    telemetry_broadcast_interval_ms: int = 500  # WebSocket push cadence

    # ── Server ────────────────────────────────────────────────────────────
    host: str = "0.0.0.0"
    port: int = 8000
    debug: bool = False

    model_config = {
        "env_prefix": "DISPATCH_",
        "env_file": ".env",
        "env_file_encoding": "utf-8",
    }


# Singleton instance — imported by other modules
settings = Settings()
