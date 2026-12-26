import { readFileSync } from "node:fs";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import AnalysisPage from "@/app/(main)/analysis/page";
import { EXAMPLES } from "@/components/analysis/analysis";
import { Shell } from "@/components/shell";
import type { Schemas } from "@/lib/api";
import { address, go } from "./navigation";
import { ALL, failure, json, serve } from "./server";

vi.mock("next/navigation", () => import("./navigation"));
beforeEach(() => go("/analysis"));

const URL = "/api/analysis/query";
const option = (name: string, status: Schemas["Option"]["status"], is_external = false): Schemas["Option"] => ({
  name,
  model: `model of ${name}`,
  status,
  is_external,
  timeout_s: 60,
});
const ROUTER = option("local_router", "ok");
const CODER = option("local_coder", "ok");
const GEMINI = option("gemini", "configured", true);

const OK: Schemas["AnalysisResponse"] = {
  query_id: 1,
  code: "OK",
  message: "",
  decided_by: null,
  failure_type: null,
  option: "local_coder",
  model: "answered-model",
  anchor_date: "2011-12-04",
  period: { start_week: "2011-11-07", end_week: "2011-11-28", weeks: ["2011-11-07", "2011-11-14", "2011-11-21", "2011-11-28"] },
  uses_forecast: false,
  forecast_run_id: null,
  sql: "SELECT sku, sold_units FROM analytics.weekly_sales",
  sql_description: "품목별로 더합니다.",
  columns: ["sku", "product_name", "sold_units"],
  rows: [
    ["A", "MUG", 1200],
    ["B", "BAG", 300],
  ],
  truncated: false,
  llm_request_count: 1,
  sql_execution_count: 1,
  queue_wait_ms: 0,
  llm_ms: 5400,
  sql_ms: 12,
  total_ms: 5512,
  prompt_tokens: 1,
  completion_tokens: 1,
};
const refused = (status: number, code: string, message: string, more: Partial<typeof OK> = {}): [number, unknown] => [
  status,
  { ...failure(code, message), analysis: { ...OK, code, message, sql: null, sql_description: null, columns: [], rows: [], ...more } },
];

type Answers = Parameters<typeof serve>[0];
async function open(more: Answers = {}, options = [ROUTER, CODER]) {
  const answers: Answers = { ...ALL, "/api/llm/options": [200, options], [URL]: [200, OK], ...more };
  const requests = serve(answers);
  const view = render(
    <Shell>
      <AnalysisPage />
    </Shell>,
  );
  await screen.findAllByRole("radio");
  return { answers, requests, view, asked: () => requests.filter(({ url }) => url === URL) };
}
const box = () => screen.getByLabelText<HTMLTextAreaElement>("질문");
const submit = () => screen.getByRole<HTMLButtonElement>("button", { name: "질문하기" });
async function ask(question = "최근 4주 판매량") {
  await userEvent.type(box(), question);
  await userEvent.click(submit());
}
const answer = () => within(screen.getByRole("region", { name: "최근 4주 판매량" }));
const fact = (name: string) => answer().getByText(name).nextElementSibling?.textContent;
const picked = () => screen.getAllByRole<HTMLInputElement>("radio").find((radio) => radio.checked)?.closest("label")?.textContent;

test("질문과 고른 모델을 보내고 결과, SQL, 기간, 처리시간을 보여준다", async () => {
  const { asked } = await open();
  await ask("  최근 4주 판매량 ");
  await screen.findByText("결과 2행");
  expect(JSON.parse(String(asked()[0].init?.body))).toEqual({ question: "최근 4주 판매량", option: "local_coder" });
  expect(answer().getAllByRole("row").map((row) => row.textContent)).toEqual(["품목상품명판매량", "AMUG1,200", "BBAG300"]);
  expect(answer().getAllByRole("listitem").map((item) => item.textContent)).toEqual(["A MUG1,200", "B BAG300"]);
  expect(answer().getByText(OK.sql!)).toBeTruthy();
  expect(answer().getByText(/모델이 결과를 보기 전에 쓴 글/).textContent).toContain("품목별로 더합니다.");
  expect(fact("적용 기간")).toBe("2011-11-07 주부터 2011-11-28 주까지 4주");
  expect(fact("처리시간")).toBe("5.5초 (모델 5.4초, SQL 0.1초 미만)");
  expect(fact("모델")).toBe("answered-model"); // 고른 이름이 아니라 실제로 답한 모델
  expect(answer().queryByText(/행만 보여줍니다/)).toBeNull();
});

test("잘린 결과, 예측, 떨어진 주, 재시도를 알려준다", async () => {
  await open({
    [URL]: [200, {
      ...OK,
      truncated: true,
      uses_forecast: true,
      forecast_run_id: 2,
      period: { start_week: "2011-10-03", end_week: "2011-11-28", weeks: ["2011-10-03", "2011-11-28"] },
      llm_request_count: 2,
      queue_wait_ms: 1500,
    }],
  });
  await ask();
  await screen.findByText(/넘어 앞의 2행만 보여줍니다/);
  expect(answer().getByText(/실제 판매량이 아닙니다/)).toBeTruthy();
  expect(fact("적용 기간")).toBe("2011-10-03, 2011-11-28 (2주), 다음 주 예측 (학습 실행 2번)");
  expect(fact("처리시간")).toContain("순서 대기 1.5초");
  expect(fact("모델")).toBe("answered-model, SQL을 고쳐 달라고 1번 다시 요청");
});

test("결과가 0행이면 없다고 알려준다", async () => {
  await open({ [URL]: [200, { ...OK, rows: [], period: null }] });
  await ask();
  await screen.findByText("조건에 맞는 결과가 없습니다.");
  expect(answer().queryByRole("table")).toBeNull();
  expect(answer().getByText(OK.sql!)).toBeTruthy();
  expect(fact("적용 기간")).toBe("기간 조건 없음");
});

test.each([
  [422, "NEEDS_CLARIFICATION", "구체적으로 적어 주세요"],
  [422, "UNSUPPORTED", "답할 수 없는 질문"],
  [422, "PERIOD_OUT_OF_RANGE", "데이터에 없는 기간"],
  [422, "PERIOD_UNVERIFIABLE", "조회 기간을 확인할 수 없어"],
  [422, "PERIOD_MISMATCH", "질문과 다른 범위"],
  [422, "SQL_BLOCKED", "차단했습니다"],
  [422, "SQL_FAILED", "SQL을 만들지 못했습니다"],
  [503, "LLM_UNAVAILABLE", "선택한 모델을 쓸 수 없습니다"],
  [504, "LLM_TIMEOUT", "제한시간 안에"],
  [503, "LLM_BUSY", "다른 질문을 처리하고"],
])("%i %s의 안내와 서버가 보낸 이유를 보여준다", async (status, code, title) => {
  await open({ [URL]: refused(status, code, "서버가 보낸 이유") });
  await ask();
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain(title);
  expect(alert.textContent).toContain("서버가 보낸 이유");
  expect(answer().queryByRole("table")).toBeNull();
  expect(fact("처리시간")).toContain("5.5초");
});

test("차단했으면 이유와 차단한 SQL을 보여준다", async () => {
  await open({ [URL]: refused(422, "SQL_BLOCKED", "조회할 수 없는 테이블입니다: public.sales_lines", { sql: "SELECT * FROM sales_lines" }) });
  await ask();
  expect((await screen.findByRole("alert")).textContent).toContain("차단 이유: 조회할 수 없는 테이블입니다: public.sales_lines");
  expect(answer().getByText("SELECT * FROM sales_lines")).toBeTruthy();
});

test("모델을 부르지 않고 거절했으면 그렇게 적는다", async () => {
  await open({ [URL]: refused(422, "NEEDS_CLARIFICATION", "어느 기간인가요", { llm_request_count: 0, llm_ms: null, sql_ms: null, total_ms: 9, period: null }) });
  await ask();
  await screen.findByRole("alert");
  expect(fact("모델")).toContain("부르지 않음");
  expect(fact("처리시간")).toBe("0.1초 미만");
  expect(fact("적용 기간")).toBe("정해지지 않음");
});

test("분석 기록이 없는 오류도 이유를 보여주고 다시 물을 수 있다", async () => {
  const { answers } = await open({ [URL]: [500, failure("INTERNAL_ERROR", "서버 오류가 발생했습니다.")] });
  await ask();
  expect((await screen.findByRole("alert")).textContent).toContain("서버 오류가 발생했습니다.");
  answers[URL] = [200, OK];
  await userEvent.click(submit());
  await screen.findByText("결과 2행");
  expect(screen.queryByRole("alert")).toBeNull();
});

test("처리하는 동안 지난 시간을 보여주고, 취소하면 요청을 끊고 늦게 온 답을 버린다", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    let finish = (_: Response) => {};
    const { asked } = await open({ [URL]: () => new Promise((resolve) => (finish = resolve)) }, [ROUTER]);
    fireEvent.change(box(), { target: { value: "최근 4주 판매량" } });
    fireEvent.click(submit());
    expect(submit().disabled).toBe(true);
    await act(async () => vi.advanceTimersByTime(12_000));
    expect(screen.getByRole("timer").textContent).toMatch(/^1[23]초 지남$/);
    expect(screen.getByText(/CPU에서 실행하는 모델/)).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "취소" }));
    expect(asked()[0].init?.signal?.aborted).toBe(true);
    await act(async () => finish(json(200, OK)));
    expect(screen.getByText("취소했습니다: 최근 4주 판매량")).toBeTruthy();
    expect(screen.queryByText("결과 2행")).toBeNull();
    expect(submit().disabled).toBe(false);
  } finally {
    vi.useRealTimers();
  }
});

test("다른 화면으로 가면 처리 중인 요청을 끊는다", async () => {
  const { asked, view } = await open({ [URL]: () => new Promise(() => {}) });
  await ask();
  expect(asked()[0].init?.signal?.aborted).toBe(false);
  view.unmount();
  expect(asked()[0].init?.signal?.aborted).toBe(true);
});

test("Enter로 보내지만 한글을 조합하는 중이거나 줄을 바꿀 때는 보내지 않는다", async () => {
  const { asked } = await open();
  await userEvent.type(box(), "최근 4주 판매량");
  fireEvent.keyDown(box(), { key: "Enter", isComposing: true });
  fireEvent.keyDown(box(), { key: "Enter", shiftKey: true });
  expect(asked()).toHaveLength(0);
  fireEvent.keyDown(box(), { key: "Enter" });
  await screen.findByText("결과 2행");
  expect(asked()).toHaveLength(1);
});

test("빈 질문은 보낼 수 없다", async () => {
  await open();
  expect(submit().disabled).toBe(true);
  await userEvent.type(box(), "   ");
  expect(submit().disabled).toBe(true);
});

test.each([
  ["둘 다 켜져 있으면 14B", [ROUTER, CODER, GEMINI], "Qwen2.5-Coder 14B"],
  ["14B가 꺼져 있으면 4B", [ROUTER, option("local_coder", "down"), GEMINI], "Qwen3 4B"],
  ["로컬이 모두 꺼져도 외부 모델은 고르지 않는다", [option("local_router", "down"), option("local_coder", "down"), GEMINI], "Qwen2.5-Coder 14B"],
])("처음 고르는 모델: %s", async (_, options, expected) => {
  await open({}, options);
  expect(picked()).toContain(expected);
});

test("외부 모델을 고르면 무엇이 전송되는지 알려준다", async () => {
  const { asked } = await open({}, [ROUTER, CODER, GEMINI]);
  expect(screen.queryByText(/외부로 전송됩니다/)).toBeNull();
  await userEvent.click(screen.getByRole("radio", { name: /외부 API/ }));
  expect(screen.getByText(/외부로 전송됩니다/).textContent).toBe(
    "질문, 뷰 구조와 지표 정의, 기준일과 조회 기간이 외부로 전송됩니다. 재시도할 때는 생성된 SQL과 오류 코드도 전송되며, 조회 결과는 전송되지 않습니다.",
  );
  await ask();
  await screen.findByText("결과 2행");
  expect(JSON.parse(String(asked()[0].init?.body)).option).toBe("gemini");
});

test("모델이 꺼져 실패하면 상태를 새로 확인하되 다른 모델로 바꾸지 않는다", async () => {
  const { answers } = await open({ [URL]: refused(503, "LLM_UNAVAILABLE", "LLM 서버를 쓸 수 없습니다.") });
  answers["/api/llm/options"] = [200, [ROUTER, option("local_coder", "down")]];
  await ask();
  await screen.findByRole("alert");
  await waitFor(() => expect(picked()).toContain("꺼져 있음"));
  expect(picked()).toContain("14B");
});

test("모델 목록을 다시 불러오지 못해도 보던 결과는 남는다", async () => {
  const { answers } = await open();
  await ask();
  await screen.findByText("결과 2행");
  answers["/api/llm/options"] = [500, failure("INTERNAL_ERROR", "서버 오류")];
  await userEvent.click(screen.getByRole("button", { name: "상태 새로 확인" }));
  expect((await screen.findByRole("alert")).textContent).toContain("모델 목록을 불러오지 못했습니다. 서버 오류");
  expect(screen.getByText("결과 2행")).toBeTruthy();
});

test("보는 중에 로그인이 풀리면 로그인 화면으로 보낸다", async () => {
  await open({ [URL]: [401, failure("UNAUTHENTICATED")] });
  await ask();
  await waitFor(() => expect(address()).toBe("/login"));
});

test("예시 질문을 누르면 입력만 하고, 최종 평가 문항은 예시로 쓰지 않는다", async () => {
  const { asked } = await open();
  await userEvent.click(screen.getByRole("button", { name: EXAMPLES[1] }));
  expect(box().value).toBe(EXAMPLES[1]);
  expect(asked()).toHaveLength(0);
  const questions = readFileSync("../backend/app/evals/cases/final.jsonl", "utf8")
    .trim()
    .split("\n")
    .map((row) => JSON.parse(row).question);
  expect(questions).toHaveLength(80);
  expect(EXAMPLES.filter((example) => questions.includes(example))).toEqual([]);
});
