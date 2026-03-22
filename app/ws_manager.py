"""DispatchIQ — WebSocket connection manager for telemetry broadcast.

Manages a registry of connected WebSocket clients and runs a background
broadcast loop that pushes ``TelemetrySnapshot`` JSON at a configurable
cadence (default 500ms).

Non-blocking: the broadcast loop runs as its own ``asyncio.Task`` and
never touches the dispatch worker's event-loop time.
Fully typed for mypy --strict compliance.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from fastapi import WebSocket

from app.telemetry import TelemetryCollector

logger = logging.getLogger("dispatchiq.ws_manager")


class WebSocketManager:
    """Manages WebSocket connections and broadcasts telemetry.

    Thread-safe for concurrent connect/disconnect from the FastAPI
    event loop.
    """

    __slots__ = ("_connections", "_broadcast_task", "_stop_event")

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._broadcast_task: Optional[asyncio.Task[None]] = None
        self._stop_event: asyncio.Event = asyncio.Event()

    # ── Connection Lifecycle ──────────────────────────────────────────────

    async def connect(self, websocket: WebSocket) -> None:
        """Accept and register a new WebSocket client."""
        await websocket.accept()
        self._connections.add(websocket)
        logger.info(
            "WebSocket client connected  total=%d", len(self._connections)
        )

    def disconnect(self, websocket: WebSocket) -> None:
        """Remove a WebSocket client from the registry."""
        self._connections.discard(websocket)
        logger.info(
            "WebSocket client disconnected  total=%d",
            len(self._connections),
        )

    @property
    def client_count(self) -> int:
        """Return the number of connected clients."""
        return len(self._connections)

    # ── Broadcast ─────────────────────────────────────────────────────────

    async def broadcast(self, data: str) -> None:
        """Send a JSON string to all connected clients.

        Dead connections are removed automatically.
        """
        if not self._connections:
            return

        dead: list[WebSocket] = []

        for ws in self._connections:
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)

        for ws in dead:
            self._connections.discard(ws)

        if dead:
            logger.debug(
                "Removed %d dead WebSocket connections", len(dead)
            )

    # ── Broadcast Loop ────────────────────────────────────────────────────

    def start_broadcast_loop(
        self,
        collector: TelemetryCollector,
        interval_ms: int = 500,
    ) -> asyncio.Task[None]:
        """Start the background broadcast task.

        Args:
            collector:   TelemetryCollector instance.
            interval_ms: Broadcast cadence in milliseconds.
        """
        self._broadcast_task = asyncio.create_task(
            self._broadcast_loop(collector, interval_ms),
            name="telemetry-broadcast",
        )
        logger.info(
            "Telemetry broadcast loop started  interval=%dms", interval_ms
        )
        return self._broadcast_task

    async def _broadcast_loop(
        self,
        collector: TelemetryCollector,
        interval_ms: int,
    ) -> None:
        """Periodically collect telemetry and broadcast to clients."""
        interval_s: float = interval_ms / 1000.0

        while not self._stop_event.is_set():
            try:
                if self._connections:
                    snapshot = await collector.collect_snapshot()
                    json_str: str = snapshot.model_dump_json()
                    await self.broadcast(json_str)
            except Exception:
                logger.exception("Telemetry broadcast error")

            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=interval_s
                )
            except asyncio.TimeoutError:
                pass

        logger.info("Telemetry broadcast loop exited")

    def stop(self) -> None:
        """Signal the broadcast loop to stop."""
        self._stop_event.set()
        logger.info("Telemetry broadcast stop requested")
