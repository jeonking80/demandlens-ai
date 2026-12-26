import type { Schemas } from "./api";
import { weeksBetween } from "./format";

/** LLM이 만든 SQL의 결과. 열 이름은 LLM이 정하므로 무엇이 올지 미리 알 수 없다. */
export type Table = Pick<Schemas["AnalysisResponse"], "columns" | "rows">;
export type Cell = Table["rows"][number][number];

// 뷰에 있는 열만 우리말로 옮긴다. LLM이 지은 이름은 뜻을 짐작하지 않고 그대로 보여준다.
const LABELS: Record<string, string> = {
  sku: "품목",
  product_name: "상품명",
  week_start: "주 시작일",
  sold_units: "판매량",
  gross_sales_gbp: "판매액(GBP)",
  return_units: "반품 수량",
  predicted_units: "예측 판매량",
  target_week: "예측 대상 주",
  anchor_date: "기준일",
  first_sale_week: "첫 판매 주",
  last_sale_week: "마지막 판매 주",
  run_id: "학습 실행 번호",
};
export const columnLabel = (name: string) => LABELS[name] ?? name;

const plain = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 4 });
const money = new Intl.NumberFormat("ko-KR", { maximumFractionDigits: 2 });

export function cellText(column: string, value: Cell): string {
  if (value === null) return "없음";
  if (typeof value === "boolean") return value ? "예" : "아니요";
  if (typeof value === "string") return value;
  const size = Math.abs(value);
  const text = /(^|_)gbp(_|$)/i.test(column) ? `£${money.format(size)}` : plain.format(size);
  return value < 0 ? `−${text}` : text;
}

const isDay = (value: Cell) => typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value);
const distinct = (values: Cell[]) => new Set(values).size;

/** 크기를 견줄 수 있는 숫자 열. 번호와 순위는 숫자여도 크기가 아니다. */
function measuresOf({ columns, rows }: Table): number[] {
  return columns.flatMap((name, index) => {
    const values = rows.map((row) => row[index]).filter((value) => value !== null);
    const numeric = values.length > 0 && values.every((value) => typeof value === "number");
    return numeric && !/(^|_)(id|rank|ranking|rn|row_num|row_number)$/i.test(name) ? [index] : [];
  });
}

export const MAX_LINES = 4;
export const MAX_BARS = 20;

export type Chart =
  | { kind: "line"; measures: number[]; names: string[]; points: (measure: number) => Record<string, Cell>[] }
  | { kind: "bar"; measures: number[]; names: string[] };

/** 결과의 모양을 보고 차트를 고른다. 그리면 오해할 모양이면 null이고, 그때는 표만 보여준다. */
export function chartOf(table: Table): Chart | null {
  const { columns, rows } = table;
  const measures = measuresOf(table);
  if (rows.length < 2 || !measures.length) return null;

  const day = columns.findIndex((_, index) => rows.every((row) => isDay(row[index])) && distinct(rows.map((row) => row[index])) > 1);
  const texts = columns.flatMap((_, index) =>
    index !== day && rows.every((row) => typeof row[index] === "string" && !isDay(row[index])) ? [index] : [],
  );
  const named = [columns.indexOf("sku"), columns.indexOf("product_name")].filter((index) => texts.includes(index));
  const nameOf = (row: Cell[]) => (named.length ? named : texts.slice(0, 1)).map((index) => row[index]).join(" ");

  if (day >= 0) {
    const names = [...new Set(rows.map(nameOf))];
    const unique = distinct(rows.map((row) => `${row[day]} ${nameOf(row)}`)) === rows.length;
    if (unique && rows.length > names.length) {
      if (names.length > MAX_LINES) return null;
      return { kind: "line", measures, names, points: (measure) => pointsOf(rows, day, measure, names, nameOf) };
    }
  }
  if (!texts.length) return null;
  return { kind: "bar", measures, names: rows.slice(0, MAX_BARS).map(nameOf) };
}

/** 결과에 없는 주는 빈칸으로 남긴다. 붙여 그리면 이어진 주처럼 보인다. */
function pointsOf(rows: Cell[][], day: number, measure: number, names: string[], nameOf: (row: Cell[]) => string) {
  const days = [...new Set(rows.map((row) => row[day] as string))].sort();
  const weeks = weeksBetween(days[0], days[days.length - 1]);
  const axis = days.every((value) => weeks.includes(value)) ? weeks : days;
  const points = new Map(axis.map((value): [string, Record<string, Cell>] => [value, { day: value }]));
  for (const row of rows) points.get(row[day] as string)![`s${names.indexOf(nameOf(row))}`] = row[measure];
  return [...points.values()];
}
