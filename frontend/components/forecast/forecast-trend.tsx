"use client";

import { useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Schemas } from "@/lib/api";
import { decimal, short, units } from "@/lib/format";

type Week = { week: string; actual?: number; predicted?: number };
const SERIES = [
  { key: "actual", label: "실제 판매량", color: "var(--series-1)" },
  { key: "predicted", label: "예측 판매량", color: "var(--series-2)" },
] as const;

/** 예측 대상 주에는 실제가 없고, 학습에 쓴 주에는 예측이 없다. */
function join({ history, model }: Schemas["ProductDetail"]): Week[] {
  const weeks = new Map<string, Week>(history.map((week) => [week.week_start, { week: week.week_start, actual: week.sold_units }]));
  for (const { target_week, predicted_units } of model?.forecasts ?? []) {
    weeks.set(target_week, { ...weeks.get(target_week), week: target_week, predicted: predicted_units });
  }
  return [...weeks.values()].sort((a, b) => (a.week < b.week ? -1 : 1));
}

export function ForecastTrend({ product }: { product: Schemas["ProductDetail"] }) {
  const [asTable, setAsTable] = useState(false);
  const weeks = join(product);
  const target = product.model?.target_week;
  const series = target ? SERIES : SERIES.slice(0, 1);

  return (
    <section className="card" aria-labelledby="forecast-title">
      <div className="card-head">
        <div>
          <h2 id="forecast-title">{target ? "실제와 예측 추이" : "실제 판매량 추이"}</h2>
          <p className="note">
            {product.sku} {product.product_name}.{target && " 예측은 매주 그 전 주까지의 판매 기록만으로 한 주 앞을 맞혀 본 값입니다."}
          </p>
        </div>
        <button type="button" className="button" onClick={() => setAsTable(!asTable)}>
          {asTable ? "차트로 보기" : "표로 보기"}
        </button>
      </div>
      {asTable ? (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">주 시작일</th>
                {series.map(({ key, label }) => (
                  <th key={key} scope="col" className="number">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {weeks.toReversed().map((row) => (
                <tr key={row.week}>
                  <th scope="row">
                    {row.week}
                    {row.week === target && " (예측 대상 주)"}
                  </th>
                  {series.map(({ key }) => (
                    <td key={key} className="number">
                      {row[key] === undefined ? "–" : decimal(row[key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <>
          {series.length > 1 && (
            <ul className="legend">
              {series.map(({ key, label, color }) => (
                <li key={key}>
                  <span style={{ background: color }} aria-hidden="true" />
                  {label}
                </li>
              ))}
            </ul>
          )}
          <div className="chart">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={weeks} margin={{ top: 24, right: 40, bottom: 0, left: 0 }}>
                <CartesianGrid vertical={false} stroke="var(--grid)" />
                <XAxis
                  dataKey="week"
                  tickFormatter={(week: string) => week.slice(5).replace("-", "/")}
                  minTickGap={32}
                  tickLine={false}
                  axisLine={{ stroke: "var(--axis)" }}
                  tick={{ fill: "var(--ink-2)", fontSize: 12 }}
                />
                <YAxis
                  width={64}
                  niceTicks="snap125"
                  tickFormatter={short}
                  tickLine={false}
                  axisLine={false}
                  tick={{ fill: "var(--ink-2)", fontSize: 12 }}
                />
                {target && (
                  <ReferenceLine
                    x={target}
                    stroke="var(--axis)"
                    strokeDasharray="4 4"
                    label={{ value: "예측 대상 주", position: "top", fill: "var(--ink-2)", fontSize: 12 }}
                  />
                )}
                <Tooltip
                  cursor={{ stroke: "var(--axis)" }}
                  content={({ active, payload }) => {
                    const row = active && (payload[0]?.payload as Week | undefined);
                    return row ? (
                      <div className="tooltip">
                        <span>{row.week} 주</span>
                        {row.actual !== undefined && (
                          <span>
                            <strong>{units(row.actual)}</strong> 실제
                          </span>
                        )}
                        {row.predicted !== undefined && (
                          <span>
                            <strong>{decimal(row.predicted)}개</strong> 예측
                          </span>
                        )}
                      </div>
                    ) : null;
                  }}
                />
                {series.map(({ key, label, color }) => (
                  <Line
                    key={key}
                    dataKey={key}
                    name={label}
                    type="linear"
                    stroke={color}
                    strokeWidth={2}
                    dot={
                      key === "predicted" &&
                      (({ cx, cy, payload }) =>
                        payload.week === target ? (
                          <circle key="target" cx={cx} cy={cy} r={5} fill={color} stroke="var(--surface)" strokeWidth={2} />
                        ) : null)
                    }
                    activeDot={{ r: 5, stroke: "var(--surface)", strokeWidth: 2 }}
                    isAnimationActive={false}
                  />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </>
      )}
    </section>
  );
}
