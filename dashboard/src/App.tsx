import { DeliveryAreas } from "./components/ZoneSaturationGrid";
import { SpeedOverview } from "./components/LatencyHistogram";
import { useTelemetryStream } from "./hooks/useTelemetryStream";
import type { ZoneTelemetry } from "./types/telemetry";
import "./index.css";

function getSystemHealth(zones: ZoneTelemetry[]): {
  level: "healthy" | "warning" | "critical";
  label: string;
} {
  if (zones.length === 0) return { level: "healthy", label: "Waiting for data" };
  const critical = zones.filter((z) => z.saturation_ratio > 6).length;
  const busy     = zones.filter((z) => z.saturation_ratio > 3).length;
  if (critical > 0) return { level: "critical", label: `${critical} area${critical > 1 ? "s" : ""} overwhelmed` };
  if (busy > 0)     return { level: "warning",  label: `${busy} area${busy > 1 ? "s" : ""} getting busy` };
  return { level: "healthy", label: "All areas running smoothly" };
}

export default function App() {
  const { snapshot, connected, retryCount } = useTelemetryStream();

  const zones       = snapshot?.zones ?? [];
  const health      = getSystemHealth(zones);
  const updatedAt   = snapshot ? new Date(snapshot.timestamp).toLocaleTimeString() : null;

  return (
    <div className="app">

      {/* ── Header ──────────────────────────────────────────── */}
      <header className="header">
        <div className="header-brand">
          <div className="brand-logo">
            <div className="brand-icon">🛵</div>
            <span className="brand-name">Deliveroo Dispatch</span>
          </div>
          <div className="brand-divider" />
          <span className="brand-subtitle">Operations Centre</span>
        </div>

        <div className="header-right">
          <div className={`system-health ${health.level}`}>
            <span className="health-dot" />
            {health.label}
          </div>

          <div className={`live-badge ${connected ? "connected" : "disconnected"}`}>
            <span className="live-dot" />
            {connected ? "Live" : retryCount > 0 ? "Reconnecting…" : "Offline"}
          </div>

          {updatedAt && (
            <span className="header-time">{updatedAt}</span>
          )}
        </div>
      </header>

      {/* ── KPI Strip ───────────────────────────────────────── */}
      <div className="kpi-strip">
        <div className="kpi-card">
          <div className="kpi-icon-wrap teal">📦</div>
          <div className="kpi-text">
            <span className="kpi-value">{snapshot?.total_pending_orders ?? "—"}</span>
            <span className="kpi-label">Orders waiting</span>
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-icon-wrap green">🛵</div>
          <div className="kpi-text">
            <span className="kpi-value">{snapshot?.total_available_riders ?? "—"}</span>
            <span className="kpi-label">Riders available</span>
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-icon-wrap yellow">✅</div>
          <div className="kpi-text">
            <span className="kpi-value">{snapshot?.total_assignments_last_60s ?? "—"}</span>
            <span className="kpi-label">Delivered last minute</span>
          </div>
        </div>

        <div className="kpi-card">
          <div className="kpi-icon-wrap purple">📍</div>
          <div className="kpi-text">
            <span className="kpi-value">{zones.length || "—"}</span>
            <span className="kpi-label">Active delivery areas</span>
          </div>
        </div>
      </div>

      {/* ── Main Grid ───────────────────────────────────────── */}
      <main className="main-grid">
        <DeliveryAreas zones={zones} />
        <SpeedOverview zones={zones} />
      </main>

      {/* ── Footer ──────────────────────────────────────────── */}
      <footer className="footer">
        <span className="footer-left">Deliveroo Dispatch — Internal Operations</span>
        <span className="footer-right">Updates every 500ms</span>
      </footer>

    </div>
  );
}
