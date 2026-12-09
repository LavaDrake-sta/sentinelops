import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { TimeSeries } from "../../api/types";
import { formatRate } from "../../lib/format";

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
}

export function MetricChart({ title, data, loading }: MetricChartProps) {
  const rows = data ? toRows(data.series) : [];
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
            <LineChart data={rows} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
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
              {data?.series.map((s, i) => (
                <Line
                  key={s.name}
                  dataKey={s.name}
                  type="monotone"
                  stroke={SERIES_COLORS[i % SERIES_COLORS.length]}
                  strokeWidth={1.75}
                  dot={false}
                  isAnimationActive={false}
                  connectNulls
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>
    </figure>
  );
}
