import type { Schemas } from "@/lib/api";
import { count, gbp, percent, signed, units } from "@/lib/format";
import type { Shown } from "./dashboard";

type Props = Pick<Shown, "thisWeek" | "totals"> & { anchorWeek: string; period: Schemas["Weeks"] };

export function Kpis({ thisWeek, totals, anchorWeek, period }: Props) {
  const range = `${period.start_week} 주 ~ ${period.end_week} 주`;
  return (
    <dl className="kpis">
      <div>
        <dt>이번 주 판매량</dt>
        <dd className="value">{units(thisWeek.sold_units)}</dd>
        <dd>
          <Delta units={thisWeek.sold_units - thisWeek.previous_units} pct={thisWeek.change_pct} /> 지난주{" "}
          {count(thisWeek.previous_units)}개
        </dd>
        <dd className="note">{anchorWeek} 주. 조회 기간과 관계없음</dd>
      </div>
      <Total label="기간 판매량" value={units(totals.sold_units)} note={range} />
      <Total label="기간 판매액" value={gbp(totals.gross_sales_gbp)} note={`${range}. 반품 차감 전`} />
      <Total label="기간 반품 수량" value={units(totals.return_units)} note={`${range}. 판매량에서 빼지 않음`} />
    </dl>
  );
}

function Total({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd className="value">{value}</dd>
      <dd className="note">{note}</dd>
    </div>
  );
}

/** 색만으로 구분하지 않도록 화살표와 부호를 함께 쓴다. */
export function Delta({ units, pct }: { units: number; pct: number | null }) {
  const direction = units > 0 ? "up" : units < 0 ? "down" : "same";
  return (
    <span className={`delta ${direction}`}>
      <span aria-hidden="true">{{ up: "▲", down: "▼", same: "" }[direction]}</span> {signed(units)}{" "}
      <span title={pct === null ? "지난주 판매량이 0이라 증감률을 계산할 수 없습니다." : undefined}>({percent(pct)})</span>
    </span>
  );
}
