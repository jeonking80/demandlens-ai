"use client";

import { useState } from "react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Schemas } from "@/lib/api";
import { count, gbp, short, units } from "@/lib/format";

type Metric = keyof Schemas["Totals"];
const METRICS: Record<Metric, { label: string; full: (value: number) => string; tick: (value: number) => string }> = {
  sold_units: { label: "판매량", full: units, tick: short },
  gross_sales_gbp: { label: "판매액", full: gbp, tick: (value) => `£${short(value)}` },
  return_units: { label: "반품 수량", full: units, tick: short },
};

type Props = { title: string; weekly: Schemas["WeekTotals"][]; period: Schemas["Weeks"] };

export function Trend({ title, weekly, period }: Props) {
  const [metric, setMetric] = useState<Metric>("sold_units");
  const [asTable, setAsTable] = useState(false);
  const { label, full, tick } = METRICS[metric];

  return (
    <section className="card" aria-labelledby="trend-title">
      <div className="card-head">
        <div>
          <h2 id="trend-title">주별 {label} 추이</h2>
          <p className="note">
            {title}. {period.start_week} 주부터 {period.end_week} 주까지 {weekly.length}주
          </p>
        </div>
        <div className="card-tools">
          <div className="segmented" role="group" aria-label="지표">
            {(Object.keys(METRICS) as Metric[]).map((name) => (
              <button key={name} type="button" aria-pressed={name === metric} onClick={() => setMetric(name)}>
                {METRICS[name].label}
              </button>
            ))}
          </div>
          <button type="button" className="button" onClick={() => setAsTable(!asTable)}>
            {asTable ? "차트로 보기" : "표로 보기"}
          </button>
        </div>
      </div>
      {asTable ? (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">주 시작일</th>
                <th scope="col" className="number">판매량</th>
                <th scope="col" className="number">판매액</th>
                <th scope="col" className="number">반품 수량</th>
              </tr>
            </thead>
            <tbody>
              {weekly.map((week) => (
                <tr key={week.week_start}>
                  <th scope="row">{week.week_start}</th>
                  <td className="number">{count(week.sold_units)}</td>
                  <td className="number">{gbp(week.gross_sales_gbp)}</td>
                  <td className="number">{count(week.return_units)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="chart">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={weekly} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--grid)" />
              <XAxis
                dataKey="week_start"
                tickFormatter={(week: string) => week.slice(5).replace("-", "/")}
                minTickGap={32}
                tickLine={false}
                axisLine={{ stroke: "var(--axis)" }}
                tick={{ fill: "var(--ink-2)", fontSize: 12 }}
              />
              <YAxis
                width={64}
                niceTicks="snap125"
                tickFormatter={tick}
                tickLine={false}
                axisLine={false}
                tick={{ fill: "var(--ink-2)", fontSize: 12 }}
              />
              <Tooltip
                cursor={{ stroke: "var(--axis)" }}
                content={({ active, payload }) => {
                  const week = active && (payload[0]?.payload as Schemas["WeekTotals"] | undefined);
                  return week ? (
                    <div className="tooltip">
                      <strong>{full(week[metric])}</strong>
                      <span>
                        {label}, {week.week_start} 주
                      </span>
                    </div>
                  ) : null;
                }}
              />
              <Area
                dataKey={metric}
                type="linear"
                stroke="var(--series-1)"
                strokeWidth={2}
                fill="var(--series-1)"
                fillOpacity={0.1}
                dot={weekly.length <= 12 && { r: 4, fill: "var(--series-1)", fillOpacity: 1, stroke: "var(--surface)", strokeWidth: 2 }}
                activeDot={{ r: 5, stroke: "var(--surface)", strokeWidth: 2 }}
                isAnimationActive={false}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </section>
  );
}
