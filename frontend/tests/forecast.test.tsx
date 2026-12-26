import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import ForecastPage from "@/app/(main)/forecast/page";
import { Shell } from "@/components/shell";
import type { Schemas } from "@/lib/api";
import { addDays } from "@/lib/format";
import { address, go } from "./navigation";
import { ALL, failure, json, PRODUCT_B, PRODUCTS, serve, STAFF } from "./server";

vi.mock("next/navigation", () => import("./navigation"));
beforeEach(() => go("/forecast?sku=B"));

const metrics = (mae: number, wape: number | null, bias: number | null) => ({ mae, wape, bias, clipped: 0 });
const ACTIVE: Schemas["ComparedModel"] = {
  run_id: 12,
  algorithm: "moving_avg_4w",
  selection_role: "baseline_candidate",
  is_eligible: true,
  is_active: true,
  validation: metrics(200, 0.569, 0.022),
  test: metrics(218.64, 0.53, -0.008),
};
const other = (run_id: number, algorithm: string, more: Partial<Schemas["ComparedModel"]>) => ({
  ...ACTIVE,
  run_id,
  algorithm,
  is_active: false,
  is_eligible: false,
  ...more,
});
const MODEL: Schemas["ActiveModel"] = {
  run_id: 12,
  algorithm: "moving_avg_4w",
  target_week: "2011-12-05",
  forecasts: [
    { target_week: "2011-11-21", predicted_units: 26.5 },
    { target_week: "2011-11-28", predicted_units: 30 },
    { target_week: "2011-12-05", predicted_units: 1120.25 },
  ],
  comparison: [
    other(11, "naive_last_week", { selection_role: null, test: metrics(1, null, null) }),
    ACTIVE,
    other(13, "lightgbm", { selection_role: null }),
    other(14, "xgboost", { selection_role: "ml_candidate", test: metrics(221.72, 0.537, -0.221) }),
  ],
};
const PRODUCT: Schemas["ProductDetail"] = {
  ...PRODUCT_B,
  model: MODEL,
  inventory: { snapshot_date: "2011-12-04", available_units: 70, inbound_units: 30, safety_stock: 20, is_virtual: true },
};
const PREVIEW: Schemas["Preview"] = {
  review_id: 5,
  sku: "B",
  product_name: "NAME B",
  run_id: 12,
  anchor_date: "2011-12-04",
  target_week: "2011-12-05",
  predicted_units: 1120.25,
  available_units: 70,
  inbound_units: 30,
  safety_stock: 20,
  suggested_order_units: 1041,
  is_virtual: true,
};
type Answers = Parameters<typeof serve>[0];
const FORECAST: Answers = { ...ALL, "/api/products/B": [200, PRODUCT], "/api/replenishment/preview": [200, PREVIEW] };
const withModel = (model: Partial<Schemas["ActiveModel"]>): Answers => ({
  ...FORECAST,
  "/api/products/B": [200, { ...PRODUCT, model: { ...MODEL, ...model } }],
});

function open(answers = FORECAST) {
  const requests = serve(answers);
  render(
    <Shell>
      <ForecastPage />
    </Shell>,
  );
  return requests;
}
const ready = () => screen.findByRole("heading", { name: "판매량 예측과 재고 검토" });
const card = (name: string) => within(screen.getByRole("region", { name }));
const kpi = (label: string) => screen.getByText(label).parentElement?.textContent;
const cells = (row: HTMLElement) => [...row.children].map((cell) => cell.textContent);
const input = (label: string) => screen.getByLabelText<HTMLInputElement>(label);
const calculate = () => userEvent.click(screen.getByRole("button", { name: "발주 검토량 계산" }));
const result = () => card("재고와 발주 검토").getByRole("status").textContent;
const previews = (requests: ReturnType<typeof serve>) => requests.filter(({ url }) => url === "/api/replenishment/preview");

test("예측 대상 주와 채택 모델을 보여준다", async () => {
  open();
  await ready();
  expect(kpi("다음 주 예상 판매량")).toBe("다음 주 예상 판매량1,120.25개예측 대상 주 2011-12-05 ~ 2011-12-11");
  expect(kpi("이번 주 판매량")).toBe("이번 주 판매량29개2011-11-28 ~ 2011-12-04");
  expect(kpi("채택 모델")).toBe("채택 모델4주 이동평균run_id 12");
  expect(screen.getByRole("link", { name: "판매량 예측·재고 검토" }).getAttribute("aria-current")).toBe("page");
});

test("실제와 예측을 주마다 나란히 보여주고 없는 값은 비운다", async () => {
  open();
  await ready();
  await userEvent.click(screen.getByRole("button", { name: "표로 보기" }));
  const rows = card("실제와 예측 추이").getAllByRole("row").map(cells);
  expect(rows).toHaveLength(32); // 머리글, 판매 30주, 예측 대상 주
  expect(rows.slice(0, 5)).toEqual([
    ["주 시작일", "실제 판매량", "예측 판매량"],
    ["2011-12-05 (예측 대상 주)", "–", "1,120.25"],
    ["2011-11-28", "29", "30"],
    ["2011-11-21", "28", "26.5"],
    ["2011-11-14", "27", "–"],
  ]);
});

test("후보 모델의 지표와 채택 여부를 보여준다", async () => {
  open();
  await ready();
  const rows = card("후보 모델 비교").getAllByRole("row").slice(2).map(cells);
  const validation = ["200.0개", "56.9%", "+2.2%"];
  expect(rows).toEqual([
    ["직전 주 판매량 run_id 11", "–", ...validation, "1.0개", "계산 불가", "계산 불가", "후보 아님"],
    ["4주 이동평균 run_id 12", "기준 후보", ...validation, "218.6개", "53.0%", "−0.8%", "채택 중"],
    ["LightGBM run_id 13", "–", ...validation, "218.6개", "53.0%", "−0.8%", "후보 아님"],
    ["XGBoost run_id 14", "ML 후보", ...validation, "221.7개", "53.7%", "−22.1%", "자격 미달"],
  ]);
});

test.each([
  [-0.1001, true],
  [-0.1, false],
  [0.5, false],
  [null, false],
])("채택 모델의 테스트 Bias가 %s이면 과소예측 경고는 %s", async (bias, warned) => {
  // 채택하지 않은 모델이나 검증 구간의 Bias로 판단하지 않는다
  const active = { ...ACTIVE, validation: metrics(1, 1, warned ? 0.3 : -0.3), test: metrics(1, 1, bias) };
  open(withModel({ comparison: MODEL.comparison.map((run) => (run.is_active ? active : run)) }));
  await ready();
  expect(screen.queryByText("과소예측 경향.") !== null).toBe(warned);
});

test("가상 재고를 미리 넣고, 계산식과 함께 결과를 보여준다", async () => {
  const requests = open();
  await ready();
  const review = card("재고와 발주 검토");
  expect(review.getByText("가상 데이터")).toBeTruthy();
  expect(review.getByText("실제 발주가 아님")).toBeTruthy();
  expect(["가상 판매 가능 재고", "가상 입고 예정량", "가상 안전재고"].map((label) => input(label).value)).toEqual(["70", "30", "20"]);
  expect(result()).toBe("");
  expect(previews(requests)).toHaveLength(0); // 기록이 남으므로 누르기 전에는 계산하지 않는다

  await calculate();
  await waitFor(() => expect(result()).toContain("발주 검토량 1,041개"));
  expect(result()).toContain("1,120.25 + 20 − 70 − 30 = 1,040.25 → 올려서 1,041");
  expect(result()).toContain("실제 발주가 아닙니다");
  expect(result()).toContain("검토 기록 5번. 예측 모델 run_id 12, 기준일 2011-12-04");
  const sent = previews(requests);
  expect(sent).toHaveLength(1);
  // 서버는 예측값을 함께 보내면 거절한다
  expect(JSON.parse(String(sent[0].init?.body))).toEqual({ sku: "B", available_units: 70, inbound_units: 30, safety_stock: 20 });
});

test.each([
  [{ predicted_units: 120, suggested_order_units: 40 }, "120 + 20 − 70 − 30 = 40가상"],
  [{ predicted_units: 10.5, suggested_order_units: 0 }, "10.5 + 20 − 70 − 30 = −69.5 → 0보다 작아 0"],
  [{ predicted_units: 80.1, suggested_order_units: 1 }, "80.1 + 20 − 70 − 30 = 0.1 → 올려서 1"],
])("계산식의 마지막 단계를 값에 맞게 설명한다 %#", async (values, text) => {
  open({ ...FORECAST, "/api/replenishment/preview": [200, { ...PREVIEW, ...values }] });
  await ready();
  await calculate();
  await waitFor(() => expect(result()).toContain(text));
});

test("입력을 고치면 앞의 결과를 지운다", async () => {
  const requests = open();
  await ready();
  await calculate();
  await waitFor(() => expect(result()).toContain("1,041개"));
  await userEvent.clear(input("가상 안전재고"));
  expect(result()).toBe("");
  await userEvent.type(input("가상 안전재고"), "0{Enter}");
  await waitFor(() => expect(previews(requests)).toHaveLength(2));
  expect(JSON.parse(String(previews(requests)[1].init?.body)).safety_stock).toBe(0);
});

test("계산하는 동안 입력을 고치면 늦게 온 결과를 버린다", async () => {
  const late: ((response: Response) => void)[] = [];
  open({ ...FORECAST, "/api/replenishment/preview": () => new Promise((resolve) => late.push(resolve)) });
  await ready();
  await calculate();
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "계산하는 중" }).disabled).toBe(true);
  await userEvent.type(input("가상 안전재고"), "5");
  await act(async () => late[0](json(200, PREVIEW)));
  expect(result()).toBe("");
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "발주 검토량 계산" }).disabled).toBe(false);
});

test.each([["빈 값", ""], ["음수", "-1"], ["소수", "1.5"], ["너무 큰 수", "10000001"]])("%s은 보내지 않는다", async (_, value) => {
  const requests = open();
  await ready();
  await userEvent.clear(input("가상 입고 예정량"));
  if (value) await userEvent.type(input("가상 입고 예정량"), value);
  await calculate();
  expect(input("가상 입고 예정량").validity.valid).toBe(false);
  expect(previews(requests)).toHaveLength(0);
});

test("계산에 실패하면 이유를 보여주고 다시 계산할 수 있다", async () => {
  const answers: Answers = { ...FORECAST, "/api/replenishment/preview": [500, failure("INTERNAL_ERROR", "서버 오류")] };
  open(answers);
  await ready();
  await calculate();
  expect((await screen.findByRole("alert")).textContent).toBe("서버 오류");
  answers["/api/replenishment/preview"] = [200, PREVIEW];
  await calculate();
  await waitFor(() => expect(result()).toContain("1,041개"));
  expect(screen.queryByRole("alert")).toBeNull();
});

test("계산하는 중에 로그인이 풀리면 로그인 화면으로 보낸다", async () => {
  open({ ...FORECAST, "/api/replenishment/preview": [401, failure("UNAUTHENTICATED")] });
  await ready();
  await calculate();
  await waitFor(() => expect(address()).toBe("/login"));
});

test("가상 재고가 없는 품목은 빈칸에서 시작한다", async () => {
  open({ ...FORECAST, "/api/products/B": [200, { ...PRODUCT, inventory: null }] });
  await ready();
  expect(input("가상 판매 가능 재고").value).toBe("");
  expect(screen.getByText(/값을 직접 넣어야 합니다/)).toBeTruthy();
});

test.each([
  ["staff", "관리자가 모델을 채택하면"],
  ["admin", "모델을 학습하고 채택하면"],
] as const)("채택한 모델이 없으면 %s에게 발주 검토 보류를 알린다", async (role, text) => {
  open({ ...FORECAST, "/api/auth/me": [200, { ...STAFF, role }], "/api/products/B": [200, { ...PRODUCT, model: null }] });
  await ready();
  expect(card("발주 검토 보류").getByText(new RegExp(text))).toBeTruthy();
  expect(screen.queryByRole("button", { name: "발주 검토량 계산" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "표로 보기" }));
  const rows = card("실제 판매량 추이").getAllByRole("row").map(cells); // 판매 기록은 그대로 볼 수 있다
  expect(rows.slice(0, 2)).toEqual([["주 시작일", "실제 판매량"], ["2011-11-28", "29"]]);
});

test("보는 동안 채택 모델이 없어지면 발주 검토를 보류한다", async () => {
  const answers: Answers = { ...FORECAST, "/api/replenishment/preview": [409, failure("NO_ACTIVE_MODEL")] };
  open(answers);
  await ready();
  answers["/api/products/B"] = [200, { ...PRODUCT, model: null }];
  await calculate();
  expect(await screen.findByRole("heading", { name: "발주 검토 보류" })).toBeTruthy();
});

test("보는 동안 채택 모델이 바뀌면 화면의 예측도 새 모델로 바꾼다", async () => {
  const answers: Answers = { ...FORECAST, "/api/replenishment/preview": [200, { ...PREVIEW, run_id: 14, predicted_units: 900 }] };
  open(answers);
  await ready();
  answers["/api/products/B"] = withModel({
    run_id: 14,
    algorithm: "xgboost",
    forecasts: [{ target_week: "2011-12-05", predicted_units: 900 }],
  })["/api/products/B"];
  await calculate();
  await waitFor(() => expect(kpi("채택 모델")).toBe("채택 모델XGBoostrun_id 14"));
  expect(kpi("다음 주 예상 판매량")).toContain("900개");
  expect(result()).toContain("run_id 14"); // 방금 계산한 결과는 남는다
});

test("품목을 고르지 않았으면 첫 품목을 보여주고, 고르면 주소와 재고가 함께 바뀐다", async () => {
  go("/forecast");
  const first = { ...PRODUCT, ...PRODUCTS[0], inventory: { ...PRODUCT.inventory!, available_units: 999 } };
  open({ ...FORECAST, "/api/products/A": [200, first] });
  await ready();
  expect(screen.getByLabelText<HTMLSelectElement>("품목").value).toBe("A");
  await calculate();
  await waitFor(() => expect(result()).not.toBe(""));
  await userEvent.selectOptions(screen.getByLabelText("품목"), "B");
  expect(address()).toBe("/forecast?sku=B");
  await waitFor(() => expect(input("가상 판매 가능 재고").value).toBe("70"));
  expect(result()).toBe(""); // 이전 품목의 결과가 남으면 안 된다
});

test("새 품목을 불러오는 동안에는 이전 품목을 계산할 수 없다", async () => {
  open({ ...FORECAST, "/api/products/C": () => new Promise(() => {}) });
  await ready();
  expect(document.querySelector(".content")?.hasAttribute("inert")).toBe(false);
  await userEvent.selectOptions(screen.getByLabelText("품목"), "C");
  expect(document.querySelector(".content")?.hasAttribute("inert")).toBe(true);
  expect(document.querySelector(".content")?.getAttribute("aria-busy")).toBe("true");
});

test("없는 품목이면 이유를 알려주고 첫 품목으로 돌아갈 수 있다", async () => {
  go("/forecast?sku=NONE");
  open({ ...FORECAST, "/api/products/A": [200, { ...PRODUCT, ...PRODUCTS[0] }], "/api/products/NONE": [404, failure("PRODUCT_NOT_FOUND", "분석 대상 품목이 아닙니다.")] });
  expect((await screen.findByRole("alert")).textContent).toContain("분석 대상 품목이 아닙니다.");
  await userEvent.click(screen.getByRole("button", { name: "첫 품목 보기" }));
  await ready();
  expect(address()).toBe("/forecast");
});

test("여러 요청이 함께 실패해도 한 번만 다시 시도하면 상단까지 돌아온다", async () => {
  const down: [number, unknown] = [503, failure("DATABASE_UNAVAILABLE", "DB 멈춤")];
  const answers: Answers = { ...FORECAST, "/api/dashboard": down, "/api/products": down, "/api/products/B": down };
  const requests = open(answers);
  await screen.findByRole("alert");
  await waitFor(() => expect(requests).toHaveLength(4));
  Object.assign(answers, FORECAST);
  await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
  await ready();
  await waitFor(() => expect(screen.getByRole("list", { name: "데이터 기준" }).textContent).toContain("2011-12-04"));
});

test("판매 데이터가 없으면 할 일을 알려준다", async () => {
  go("/forecast");
  open({ ...FORECAST, "/api/products": [200, []] });
  expect(await screen.findByRole("heading", { name: "아직 판매 데이터가 없습니다" })).toBeTruthy();
});

test("예측 대상 주는 이번 주 바로 다음 주다", () => {
  expect(addDays(PRODUCT.anchor_date, 1)).toBe(MODEL.target_week); // 시험 자료가 실제 규칙과 어긋나지 않게 한다
});
