import { expect, type Page } from "@playwright/test";

/** 로그인한 뒤 대시보드에서 시작한다. 돌려준 목록에는 그때부터 생긴 콘솔 오류가 쌓인다. */
export async function login(page: Page, role: "staff" | "admin"): Promise<string[]> {
  const errors: string[] = [];
  page.on("console", (message) => message.type() === "error" && errors.push(message.text()));
  page.on("pageerror", (error) => errors.push(String(error)));
  const name = role.toUpperCase();
  await page.goto("/");
  await page.getByLabel("아이디").fill(process.env[`${name}_USERNAME`]!);
  await page.getByLabel("비밀번호").fill(process.env[`${name}_PASSWORD`]!);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page.getByText("이번 주 판매량"), "먼저 관리자로 데이터를 적재하세요").toBeVisible();
  return errors;
}

export const openMenu = (page: Page, name: string) =>
  page.getByRole("navigation", { name: "주 메뉴" }).getByRole("link", { name }).click();
