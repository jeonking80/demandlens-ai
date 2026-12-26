"use client";

import { useState } from "react";
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { short } from "@/lib/format";
import { type Cell, type Chart, cellText, chartOf, columnLabel, MAX_BARS, type Table } from "@/lib/result-table";

const color = (index: number) => `var(--series-${index + 1})`;

export function ResultChart({ table }: { table: Table }) {
  const chart = chartOf(table);
  const [chosen, setChosen] = useState(0);
  if (!chart) return null;
  const measure = chart.measures[chosen];
  const column = table.columns[measure];

  return (
    <figure className="result-chart">
      <figcaption className="card-head">
        <span>
          <strong>{columnLabel(column)}</strong>
          {chart.kind === "bar" && table.rows.length > MAX_BARS && <span className="note"> 앞의 {MAX_BARS}행만 그렸습니다.</span>}
        </span>
        {chart.measures.length > 1 && (
          <div className="segmented" role="group" aria-label="차트로 볼 값">
            {chart.measures.map((index, position) => (
              <button key={index} type="button" aria-pressed={position === chosen} onClick={() => setChosen(position)}>
                {columnLabel(table.columns[index])}
              </button>
            ))}
          </div>
        )}
      </figcaption>
      {chart.kind === "bar" ? (
        <Bars names={chart.names} column={column} values={chart.names.map((_, row) => table.rows[row][measure])} />
      ) : (
        <Lines chart={chart} measure={measure} column={column} />
      )}
    </figure>
  );
}

/** 음수가 있으면 0의 위치를 옮겨 왼쪽으로 뻗는다. */
function Bars({ names, column, values }: { names: string[]; column: string; values: Cell[] }) {
  const numbers = values.map((value) => (typeof value === "number" ? value : 0));
  const low = Math.min(0, ...numbers);
  const span = Math.max(0, ...numbers) - low || 1;
  return (
    <ol className="result-bars">
      {names.map((name, index) => (
        <li key={index}>
          <span>{name}</span>
          <span className="track" aria-hidden="true">
            <span
              style={{
                left: `${((Math.min(0, numbers[index]) - low) / span) * 100}%`,
                width: `${(Math.abs(numbers[index]) / span) * 100}%`,
              }}
            />
          </span>
          <span className="number">{cellText(column, values[index])}</span>
        </li>
      ))}
    </ol>
  );
}

function Lines({ chart, measure, column }: { chart: Extract<Chart, { kind: "line" }>; measure: number; column: string }) {
  const points = chart.points(measure);
  return (
    <>
      {chart.names.length > 1 && (
        <ul className="legend">
          {chart.names.map((name, index) => (
            <li key={name}>
              <span style={{ background: color(index) }} aria-hidden="true" />
              {name}
            </li>
          ))}
        </ul>
      )}
      <div className="chart">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={points} margin={{ top: 8, right: 16, bottom: 0, left: 0 }}>
            <CartesianGrid vertical={false} stroke="var(--grid)" />
            <XAxis
              dataKey="day"
              tickFormatter={(day: string) => day.slice(5).replace("-", "/")}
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
            <Tooltip
              cursor={{ stroke: "var(--axis)" }}
              content={({ active, payload, label }) =>
                active && payload.length ? (
                  <div className="tooltip">
                    <span>{label}</span>
                    {payload.map((item, index) => (
                      <span key={index}>
                        <strong>{cellText(column, item.value as Cell)}</strong> {item.name}
                      </span>
                    ))}
                  </div>
                ) : null
              }
            />
            {chart.names.map((name, index) => (
              <Line
                key={name}
                dataKey={`s${index}`}
                name={name}
                type="linear"
                stroke={color(index)}
                strokeWidth={2}
                dot={points.length <= 12 && { r: 4, fill: color(index), stroke: "var(--surface)", strokeWidth: 2 }}
                activeDot={{ r: 5, stroke: "var(--surface)", strokeWidth: 2 }}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </>
  );
}
