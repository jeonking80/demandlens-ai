import { expect, test } from "vitest";
import { type Cell, cellText, chartOf, columnLabel, type Table } from "@/lib/result-table";

const table = (columns: string[], ...rows: Cell[][]): Table => ({ columns, rows });
const line = (chart: ReturnType<typeof chartOf>) => {
  if (chart?.kind !== "line") throw new Error(`선 차트가 아니다: ${chart?.kind}`);
  return chart;
};

test("뷰의 열만 우리말로 옮기고 LLM이 지은 이름은 그대로 둔다", () => {
  expect(["sku", "sold_units", "growth_pct"].map(columnLabel)).toEqual(["품목", "판매량", "growth_pct"]);
});

test("값은 뜻을 바꾸지 않고 보여준다", () => {
  expect(cellText("sold_units", 12345)).toBe("12,345");
  expect(cellText("last_week_gbp", -1234.5)).toBe("−£1,234.5");
  expect(cellText("growth", 0.0312)).toBe("0.0312");
  expect(cellText("growth_pct", 21.43)).toBe("21.43"); // 비율인지 퍼센트인지 이름만으로는 알 수 없다
  expect([null, true, "22384"].map((value) => cellText("x", value))).toEqual(["없음", "예", "22384"]);
});

test("품목별 값은 막대로 그리고 번호와 순위는 값으로 보지 않는다", () => {
  const chart = chartOf(table(["rank", "sku", "product_name", "run_id", "units"], [1, "A", "MUG", 2, 9], [2, "B", "BAG", 2, null]));
  expect(chart).toMatchObject({ kind: "bar", measures: [4], names: ["A MUG", "B BAG"] });
});

test("주별 값은 시간 순서로 잇고 결과에 없는 주는 비운다", () => {
  const chart = line(chartOf(table(["week_start", "sold_units"], ["2011-11-28", 7], ["2011-11-07", 5], ["2011-11-14", 6])));
  expect(chart.points(1)).toEqual([
    { day: "2011-11-07", s0: 5 },
    { day: "2011-11-14", s0: 6 },
    { day: "2011-11-21" },
    { day: "2011-11-28", s0: 7 },
  ]);
});

test("여러 품목의 주별 값은 품목마다 다른 선이다", () => {
  const chart = line(
    chartOf(table(["sku", "week_start", "sold_units"], ["A", "2011-11-21", 1], ["B", "2011-11-21", 2], ["A", "2011-11-28", 3], ["B", "2011-11-28", 4])),
  );
  expect(chart.names).toEqual(["A", "B"]);
  expect(chart.points(2)).toEqual([
    { day: "2011-11-21", s0: 1, s1: 2 },
    { day: "2011-11-28", s0: 3, s1: 4 },
  ]);
});

test("서로 다른 품목의 날짜를 한 선으로 잇지 않는다", () => {
  const chart = chartOf(table(["sku", "week_start", "sold_units"], ["A", "2011-11-21", 1], ["B", "2011-11-28", 2]));
  expect(chart).toMatchObject({ kind: "bar", names: ["A", "B"] });
});

const days = ["2011-11-21", "2011-11-28"];
test.each([
  ["한 행", table(["sku", "sold_units"], ["A", 1])],
  ["숫자가 없음", table(["sku", "first_sale_week"], ["A", days[0]], ["B", days[1]])],
  ["이름이 없음", table(["sold_units"], [1], [2])],
  ["선이 너무 많음", table(["sku", "week_start", "units"], ...["A", "B", "C", "D", "E"].flatMap((sku) => days.map((day) => [sku, day, 1])))],
  ["빈 결과", table(["sku", "sold_units"])],
])("차트로 그리지 않는다: %s", (_, input) => expect(chartOf(input)).toBeNull());
