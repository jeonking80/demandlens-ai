import { expect, test } from "@playwright/test";
import { startFakeLlm } from "./fake-llm";
import { login, openMenu } from "./session";

const QUESTION = "이번 주 거래 원본을 보여줘";
const SQL = "SELECT * FROM public.sales_lines";

let stopLlm: () => Promise<void>;
test.beforeAll(async () => {
  stopLlm = await startFakeLlm({ [QUESTION]: SQL });
});
test.afterAll(() => stopLlm?.());

test("담당자는 운영 화면과 API를 쓸 수 없다", async ({ page }) => {
  await login(page, "staff");
  await expect(page.getByRole("link", { name: "AI 검증·운영" })).toHaveCount(0);
  await page.goto("/ops");
  await expect(page.getByRole("heading", { name: "관리자만 볼 수 있는 화면입니다" })).toBeVisible();
  for (const path of ["imports", "model-runs", "evaluations", "query-runs"]) {
    expect((await page.request.get(`/api/admin/${path}`)).status()).toBe(403);
  }
});

test("막은 SQL은 이유를 보여주고 차단 로그에 남는다", async ({ page }) => {
  await login(page, "admin");
  await openMenu(page, "AI 데이터 분석");
  await page.getByRole("textbox", { name: "질문" }).fill(QUESTION);
  await page.getByRole("button", { name: "질문하기" }).click();
  await expect(page.locator(".refusal")).toContainText("public.sales_lines");
  await openMenu(page, "AI 검증·운영");
  const latest = page.getByRole("table", { name: "SQL 차단 로그" }).getByRole("row").nth(1);
  await expect(latest).toContainText(QUESTION);
  await expect(latest).toContainText("허용하지 않는 테이블");
  await expect(latest).toContainText("0회");
});

test("모든 화면에서 콘솔 오류가 없다", async ({ page }) => {
  const errors = await login(page, "admin");
  for (const name of ["AI 데이터 분석", "판매량 예측·재고 검토", "AI 검증·운영", "판매 대시보드"]) {
    await openMenu(page, name);
    await expect(page.locator("main h1")).toBeVisible();
    await page.waitForLoadState("networkidle");
  }
  expect(errors).toEqual([]);
});
