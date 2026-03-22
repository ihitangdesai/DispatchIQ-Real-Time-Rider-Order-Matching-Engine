import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
} from "recharts";
import type { ZoneTelemetry } from "../types/telemetry";

interface SpeedOverviewProps {
  zones: ZoneTelemetry[];
}

function getSpeedColor(ms: number): string {
  if (ms < 50)  return "#22C55E";
  if (ms < 150) return "#F59E0B";
  return "#EF4444";
}

function getSpeedLabel(ms: number): string {
  if (ms < 50)  return "Fast";
  if (ms < 150) return "Normal";
  return "Slow";
}

function CustomTooltip({ active, payload, label }: any) {
  if (!active || !payload?.length) return null;
  const ms: number = payload[0].value;
  const speed = getSpeedLabel(ms);
  const color = getSpeedColor(ms);
  return (
    <div style={{
      background: "#1A2332",
      border: "1px solid rgba(255,255,255,0.09)",
      borderRadius: 10,
      padding: "10px 14px",
      fontSize: 13,
    }}>
      <div style={{ fontWeight: 700, color: "#F1F5F9", marginBottom: 4 }}>{label}</div>
      <div style={{ color, fontWeight: 600 }}>● {speed} delivery speed</div>
    </div>
  );
}

export function SpeedOverview({ zones }: SpeedOverviewProps) {
  const data = zones.map((z, i) => ({
    area: `Area ${i + 1}`,
    p95: z.p95_latency_ms,
  }));

  return (
    <div className="panel">
      <div className="panel-header">
        <div className="panel-title">
          <span className="panel-icon">⚡</span>
          Delivery Speed
        </div>
      </div>

      <div className="speed-legend">
        <div className="legend-item">
          <div className="legend-pip" style={{ background: "#22C55E" }} />
          Fast
        </div>
        <div className="legend-item">
          <div className="legend-pip" style={{ background: "#F59E0B" }} />
          Normal
        </div>
        <div className="legend-item">
          <div className="legend-pip" style={{ background: "#EF4444" }} />
          Slow
        </div>
      </div>

      {data.length === 0 ? (
        <div className="empty-state">
          <span className="empty-icon">⏱️</span>
          <span className="empty-text">
            Speed data will appear once deliveries are being dispatched.
          </span>
        </div>
      ) : (
        <div className="chart-wrap">
          <ResponsiveContainer width="100%" height={300}>
            <BarChart data={data} margin={{ top: 8, right: 12, bottom: 4, left: 4 }} barCategoryGap="35%">
              <CartesianGrid vertical={false} stroke="rgba(255,255,255,0.04)" />
              <XAxis
                dataKey="area"
                tick={{ fill: "#64748B", fontSize: 12, fontFamily: "Inter" }}
                axisLine={false}
                tickLine={false}
              />
              <Tooltip content={<CustomTooltip />} cursor={{ fill: "rgba(255,255,255,0.03)" }} />
              <Bar dataKey="p95" radius={[6, 6, 0, 0]} animationDuration={400} maxBarSize={52}>
                {data.map((entry, idx) => (
                  <Cell key={idx} fill={getSpeedColor(entry.p95)} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
          <p style={{ textAlign: "center", fontSize: "0.72rem", color: "var(--text-muted)", marginTop: 4 }}>
            Shorter bars = faster deliveries
          </p>
        </div>
      )}
    </div>
  );
}
