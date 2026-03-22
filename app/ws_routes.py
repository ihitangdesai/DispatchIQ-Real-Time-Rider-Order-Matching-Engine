"""DispatchIQ — WebSocket route for telemetry streaming.

Provides a ``/ws/telemetry`` endpoint that streams live dispatch
metrics to connected dashboard clients.
Fully typed for mypy --strict compliance.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.ws_manager import WebSocketManager

logger = logging.getLogger("dispatchiq.ws_routes")

router = APIRouter(tags=["telemetry"])

# Module-level reference — set during lifespan via set_manager()
_manager: WebSocketManager | None = None


def set_manager(manager: WebSocketManager) -> None:
    """Inject the WebSocketManager instance (called from lifespan)."""
    global _manager  # noqa: PLW0603
    _manager = manager


@router.websocket("/ws/telemetry")
async def telemetry_ws(websocket: WebSocket) -> None:
    """WebSocket endpoint for real-time telemetry streaming.

    The client connects and receives periodic JSON snapshots.
    No client→server messages are expected (unidirectional push).
    """
    if _manager is None:
        await websocket.close(code=1013, reason="Service unavailable")
        return

    await _manager.connect(websocket)

    try:
        # Keep connection alive — wait for client disconnect
        while True:
            # We don't expect data from the client, but we need to
            # consume the receive queue to detect disconnects.
            await websocket.receive_text()
    except WebSocketDisconnect:
        _manager.disconnect(websocket)
    except Exception:
        _manager.disconnect(websocket)
        logger.debug("WebSocket connection closed unexpectedly")
