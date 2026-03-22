"""DispatchIQ — FastAPI application entrypoint.

Uses the modern ``lifespan`` context manager for startup/shutdown
lifecycle management of:
  - asyncpg connection pool
  - Redis state manager
  - ProcessPoolExecutor + DispatchWorker (Phase 2)
  - TelemetryCollector + WebSocketManager (Phase 3)
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from concurrent.futures import ProcessPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import close_pool, get_pool, init_pool
from app.models import HealthResponse
from app.redis_state import RedisStateManager
from app.routes import router as ingestion_router
from app.telemetry import TelemetryCollector
from app.worker import DispatchWorker
from app.ws_manager import WebSocketManager
from app.ws_routes import router as ws_router
from app.ws_routes import set_manager

# ── Logging ───────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S%z",
)

logger = logging.getLogger("dispatchiq")


# ── Lifespan ──────────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan: init all subsystems on startup, tear down on shutdown."""
    logger.info("Starting DispatchIQ…")

    # ① Database
    await init_pool()
    logger.info("asyncpg pool initialised")

    # ② Redis
    redis_state = RedisStateManager(
        url=settings.redis_url,
        max_connections=settings.redis_max_connections,
    )
    await redis_state.init_pool()
    app.state.redis_state = redis_state

    # ③ Telemetry collector
    telemetry = TelemetryCollector(redis_state)

    # ④ ProcessPoolExecutor
    executor = ProcessPoolExecutor(
        max_workers=settings.worker_executor_max_workers,
    )
    logger.info(
        "ProcessPoolExecutor ready  max_workers=%d",
        settings.worker_executor_max_workers,
    )

    # ⑤ Dispatch worker (with telemetry)
    worker = DispatchWorker(
        redis_state=redis_state,
        db_pool=get_pool(),
        executor=executor,
        settings=settings,
        telemetry=telemetry,
    )
    worker_task: asyncio.Task[None] = worker.start()

    # ⑥ WebSocket manager + broadcast loop
    ws_manager = WebSocketManager()
    set_manager(ws_manager)
    broadcast_task: asyncio.Task[None] = ws_manager.start_broadcast_loop(
        collector=telemetry,
        interval_ms=settings.telemetry_broadcast_interval_ms,
    )

    logger.info("DispatchIQ ready — all subsystems initialised (Phase 3)")

    yield

    # ── Shutdown ──────────────────────────────────────────────────────────
    logger.info("Shutting down DispatchIQ…")

    # Stop WebSocket broadcast
    ws_manager.stop()
    try:
        await asyncio.wait_for(broadcast_task, timeout=3.0)
    except asyncio.TimeoutError:
        broadcast_task.cancel()
    logger.info("Telemetry broadcast stopped")

    # Stop dispatch worker
    worker.stop()
    try:
        await asyncio.wait_for(worker_task, timeout=5.0)
    except asyncio.TimeoutError:
        logger.warning("Dispatch worker did not stop in time, cancelling")
        worker_task.cancel()

    # Shutdown executor
    executor.shutdown(wait=False)
    logger.info("ProcessPoolExecutor shut down")

    # Close Redis
    await redis_state.close()

    # Close DB
    await close_pool()

    logger.info("DispatchIQ shutdown complete")


# ── App Factory ───────────────────────────────────────────────────────────────

app = FastAPI(
    title="DispatchIQ",
    description=(
        "Real-Time Rider-Order Matching Engine — "
        "Phase 3: Telemetry & WebSocket Dashboard"
    ),
    version="0.3.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

# CORS — permissive for development; tighten for production
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount routes
app.include_router(ingestion_router)
app.include_router(ws_router)


# ── Health Check ──────────────────────────────────────────────────────────────


@app.get(
    "/health",
    response_model=HealthResponse,
    tags=["system"],
    summary="Health check",
)
async def health_check() -> HealthResponse:
    """Return application health status including DB connectivity."""
    db_ok: bool = False
    try:
        pool = get_pool()
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        db_ok = True
    except Exception:
        pass

    return HealthResponse(
        status="healthy" if db_ok else "degraded",
        version="0.3.0",
        db_connected=db_ok,
    )
