/**
 * DispatchIQ — TypeScript interfaces for telemetry WebSocket payloads.
 *
 * Mirrors the Python Pydantic models:
 *   - ZoneTelemetry  → per-zone metrics
 *   - TelemetrySnapshot → full broadcast frame
 */

export interface ZoneTelemetry {
  zone: string;
  queue_depth: number;
  rider_count: number;
  p95_latency_ms: number;
  saturation_ratio: number;
}

export interface TelemetrySnapshot {
  timestamp: string; // ISO-8601
  zones: ZoneTelemetry[];
  total_pending_orders: number;
  total_available_riders: number;
  total_assignments_last_60s: number;
}
