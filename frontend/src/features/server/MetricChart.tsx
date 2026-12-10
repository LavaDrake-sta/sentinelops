import { Link } from "react-router-dom";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { Comparison, IncidentSummary, Severity, TimeSeries } from "../../api/types";
import { formatRate, formatTime } from "../../lib/format";

/** A limit drawn on the chart, from an alert rule that applies to this server. */
export interface ChartThreshold {
  value: number;
  comparison: Comparison;
  severity: Severity;
}

const STATUS_COLOR: Record<Severity, string> = { warning: "#c98a0b", critical: "#c2362b" };

const BREACHES: Record<Comparison, (v: number, t: number) => boolean> = {
  gt: (v, t) => v > t,
  gte: (v, t) => v >= t,
  lt: (v, t) => v < t,
  lte: (v, t) => v <= t,
};

/** The worst severity this value crosses, or null when it is within every limit. */
export function breach(value: number, thresholds: ChartThreshold[]): Severity | null {
  let worst: Severity | null = null;
  for (const t of thresholds) {
    if (BREACHES[t.comparison](value, t.value)) {
      if (t.severity === "critical") return "critical";
      worst = "warning";
    }
  }
  return worst;
}

// Series colours are deliberately not the status colours: a chart line is data, not a verdict.
const SERIES_COLORS = ["#142033", "#2f5fd0", "#8a5cc2", "#2b8a8a", "#a35d2a"];

interface Row {
  t: number;
  [series: string]: number;
}

/** Recharts wants one row per timestamp with a key per series. */
export function toRows(series: TimeSeries["series"]): Row[] {
  const rows = new Map<number, Row>();
  for (const s of series) {
    for (const p of s.points) {
      const t = new Date(p.t).getTime();
      const row = rows.get(t) ?? { t };
      row[s.name] = p.v;
      rows.set(t, row);
    }
  }
  return [...rows.values()].sort((a, b) => a.t - b.t);
}

function tickTime(t: number, range: string): string {
  const d = new Date(t);
  return range === "7d"
    ? d.toLocaleDateString(undefined, { weekday: "short", hour: "2-digit" })
    : d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

interface MetricChartProps {
  title: string;
  data: TimeSeries | undefined;
  loading: boolean;
  thresholds?: ChartThreshold[];
  incidents?: IncidentSummary[];
}

interface DotProps {
  cx?: number;
  cy?: number;
  value?: number;
  index?: number;
}

export function MetricChart({ title, data, loading, thresholds = [], incidents = [] }: MetricChartProps) {
  const rows = data ? toRows(data.series) : [];
  const breached = thresholds.length
    ? rows.reduce((n, row) => n + (data?.series.some((s) => breach(row[s.name] ?? 0, thresholds)) ? 1 : 0), 0)
    : 0;
  const renderDot = ({ cx, cy, value, index }: DotProps) => {
    const severity = value === undefined ? null : breach(value, thresholds);
    if (!severity || cx === undefined || cy === undefined) return <g key={index} />;
    return <circle key={index} cx={cx} cy={cy} r={3} fill={STATUS_COLOR[severity]} stroke="#ffffff" strokeWidth={1} />;
  };
  const percent = data?.unit !== "bytes_per_second";
  const format = (v: number) => (percent ? `${Math.round(v)}%` : formatRate(v));

  return (
    <figure className="flex flex-col gap-2 rounded-md border border-rule bg-surface p-4">
      <figcaption className="flex items-baseline justify-between">
        <span className="font-bold">{title}</span>
        {data && data.series.length > 1 && (
          <span className="flex flex-wrap gap-3 text-xs text-muted">
            {data.series.map((s, i) => (
              <span key={s.name} className="inline-flex items-center gap-1.5">
                <span aria-hidden="true" className="h-0.5 w-3" style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }} />
                {s.name}
              </span>
            ))}
          </span>
        )}
      </figcaption>
      <div className="h-44">
        {rows.length === 0 ? (
          <p className="flex h-full items-center justify-center text-sm text-muted">
            {loading ? "Loading…" : "No data in this time range."}
          </p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={rows} margin={{ top: 4, right: thresholds.length ? 40 : 8, bottom: 0, left: 0 }}>
              <CartesianGrid stroke="#d5dce4" strokeDasharray="2 4" vertical={false} />
              <XAxis
                dataKey="t"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={(t: number) => tickTime(t, data?.range ?? "1h")}
                tick={{ fill: "#5b6b80", fontSize: 11 }}
                tickLine={false}
                axisLine={{ stroke: "#d5dce4" }}
                minTickGap={40}
              />
              <YAxis
                domain={percent ? [0, 100] : [0, "auto"]}
                tickFormatter={format}
                tick={{ fill: "#5b6b80", fontSize: 11 }}
                tickLine={false}
                axisLine={false}
                width={percent ? 40 : 72}
              />
              <Tooltip
                formatter={(value, name) => [format(Number(value)), name]}
                labelFormatter={(t: number) => new Date(t).toLocaleString()}
                contentStyle={{ borderRadius: 6, borderColor: "#d5dce4", fontSize: 12 }}
              />
              {thresholds.map((t) => (
                <ReferenceLine
                  key={`${t.comparison}${t.value}${t.severity}`}
                  y={t.value}
                  stroke={STATUS_COLOR[t.severity]}
                  strokeDasharray="5 4"
                  ifOverflow="extendDomain"
                  label={{ value: `${t.value}%`, position: "right", fill: STATUS_COLOR[t.severity], fontSize: 11 }}
                />
              ))}
              {incidents.map((incident) => (
                <ReferenceLine
                  key={incident.id}
                  x={new Date(incident.occurred_at).getTime()}
                  stroke={STATUS_COLOR[incident.severity]}
                  strokeWidth={1.5}
                  ifOverflow="hidden"
                />
              ))}
              {data?.series.map((s, i) => (
                <Line
                  key={s.name}
                  dataKey={s.name}
                  type="monotone"
                  stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
                  strokeWidth={1.75}
                  dot={thresholds.length ? renderDot : false}
                  isAnimationActive={false}
                  connectNulls
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>
      {(breached > 0 || incidents.length > 0) && (
        <div className="flex flex-col gap-1 border-t border-rule pt-2 text-sm">
          {breached > 0 && (
            <p className="text-muted">
              {breached} {breached === 1 ? "point" : "points"} over the limit in this range (marked).
            </p>
          )}
          {incidents.map((incident) => (
            <Link key={incident.id} to={`/incidents/${incident.id}`} className="flex gap-2 hover:underline">
              <span aria-hidden="true" className="mt-1.5 h-2 w-2 shrink-0 rounded-full" style={{ background: STATUS_COLOR[incident.severity] }} />
              <span>
                Incident at {formatTime(incident.occurred_at)}: {incident.title}
                {incident.status === "pending_review" && <span className="text-muted"> (waiting for review)</span>}
              </span>
            </Link>
          ))}
        </div>
      )}
    </figure>
  );
}
