/**
 * DispatchIQ — useTelemetryStream custom React hook.
 *
 * Establishes a WebSocket connection to the backend telemetry endpoint,
 * handles exponential-backoff reconnection, and throttles state updates
 * to ≤2 Hz to prevent re-render storms from high-frequency broadcasts.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { TelemetrySnapshot } from "../types/telemetry";

/** Configuration for the telemetry stream hook. */
interface UseTelemetryStreamOptions {
  /** WebSocket URL (default: ws://localhost:8000/ws/telemetry) */
  url?: string;
  /** Minimum throttle interval for state updates in ms (default: 500) */
  throttleMs?: number;
  /** Maximum reconnection attempts before giving up (default: 20) */
  maxRetries?: number;
}

/** Return value of the useTelemetryStream hook. */
interface UseTelemetryStreamResult {
  /** Latest telemetry snapshot (null until first message) */
  snapshot: TelemetrySnapshot | null;
  /** Whether the WebSocket is currently connected */
  connected: boolean;
  /** Number of reconnection attempts so far */
  retryCount: number;
}

export function useTelemetryStream(
  options: UseTelemetryStreamOptions = {}
): UseTelemetryStreamResult {
  const {
    url = import.meta.env.VITE_WS_URL ?? "ws://localhost:8000/ws/telemetry",
    throttleMs = 500,
    maxRetries = 20,
  } = options;

  const [snapshot, setSnapshot] = useState<TelemetrySnapshot | null>(null);
  const [connected, setConnected] = useState(false);
  const [retryCount, setRetryCount] = useState(0);

  // Refs for values that shouldn't trigger re-renders
  const latestDataRef = useRef<TelemetrySnapshot | null>(null);
  const throttleTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const retryCountRef = useRef(0);
  const mountedRef = useRef(true);

  // Throttled state update: batches rapid WebSocket messages
  const scheduleUpdate = useCallback(() => {
    if (throttleTimerRef.current !== null) return; // already scheduled

    throttleTimerRef.current = setTimeout(() => {
      throttleTimerRef.current = null;
      if (mountedRef.current && latestDataRef.current) {
        setSnapshot(latestDataRef.current);
      }
    }, throttleMs);
  }, [throttleMs]);

  useEffect(() => {
    mountedRef.current = true;

    function connect() {
      if (!mountedRef.current) return;

      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!mountedRef.current) return;
        setConnected(true);
        retryCountRef.current = 0;
        setRetryCount(0);
      };

      ws.onmessage = (event: MessageEvent) => {
        try {
          const data: TelemetrySnapshot = JSON.parse(event.data as string);
          latestDataRef.current = data;
          scheduleUpdate();
        } catch {
          // Malformed JSON — skip
        }
      };

      ws.onclose = () => {
        if (!mountedRef.current) return;
        setConnected(false);

        // Exponential backoff: 500ms, 1s, 2s, 4s, … capped at 30s
        if (retryCountRef.current < maxRetries) {
          const delay = Math.min(
            500 * Math.pow(2, retryCountRef.current),
            30_000
          );
          retryCountRef.current += 1;
          setRetryCount(retryCountRef.current);
          setTimeout(connect, delay);
        }
      };

      ws.onerror = () => {
        ws.close();
      };
    }

    connect();

    return () => {
      mountedRef.current = false;
      if (throttleTimerRef.current !== null) {
        clearTimeout(throttleTimerRef.current);
      }
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, [url, maxRetries, scheduleUpdate]);

  return { snapshot, connected, retryCount };
}
