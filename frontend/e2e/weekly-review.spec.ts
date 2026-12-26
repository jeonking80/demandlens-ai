import { expect, test } from "@playwright/test";
import { startFakeLlm } from "./fake-llm";
import { login, openMenu } from "./session";

const QUESTION = "이번 주 판매량이 지난주보다 20% 이상 증가한 품목을 보여줘";
const SQL = `WITH before AS (SELECT sku, sold_units FROM analytics.weekly_sales WHERE week_start = '2011-11-21'),
now AS (SELECT sku, product_name, sold_units FROM analytics.weekly_sales WHERE week_start = '2011-11-28')
SELECT now.sku, now.product_name, before.sold_units AS last_week_units, now.sold_units AS this_week_units
FROM now JOIN before ON before.sku = now.sku
WHERE before.sold_units > 0 AND now.sold_units >= before.sold_units * 1.2
ORDER BY now.sold_units - before.sold_units DESC, now.sku`;

let stopLlm: () => Promise<void>;
test.beforeAll(async () => {
  stopLlm = await startFakeLlm({ [QUESTION]: SQL });
});
test.afterAll(() => stopLlm?.());

const number = (text: string) => Number(text.replace(/[^\d.]/g, ""));

/** 기획서 2.1의 주간 발주 검토 1–7번. */
test("담당자가 판매 현황에서 시작해 발주 검토량까지 계산한다", async ({ page }) => {
  const errors = await login(page, "staff");

  // 1. 이번 주 판매 현황과 지난주 대비 증가 품목
  await expect(page.getByRole("list", { name: "데이터 기준" })).toContainText("기준일 2011-12-04");
  const growing = page.getByRole("region", { name: "전주 대비 증감 품목" }).getByRole("row").nth(1);
  const sku = (await growing.locator(".sku").innerText()).trim();

  // 2–3. 질문하면 LLM이 만든 SQL을 검증하고 조회한다
  await openMenu(page, "AI 데이터 분석");
  await page.getByRole("textbox", { name: "질문" }).fill(QUESTION);
  await expect(page.getByRole("radio", { name: /14B/ })).toBeChecked();
  await page.getByRole("button", { name: "질문하기" }).click();

  // 4. 결과 표와 차트, 적용 기간, 집계 기준, SQL. 증가량이 가장 많은 품목은 대시보드와 같다
  const answer = page.getByRole("region", { name: QUESTION });
  await expect(answer.getByRole("row").nth(1)).toContainText(sku);
  await expect(answer.locator(".result-chart")).toBeVisible();
  await expect(answer).toContainText("2011-11-21");
  await expect(answer).toContainText("FROM analytics.weekly_sales");

  // 5. 그 품목의 판매 추이와 다음 주 예측
  await openMenu(page, "판매량 예측·재고 검토");
  await page.getByRole("combobox").selectOption(sku);
  await expect(page.locator("#review-title + p")).toContainText(sku);
  await expect(page.locator(".recharts-line-curve")).toHaveCount(2);
  await expect(page.getByText("예측 대상 주 2011-12-05 ~ 2011-12-11")).toBeVisible();
  const predicted = number(await page.locator(".kpis .value").first().innerText());

  // 6. 모델 4개의 성능과 채택 모델
  const models = page.getByRole("region", { name: "후보 모델 비교" });
  for (const name of ["직전 주 판매량", "4주 이동평균", "LightGBM", "XGBoost"]) await expect(models).toContainText(name);
  await expect(models.getByText("채택 중")).toHaveCount(1);

  // 7. 가상 재고를 넣어 발주 검토량을 계산한다. 화면과 따로 계산한 값과 같아야 한다
  const review = page.getByRole("region", { name: "재고와 발주 검토" });
  await expect(review).toContainText("실제 발주가 아님");
  await review.getByLabel("가상 판매 가능 재고").fill("7");
  await review.getByLabel("가상 입고 예정량").fill("3");
  await review.getByLabel("가상 안전재고").fill("20");
  await review.getByRole("button", { name: "발주 검토량 계산" }).click();
  const suggested = Math.max(0, Math.ceil(Math.round((predicted + 20 - 7 - 3) * 100) / 100));
  await expect(review.getByRole("status")).toContainText(`발주 검토량 ${suggested.toLocaleString("ko-KR")}개`);
  await expect(review.getByRole("status")).toContainText("기준일 2011-12-04");

  expect(errors).toEqual([]);
});
