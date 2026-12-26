import type { Schemas } from "@/lib/api";
import { addDays, weeksBetween } from "@/lib/format";

const RECENT = [4, 12, 26];

type Props = {
  available: Schemas["Weeks"];
  query: { start_week?: string; end_week?: string };
  products: Schemas["Product"][];
  sku: string | null;
  onChange: (next: { start?: string; end?: string; sku?: string }) => void;
};

/** 주 단위 데이터라 월요일만 고를 수 있게 달력 대신 목록을 쓴다. */
export function Filters({ available, query, products, sku, onChange }: Props) {
  const first = available.start_week;
  const last = available.end_week;
  const start = query.start_week ?? first;
  const end = query.end_week ?? last;
  const weeks = weeksBetween(first, last);
  const presets = [
    ...RECENT.filter((count) => count < weeks.length).map((count) => ({
      label: `최근 ${count}주`,
      start: addDays(last, -7 * (count - 1)),
    })),
    { label: "전체 기간", start: first },
  ];

  function select(nextStart: string, nextEnd: string) {
    // 전체 기간은 주소에 적지 않는다. 데이터가 늘어도 계속 전체를 보여준다.
    const all = nextStart === first && nextEnd === last;
    onChange({ start: all ? "" : nextStart, end: all ? "" : nextEnd });
  }

  return (
    <div className="filters" role="group" aria-label="조회 조건">
      <div className="segmented" role="group" aria-label="기간">
        {presets.map((preset) => (
          <button
            key={preset.label}
            type="button"
            aria-pressed={start === preset.start && end === last}
            onClick={() => select(preset.start, last)}
          >
            {preset.label}
          </button>
        ))}
      </div>
      <label>
        시작 주
        <select value={start} onChange={({ target }) => select(target.value, target.value > end ? target.value : end)}>
          {weeks.map((week) => (
            <option key={week}>{week}</option>
          ))}
        </select>
      </label>
      <label>
        끝 주
        <select value={end} onChange={({ target }) => select(target.value < start ? target.value : start, target.value)}>
          {weeks.map((week) => (
            <option key={week}>{week}</option>
          ))}
        </select>
      </label>
      <label className="grow">
        품목
        <select value={sku ?? ""} onChange={({ target }) => onChange({ sku: target.value })}>
          <option value="">전체 {products.length}개 품목</option>
          {products.map((product) => (
            <option key={product.sku} value={product.sku}>
              {product.sku} {product.product_name}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
