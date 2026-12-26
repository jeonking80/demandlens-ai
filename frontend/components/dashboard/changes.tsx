"use client";

import { useState } from "react";
import type { Schemas } from "@/lib/api";
import { addDays, count } from "@/lib/format";
import { Delta } from "./kpis";
import { ProductButton } from "./product-button";

const VIEWS = { up: "증가 상위 5개", down: "감소 상위 5개", all: "전체" };

type Change = Schemas["ProductChange"];
type Props = { changes: Change[]; week: string; selected: string | null; onSelect: (sku: string) => void };

/** `changes`는 증가량이 많은 순서로 온다. */
function pick(changes: Change[], view: keyof typeof VIEWS): Change[] {
  if (view === "up") return changes.filter((change) => change.change_units > 0).slice(0, 5);
  if (view === "down") return changes.filter((change) => change.change_units < 0).slice(-5).reverse();
  return changes;
}

export function Changes({ changes, week, selected, onSelect }: Props) {
  const [view, setView] = useState<keyof typeof VIEWS>("up");
  const rows = pick(changes, view);
  return (
    <section className="card" aria-labelledby="changes-title">
      <div className="card-head">
        <div>
          <h2 id="changes-title">전주 대비 증감 품목</h2>
          <p className="note">
            {week} 주와 {addDays(week, -7)} 주의 판매량. 조회 기간과 관계없음
          </p>
        </div>
        <div className="segmented" role="group" aria-label="보기">
          {(Object.keys(VIEWS) as (keyof typeof VIEWS)[]).map((name) => (
            <button key={name} type="button" aria-pressed={name === view} onClick={() => setView(name)}>
              {VIEWS[name]}
            </button>
          ))}
        </div>
      </div>
      {rows.length === 0 ? (
        <p className="none">{view === "up" ? "판매량이 늘어난" : "판매량이 줄어든"} 품목이 없습니다.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th scope="col">품목</th>
                <th scope="col" className="number">지난주</th>
                <th scope="col" className="number">이번 주</th>
                <th scope="col" className="number">증감</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((change) => (
                <tr key={change.sku}>
                  <th scope="row">
                    <ProductButton product={change} selected={selected} onSelect={onSelect} />
                  </th>
                  <td className="number">{count(change.previous_units)}</td>
                  <td className="number">{count(change.sold_units)}</td>
                  <td className="number">
                    <Delta units={change.change_units} pct={change.change_pct} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
