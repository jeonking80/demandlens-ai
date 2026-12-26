import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import DashboardPage from "@/app/(main)/dashboard/page";
import { Shell } from "@/components/shell";
import { address, go } from "./navigation";
import { ALL, DASHBOARD, failure, json, serve, STAFF } from "./server";

vi.mock("next/navigation", () => import("./navigation"));
beforeEach(() => go("/dashboard"));

function open(answers: Parameters<typeof serve>[0] = ALL) {
  const requests = serve(answers);
  render(
    <Shell>
      <DashboardPage />
    </Shell>,
  );
  return requests;
}
const ready = () => screen.findByRole("heading", { name: "판매 대시보드" });
const notice = () => screen.getByRole("list", { name: "데이터 기준" }).textContent;
const kpi = (label: string) => screen.getByText(label).parentElement?.textContent;
const card = (name: RegExp) => within(screen.getByRole("region", { name }));
const productsIn = (name: RegExp) =>
  card(name)
    .getAllByRole("button")
    .filter((button) => button.className === "product")
    .map((button) => button.textContent);

test("KPI와 데이터 기준을 보여준다", async () => {
  open();
  await ready();
  expect(notice()).toBe("기준일 2011-12-04통화 GBP공개 과거 데이터분석 대상 50개 품목 기준");
  expect(kpi("이번 주 판매량")).toContain("2,000개▼ −500 (−20.0%) 지난주 2,500개2011-11-28 주");
  expect(kpi("기간 판매량")).toContain("123,456개");
  expect(kpi("기간 판매액")).toContain("£98,765");
  expect(kpi("기간 반품 수량")).toContain("321개");
});

test("불러오는 동안 표시한다", async () => {
  open({ ...ALL, "/api/dashboard": () => new Promise(() => {}) });
  expect(await screen.findByRole("status")).toBeTruthy();
  await waitFor(() => expect(screen.getByText("staff · 담당자")).toBeTruthy());
  expect(screen.getByRole("status").textContent).toBe("불러오는 중입니다");
  expect(notice()).toContain("공개 과거 데이터");
});

test.each([
  ["staff", "관리자가 판매 데이터를 적재하면"],
  ["admin", "원본 파일을 적재하면"],
] as const)("데이터가 없으면 %s에게 할 일을 알려준다", async (role, text) => {
  open({ ...ALL, "/api/auth/me": [200, { ...STAFF, role }], "/api/dashboard": [404, failure("NO_SALES_DATA")] });
  await screen.findByRole("heading", { name: "아직 판매 데이터가 없습니다" });
  expect(screen.getByText(new RegExp(text))).toBeTruthy();
  await waitFor(() => expect(notice()).toContain("기준일 데이터 없음통화 GBP공개 과거 데이터"));
});

test("오류가 나면 이유를 보여주고 다시 시도한다", async () => {
  const answers: Parameters<typeof serve>[0] = { ...ALL, "/api/dashboard": [500, failure("INTERNAL_ERROR", "서버 오류")] };
  open(answers);
  expect((await screen.findByRole("alert")).textContent).toContain("서버 오류");
  expect(notice()).toContain("공개 과거 데이터");
  answers["/api/dashboard"] = ALL["/api/dashboard"];
  await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
  await ready();
  await waitFor(() => expect(notice()).toContain("기준일 2011-12-04")); // 상단 표시도 함께 돌아온다
});

test("여러 요청이 함께 실패해도 한 번만 다시 시도하면 된다", async () => {
  const down: [number, unknown] = [503, failure("DATABASE_UNAVAILABLE", "DB 멈춤")];
  const answers: Parameters<typeof serve>[0] = {
    ...ALL,
    "/api/dashboard": down,
    "/api/products": down,
    "/api/products/B": down,
  };
  go("/dashboard?sku=B");
  const requests = open(answers);
  await screen.findByRole("alert");
  await waitFor(() => expect(requests).toHaveLength(5)); // 로그인 확인, 상단 표시, 화면의 요청 3개
  Object.assign(answers, ALL);
  await userEvent.click(screen.getByRole("button", { name: "다시 시도" }));
  await ready();
  expect(screen.queryByRole("alert")).toBeNull();
});

test("로그인하지 않았으면 로그인 화면으로 보낸다", async () => {
  open({ "/api/auth/me": [401, failure("UNAUTHENTICATED")] });
  await waitFor(() => expect(address()).toBe("/login"));
  expect(screen.queryByRole("heading", { name: "판매 대시보드" })).toBeNull();
});

test("보는 중에 로그인이 풀려도 로그인 화면으로 보낸다", async () => {
  const answers: Parameters<typeof serve>[0] = { ...ALL };
  open(answers);
  await ready();
  answers["/api/dashboard"] = [401, failure("UNAUTHENTICATED")];
  await userEvent.click(screen.getByRole("button", { name: "최근 4주" }));
  await waitFor(() => expect(address()).toBe("/login"));
});

test("기간을 고르면 주소와 요청이 함께 바뀐다", async () => {
  const requests = open();
  await ready();
  expect(screen.getByRole("button", { name: "전체 기간" }).getAttribute("aria-pressed")).toBe("true");
  await userEvent.click(screen.getByRole("button", { name: "최근 4주" }));
  expect(address()).toBe("/dashboard?start=2011-11-07&end=2011-11-28");
  expect(requests.at(-1)?.url).toBe("/api/dashboard?start_week=2011-11-07&end_week=2011-11-28");
  expect(screen.getByRole("button", { name: "최근 4주" }).getAttribute("aria-pressed")).toBe("true");
  expect(screen.getByLabelText<HTMLSelectElement>("시작 주").value).toBe("2011-11-07");

  await userEvent.click(screen.getByRole("button", { name: "전체 기간" }));
  expect(address()).toBe("/dashboard");
});

test("시작 주가 끝 주보다 늦은 기간은 만들 수 없다", async () => {
  go("/dashboard?start=2011-06-06&end=2011-06-20");
  open();
  await ready();
  await userEvent.selectOptions(screen.getByLabelText("시작 주"), "2011-07-04");
  expect(address()).toBe("/dashboard?start=2011-07-04&end=2011-07-04");
  await userEvent.selectOptions(screen.getByLabelText("끝 주"), "2011-05-16");
  expect(address()).toBe("/dashboard?start=2011-05-16&end=2011-05-16");
});

test("늦게 온 이전 조건의 답은 버린다", async () => {
  const late: ((response: Response) => void)[] = [];
  const answers: Parameters<typeof serve>[0] = {
    ...ALL,
    "/api/dashboard?start_week=2011-11-07&end_week=2011-11-28": () => new Promise((resolve) => late.push(resolve)),
    "/api/dashboard?start_week=2011-09-12&end_week=2011-11-28": [
      200,
      { ...DASHBOARD, totals: { ...DASHBOARD.totals, sold_units: 1_212 } },
    ],
  };
  open(answers);
  await ready();
  await userEvent.click(screen.getByRole("button", { name: "최근 4주" }));
  expect(kpi("기간 판매량")).toContain("123,456개"); // 불러오는 동안 이전 값을 흐리게 남긴다
  expect(document.querySelector(".content")?.getAttribute("aria-busy")).toBe("true");
  await userEvent.click(screen.getByRole("button", { name: "최근 12주" }));
  await waitFor(() => expect(kpi("기간 판매량")).toContain("1,212개"));
  await act(async () => late[0](json(200, { ...DASHBOARD, totals: { ...DASHBOARD.totals, sold_units: 44 } })));
  expect(kpi("기간 판매량")).toContain("1,212개");
  expect(document.querySelector(".content")?.getAttribute("aria-busy")).toBe("false");
});

test("품목을 고르면 KPI와 추이가 그 품목으로 바뀐다", async () => {
  const period = { start_week: "2011-11-14", end_week: "2011-11-28" };
  open({ ...ALL, "/api/dashboard": [200, { ...DASHBOARD, period }] });
  await ready();
  await userEvent.selectOptions(screen.getByLabelText("품목"), "B");
  expect(address()).toBe("/dashboard?sku=B");
  await waitFor(() => expect(kpi("기간 판매량")).toContain("84개")); // 27 + 28 + 29
  expect(kpi("기간 판매액")).toContain("£6");
  expect(kpi("기간 반품 수량")).toContain("3개");
  expect(kpi("이번 주 판매량")).toContain("7개▲ +7 (계산 불가) 지난주 0개");
  expect(card(/판매량 추이/).getByText(/B NAME B/).textContent).toContain("3주");

  await userEvent.click(screen.getByRole("button", { name: "표로 보기" }));
  expect(card(/판매량 추이/).getAllByRole("row")).toHaveLength(4);
  await userEvent.selectOptions(screen.getByLabelText("품목"), "");
  await waitFor(() => expect(kpi("기간 판매량")).toContain("123,456개"));
});

test("품목을 불러오는 동안 화면을 비우지 않는다", async () => {
  open({ ...ALL, "/api/products/B": () => new Promise(() => {}) });
  await ready();
  await userEvent.selectOptions(screen.getByLabelText("품목"), "B");
  expect(kpi("기간 판매량")).toContain("123,456개");
  expect(document.querySelector(".content")?.getAttribute("aria-busy")).toBe("true");
});

test("전체를 보다가 품목을 고르면 불러오는 동안 전체가 남는다", async () => {
  open({ ...ALL, "/api/products/A": () => new Promise(() => {}) });
  await ready();
  await userEvent.selectOptions(screen.getByLabelText("품목"), "B");
  await waitFor(() => expect(kpi("기간 판매량")).toContain("435개"));
  await userEvent.selectOptions(screen.getByLabelText("품목"), "");
  await userEvent.selectOptions(screen.getByLabelText("품목"), "A");
  expect(kpi("기간 판매량")).toContain("123,456개"); // 앞서 본 B가 아니다
});

test.each([
  ["전체", "/dashboard"],
  ["아직 오지 않은 다른 품목", "/dashboard?sku=A"],
])("오류가 난 품목에서 %s(으)로 갔다가 돌아오면 이전 오류를 보여주지 않는다", async (_, elsewhere) => {
  const answers: Parameters<typeof serve>[0] = {
    ...ALL,
    "/api/products/A": () => new Promise(() => {}),
    "/api/products/B": [500, failure("INTERNAL_ERROR", "서버 오류")],
  };
  go("/dashboard?sku=B");
  open(answers);
  await screen.findByRole("alert");
  await act(async () => go(elsewhere));
  answers["/api/products/B"] = () => new Promise(() => {});
  await act(async () => go("/dashboard?sku=B"));
  expect(screen.queryByRole("alert")).toBeNull();
  await ready();
});

test("목록의 품목을 눌러도 선택된다", async () => {
  open();
  await ready();
  await userEvent.click(card(/판매량 상위/).getByRole("button", { name: "B NAME B" }));
  expect(address()).toBe("/dashboard?sku=B");
  expect(screen.getByLabelText<HTMLSelectElement>("품목").value).toBe("B");
});

test("없는 품목이 주소에 있으면 조건을 지우고 돌아올 수 있다", async () => {
  go("/dashboard?sku=NOPE");
  open({ ...ALL, "/api/products/NOPE": [404, failure("PRODUCT_NOT_FOUND", "분석 대상 품목이 아닙니다.")] });
  expect((await screen.findByRole("alert")).textContent).toContain("분석 대상 품목이 아닙니다.");
  await userEvent.click(screen.getByRole("button", { name: "조회 조건 지우기" }));
  await ready();
});

test("전주 대비 증감은 늘어난 품목, 줄어든 품목, 전체로 나눠 본다", async () => {
  open();
  await ready();
  const names = () => productsIn(/전주 대비/);
  expect(names()).toEqual(["A NAME A", "B NAME B"]);
  await userEvent.click(screen.getByRole("button", { name: "감소 상위 5개" }));
  expect(names()).toEqual(["D NAME D", "C NAME C"]);
  await userEvent.click(screen.getByRole("button", { name: "전체" }));
  expect(names()).toHaveLength(5);
});

test("늘어난 품목이 없으면 없다고 알려준다", async () => {
  open({ ...ALL, "/api/dashboard": [200, { ...DASHBOARD, changes: DASHBOARD.changes.slice(2) }] });
  await ready();
  expect(card(/전주 대비/).getByText("판매량이 늘어난 품목이 없습니다.")).toBeTruthy();
});

test("지표를 바꾸면 추이의 제목이 바뀌고 표에서 모든 값을 볼 수 있다", async () => {
  open();
  await ready();
  await userEvent.click(screen.getByRole("button", { name: "판매액" }));
  expect(screen.getByRole("heading", { name: "주별 판매액 추이" })).toBeTruthy();
  await userEvent.click(screen.getByRole("button", { name: "표로 보기" }));
  expect(card(/판매액 추이/).getAllByRole("row")[1].textContent).toBe("2011-05-09100£2003");
});

test("로그아웃하면 로그인 화면으로 가고, 실패하면 남는다", async () => {
  const answers: Parameters<typeof serve>[0] = { ...ALL, "/api/auth/logout": [500, failure("INTERNAL_ERROR")] };
  open(answers);
  await ready();
  await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
  expect((await screen.findByRole("alert")).textContent).toBe("로그아웃하지 못했습니다.");
  expect(address()).toBe("/dashboard");
  answers["/api/auth/logout"] = [204, null];
  await userEvent.click(screen.getByRole("button", { name: "로그아웃" }));
  await waitFor(() => expect(address()).toBe("/login"));
});
