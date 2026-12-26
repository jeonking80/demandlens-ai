import { vi } from "vitest";
import type { Schemas } from "@/lib/api";
import { addDays } from "@/lib/format";

/** 가짜 서버. 주소마다 `[상태, 본문]`을 정하고, 받은 요청을 차례로 적는다. 정하지 않은 주소는 404다. */
export function serve(answers: Record<string, [number, unknown] | ((init?: RequestInit) => Promise<Response>)>) {
  const requests: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    requests.push({ url, init });
    const answer = answers[url] ?? answers[url.split("?")[0]] ?? [404, { error: { code: "NOT_FOUND", message: url } }];
    return typeof answer === "function" ? answer(init) : json(...answer);
  });
  return requests;
}

export const json = (status: number, body: unknown) =>
  new Response(status === 204 ? null : JSON.stringify(body), { status });

export const failure = (code: string, message = code) => ({ error: { code, message } });

export const STAFF: Schemas["User"] = { username: "staff", role: "staff" };
export const ADMIN: Schemas["User"] = { username: "admin", role: "admin" };

const WEEKS = Array.from({ length: 30 }, (_, index) => addDays("2011-05-09", index * 7));
const change = (sku: string, now: number, before: number): Schemas["ProductChange"] => ({
  sku,
  product_name: `NAME ${sku}`,
  sold_units: now,
  previous_units: before,
  change_units: now - before,
  change_pct: before ? Math.round(((now - before) / before) * 1000) / 10 : null,
});

export const DASHBOARD: Schemas["Dashboard"] = {
  anchor_date: "2011-12-04",
  currency: "GBP",
  product_count: 50,
  available_weeks: { start_week: WEEKS[0], end_week: WEEKS[29] },
  period: { start_week: WEEKS[0], end_week: WEEKS[29] },
  totals: { sold_units: 123_456, gross_sales_gbp: 98_765.4, return_units: 321 },
  this_week: {
    week_start: "2011-11-28",
    sold_units: 2_000,
    gross_sales_gbp: 1,
    return_units: 1,
    previous_units: 2_500,
    change_pct: -20,
  },
  weekly: WEEKS.map((week_start) => ({ week_start, sold_units: 100, gross_sales_gbp: 200.4, return_units: 3 })),
  top_products: [
    { sku: "A", product_name: "NAME A", sold_units: 900, gross_sales_gbp: 10 },
    { sku: "B", product_name: "NAME B", sold_units: 450, gross_sales_gbp: 20 },
  ],
  changes: [change("A", 150, 100), change("B", 7, 0), change("SAME", 5, 5), change("C", 90, 100), change("D", 30, 100)],
};

export const PRODUCTS: Schemas["Product"][] = ["A", "B", "C", "D", "SAME"].map((sku) => ({
  sku,
  product_name: `NAME ${sku}`,
}));

export const PRODUCT_B: Schemas["ProductDetail"] = {
  ...PRODUCTS[1],
  anchor_date: "2011-12-04",
  currency: "GBP",
  history: WEEKS.map((week_start, index) => ({ week_start, sold_units: index, gross_sales_gbp: 2, return_units: 1 })),
  model: null,
  inventory: null,
};

export const ALL = {
  "/api/auth/me": [200, STAFF],
  "/api/dashboard": [200, DASHBOARD],
  "/api/products": [200, PRODUCTS],
  "/api/products/B": [200, PRODUCT_B],
} satisfies Parameters<typeof serve>[0];
