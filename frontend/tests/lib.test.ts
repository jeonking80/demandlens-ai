import { expect, test, vi } from "vitest";
import { type ApiError, request, urlOf } from "@/lib/api";
import { addDays, gbp, percent, short, signed, units, weeksBetween } from "@/lib/format";
import { serve } from "./server";

test("주소의 변수와 조회 조건을 채운다", () => {
  expect(urlOf("/api/products/{sku}", { path: { sku: "a/b ?" } })).toBe("/api/products/a%2Fb%20%3F");
  expect(urlOf("/api/dashboard", { query: { start_week: "2011-05-02", end_week: undefined } })).toBe(
    "/api/dashboard?start_week=2011-05-02",
  );
  expect(urlOf("/api/dashboard")).toBe("/api/dashboard");
});

test("서버의 오류 코드와 문구를 그대로 전한다", async () => {
  serve({ "/x": [409, { error: { code: "JOB_ALREADY_ACTIVE", message: "이미 실행 중" } }] });
  await expect(request("/x")).rejects.toMatchObject({ status: 409, code: "JOB_ALREADY_ACTIVE", message: "이미 실행 중" });
});

test("백엔드가 꺼져 JSON이 아닌 오류가 와도 알아볼 수 있는 문구를 낸다", async () => {
  serve({ "/x": async () => new Response("Internal Server Error", { status: 500 }) });
  const error = await request("/x").catch((error: ApiError) => error) as ApiError;
  expect(error).toMatchObject({ status: 500, code: "UNEXPECTED" });
  expect(error.message).toContain("서버에 연결할 수 없습니다");
});

test("네트워크가 끊겨도 같은 종류의 오류다", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
  await expect(request("/x")).rejects.toMatchObject({ status: 0, code: "NETWORK" });
});

test("수와 증감률의 표시", () => {
  expect([units(1234), gbp(98_765.4), short(9_999), short(12_000)]).toEqual(["1,234개", "£98,765", "9,999", "1.2만"]);
  expect([signed(50), signed(-1_500), signed(0)]).toEqual(["+50", "−1,500", "0"]);
  expect([percent(12.34), percent(-20), percent(0), percent(null)]).toEqual(["+12.3%", "−20.0%", "0.0%", "계산 불가"]);
});

test("주 계산은 달과 해, 서머타임을 넘어도 맞다", () => {
  expect(addDays("2010-12-27", 7)).toBe("2011-01-03");
  expect(addDays("2011-11-28", -77)).toBe("2011-09-12");
  const weeks = weeksBetween("2010-12-06", "2011-11-28");
  expect([weeks.length, weeks[0], weeks[51]]).toEqual([52, "2010-12-06", "2011-11-28"]);
});
