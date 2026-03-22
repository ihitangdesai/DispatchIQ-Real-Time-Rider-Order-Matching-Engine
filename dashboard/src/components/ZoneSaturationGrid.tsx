import type { ZoneTelemetry } from "../types/telemetry";

interface DeliveryAreasProps {
  zones: ZoneTelemetry[];
}

interface StatusConfig {
  label: string;
  emoji: string;
  color: string;
  dimColor: string;
  borderColor: string;
}

function getStatus(ratio: number): StatusConfig {
  if (ratio <= 1) return {
    label: "All good",
    emoji: "✓",
    color: "var(--green)",
    dimColor: "var(--green-dim)",
    borderColor: "rgba(34, 197, 94, 0.25)",
  };
  if (ratio <= 3) return {
    label: "Getting busy",
    emoji: "~",
    color: "var(--yellow)",
    dimColor: "var(--yellow-dim)",
    borderColor: "rgba(245, 158, 11, 0.25)",
  };
  if (ratio <= 6) return {
    label: "Busy",
    emoji: "!",
    color: "var(--orange)",
    dimColor: "var(--orange-dim)",
    borderColor: "rgba(249, 115, 22, 0.25)",
  };
  return {
    label: "Overwhelmed",
    emoji: "!!",
    color: "var(--red)",
    dimColor: "var(--red-dim)",
    borderColor: "rgba(239, 68, 68, 0.25)",
  };
}

export function DeliveryAreas({ zones }: DeliveryAreasProps) {
  const sorted = [...zones].sort((a, b) => b.saturation_ratio - a.saturation_ratio);

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <span className="panel-icon">🗺️</span>
          Delivery Areas
          <span className="panel-subtitle">— sorted by demand</span>
        </div>
        {zones.length > 0 && (
          <span className="panel-count">{zones.length} active</span>
        )}
      </div>

      {sorted.length === 0 ? (
        <div className="empty-state">
          <span className="empty-icon">📭</span>
          <span className="empty-text">
            No active areas yet. Add some orders and riders to see delivery zones appear here.
          </span>
        </div>
      ) : (
        <div className="areas-list">
          {sorted.map((zone, i) => {
            const status = getStatus(zone.saturation_ratio);
            const demandPct = Math.min((zone.saturation_ratio / 6) * 100, 100);

            return (
              <div
                key={zone.zone}
                className="area-card"
                style={{ borderColor: status.borderColor }}
              >
                {/* Top row: name + badge */}
                <div className="area-card-top">
                  <span className="area-name">Area {i + 1}</span>
                  <span
                    className="area-badge"
                    style={{
                      background: status.dimColor,
                      color: status.color,
                      border: `1px solid ${status.borderColor}`,
                    }}
                  >
                    <span style={{ fontWeight: 800 }}>{status.emoji}</span>
                    {status.label}
                  </span>
                </div>

                {/* Demand bar */}
                <div className="demand-bar-wrap">
                  <div className="demand-bar-labels">
                    <span>Demand</span>
                    <span>{demandPct < 20 ? "Low" : demandPct < 55 ? "Moderate" : demandPct < 85 ? "High" : "Critical"}</span>
                  </div>
                  <div className="demand-bar-track">
                    <div
                      className="demand-bar-fill"
                      style={{ width: `${demandPct}%`, background: status.color }}
                    />
                  </div>
                </div>

                {/* Stats */}
                <div className="area-metrics">
                  <div className="area-metric">
                    📦&nbsp;<strong>{zone.queue_depth}</strong>&nbsp;
                    {zone.queue_depth === 1 ? "order waiting" : "orders waiting"}
                  </div>
                  <div className="area-metric">
                    🛵&nbsp;<strong>{zone.rider_count}</strong>&nbsp;
                    {zone.rider_count === 1 ? "rider available" : "riders available"}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
