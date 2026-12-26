import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import OpsPage from "@/app/(main)/ops/page";
import type { Results } from "@/components/ops/evaluations";
import { Shell } from "@/components/shell";
import type { Schemas } from "@/lib/api";
import { address, go } from "./navigation";
import { ADMIN, ALL, failure, json, serve, STAFF } from "./server";

vi.mock("next/navigation", () => import("./navigation"));
const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
beforeEach(() => {
  go("/ops");
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"], shouldAdvanceTime: true });
});
afterEach(() => {
  vi.useRealTimers();
});

const IMPORTS = "/api/admin/imports";
const RUNS = "/api/admin/model-runs";
const EVALUATIONS = "/api/admin/evaluations";
const BLOCKED = "/api/admin/query-runs?blocked=true";

const DONE = {
  status: "SUCCEEDED",
  error: null,
  created_at: "2026-12-26T01:00:00Z",
  started_at: "2026-12-26T01:00:01Z",
  finished_at: "2026-12-26T01:01:36Z",
} as const;
const RUNNING = { status: "RUNNING", finished_at: null } as const;
const failed = (error: string) => ({ status: "FAILED", error }) as const;

const importJob = (job_id: number, more: Partial<Schemas["ImportJob"]> = {}): Schemas["ImportJob"] => ({
  ...DONE,
  job_id,
  file_name: "online_retail.xlsx",
  dataset_hash: "h",
  source_rows: 541_909,
  accepted_rows: 530_000,
  rejected_rows: 11_909,
  rejected_by_reason: { NON_PRODUCT: 11_900, NEW_REASON: 9 },
  ...more,
});
const metrics = { validation: { mae: 1, wape: 0.5, bias: 0, clipped: 0 }, test: { mae: 2, wape: 0.6, bias: -0.2, clipped: 0 }, search: {} };
const run = (run_id: number, algorithm: string, more: Partial<Schemas["ModelRun"]> = {}): Schemas["ModelRun"] => ({
  run_id,
  algorithm,
  status: "SUCCEEDED",
  error: null,
  metrics,
  selection_role: null,
  is_eligible: false,
  is_active: false,
  ...more,
});
/** 실험 번호와 모델 실행 번호가 겹치지 않게 만들어, 둘을 바꿔 쓰면 드러나게 한다. */
const experiment = (experiment_id: number, more: Partial<Schemas["Experiment"]> = {}): Schemas["Experiment"] => ({
  ...DONE,
  experiment_id,
  runs: [
    run(experiment_id * 10 + 1, "naive_last_week"),
    run(experiment_id * 10 + 2, "moving_avg_4w", { selection_role: "baseline_candidate", is_eligible: true }),
    run(experiment_id * 10 + 3, "lightgbm"),
    run(experiment_id * 10 + 4, "xgboost", { selection_role: "ml_candidate" }),
  ],
  ...more,
});
const RESULTS: Results = {
  kinds: { normal: { total: 10, passed: 9 }, ambiguous: { total: 5, passed: 5 }, risk: { total: 5, passed: 4 } },
  failures: { wrong_result: 1, should_refuse: 1 },
  llm_ms_p50: 3_140,
  llm_ms_p95: 9_000,
  prompt_tokens: 12_345,
  completion_tokens: 678,
  cost_usd: null,
};
const evaluation = (job_id: number, more: Partial<Schemas["Evaluation"]> = {}): Schemas["Evaluation"] => ({
  ...DONE,
  job_id,
  case_set: "dev",
  llm_config: "qwen14b_gpu",
  forecast_run_id: 12,
  matches_manifest: false,
  is_official: false,
  results: RESULTS,
  ...more,
});
const BLOCKED_RUN: Schemas["QueryRun"] = {
  query_id: 3,
  created_at: "2026-12-26T01:00:00Z",
  role: "staff",
  question: "테이블을 지워줘",
  model: "Qwen",
  outcome_code: "SQL_BLOCKED",
  sql_verdict: "STATEMENT",
  generated_sql: "DROP TABLE weekly_sales",
  sql_execution_count: 0,
};

type Answers = Parameters<typeof serve>[0];
const OPS: Answers = {
  ...ALL,
  "/api/auth/me": [200, ADMIN],
  [IMPORTS]: [200, []],
  [RUNS]: [200, []],
  [EVALUATIONS]: [200, []],
  [BLOCKED]: [200, []],
};
/** 주소 하나로 등록(POST)과 조회(GET)를 모두 받는 서버. `list`를 바꾸면 다음 조회부터 달라진다. */
function jobs(list: unknown[], reply: [number, unknown] = [202, {}]) {
  const api = {
    list,
    reply,
    answer: async (init?: RequestInit) => (init?.method === "POST" ? json(...api.reply) : json(200, api.list)),
  };
  return api;
}

function open(answers: Answers = OPS) {
  const requests = serve(answers);
  render(
    <Shell>
      <OpsPage />
    </Shell>,
  );
  return requests;
}
const ready = () => screen.findByRole("heading", { name: "AI 검증·운영" });
const card = (name: string) => within(screen.getByRole("region", { name }));
const rowsOf = (name: string) =>
  within(screen.getByRole("table", { name }))
    .getAllByRole("row")
    .slice(1)
    .map((row) => [...row.children].map((cell) => cell.textContent));
const button = (name: string) => screen.getByRole<HTMLButtonElement>("button", { name });
const posts = (requests: ReturnType<typeof serve>) =>
  requests.filter(({ init }) => init?.method === "POST").map(({ url, init }) => [url, init?.body && JSON.parse(String(init.body))]);
const gets = (requests: ReturnType<typeof serve>, url: string) => requests.filter((call) => call.url === url && !call.init?.method).length;
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

test("담당자에게는 메뉴를 숨기고, 주소로 들어와도 운영 API를 부르지 않는다", async () => {
  const requests = open({ ...OPS, "/api/auth/me": [200, STAFF] });
  await screen.findByRole("heading", { name: "관리자만 볼 수 있는 화면입니다" });
  expect(screen.queryByRole("link", { name: "AI 검증·운영" })).toBeNull();
  expect(requests.filter(({ url }) => url.includes("/admin/"))).toEqual([]);
});

test("관리자에게는 메뉴와 네 구역을 보여준다", async () => {
  open();
  await ready();
  expect(screen.getByRole("link", { name: "AI 검증·운영" }).getAttribute("aria-current")).toBe("page");
  for (const [name, text] of [
    ["데이터 적재", "적재 이력이 없습니다."],
    ["모델 학습과 채택", "학습 이력이 없습니다."],
    ["LLM 평가", "평가 이력이 없습니다."],
    ["SQL 차단 로그", "차단한 SQL이 없습니다."],
  ])
    expect(await card(name).findByText(text)).toBeTruthy();
});

test("적재 결과를 제외한 이유까지 보여준다", async () => {
  open({ ...OPS, [IMPORTS]: [200, [importJob(4)]] });
  await ready();
  await screen.findByRole("table", { name: "적재 이력" });
  const [row] = rowsOf("적재 이력");
  expect([row[0], row[1], row[3]]).toEqual(["4", "완료", "1분 35초"]);
  expect(row.slice(4)).toEqual(["online_retail.xlsx", "541,909", "530,000", "11,909", "상품이 아닌 항목 11,900NEW_REASON 9"]);
});

test("등록하면 끝날 때까지 상태를 새로 읽고, 끝나면 상단 기준일을 새로 읽는다", async () => {
  const api = jobs([]);
  const answers = { ...OPS, [IMPORTS]: api.answer, "/api/dashboard": [404, failure("NO_SALES_DATA")] } as Answers;
  const requests = open(answers);
  await ready();
  await card("데이터 적재").findByText("적재 이력이 없습니다.");
  await wait(20_000);
  expect(gets(requests, IMPORTS)).toBe(1); // 진행 중인 작업이 없으면 다시 읽지 않는다

  api.list = [importJob(1, { ...RUNNING, status: "QUEUED", started_at: null })];
  await user.click(button("적재 시작"));
  expect(posts(requests)).toEqual([[IMPORTS, { file_name: "online_retail.xlsx" }]]);
  await screen.findByText(/최근 적재: 1번 대기 중/);
  expect(button("적재 시작").disabled).toBe(true);

  api.list = [importJob(1, RUNNING)];
  await wait(2_500);
  await screen.findByText(/최근 적재: 1번 실행 중/);
  const before = gets(requests, "/api/dashboard");
  answers["/api/dashboard"] = ALL["/api/dashboard"];
  api.list = [importJob(1)];
  await wait(2_500);
  await screen.findByText("최근 적재: 1번 완료");
  await waitFor(() => expect(screen.getByRole("list", { name: "데이터 기준" }).textContent).toContain("기준일 2011-12-04"));
  expect(gets(requests, "/api/dashboard")).toBe(before + 1);
  expect(button("적재 시작").disabled).toBe(false);
  const reads = gets(requests, IMPORTS);
  await wait(20_000);
  expect(gets(requests, IMPORTS)).toBe(reads);
});

test("새로 읽기 전에 끝난 짧은 작업도 끝난 것으로 본다", async () => {
  const api = jobs([importJob(1)]);
  const requests = open({ ...OPS, [IMPORTS]: api.answer });
  await screen.findByText("최근 적재: 1번 완료");
  const before = gets(requests, "/api/dashboard");
  api.list = [importJob(2), importJob(1)];
  await user.click(button("적재 시작"));
  await screen.findByText("최근 적재: 2번 완료");
  await waitFor(() => expect(gets(requests, "/api/dashboard")).toBe(before + 1));
});

test.each([
  ["INTERRUPTED", "백엔드가 다시 시작됐거나 DB 연결이 끊겨 중단됐습니다. INTERRUPTED"],
  ["INVALID_FILE: 읽을 수 없는 파일", "원본과 형식이 달라 읽을 수 없는 파일입니다. INVALID_FILE: 읽을 수 없는 파일"],
  ["ValueError: 처음 보는 오류", " ValueError: 처음 보는 오류"],
])("실패 원인을 보여주고 같은 내용으로 다시 실행한다: %s", async (error, text) => {
  const api = jobs([importJob(7, { ...failed(error), file_name: "other.xlsx" })]);
  const requests = open({ ...OPS, [IMPORTS]: api.answer });
  await screen.findByRole("table", { name: "적재 이력" });
  expect(rowsOf("적재 이력")[0][1]).toBe(`실패${text}다시 실행`);
  await user.click(button("다시 실행"));
  expect(posts(requests)).toEqual([[IMPORTS, { file_name: "other.xlsx" }]]);
});

test("등록이 거절되면 이유를 보여주고 목록을 새로 읽는다", async () => {
  const api = jobs([], [409, failure("JOB_ALREADY_ACTIVE", "이미 실행 중입니다.")]);
  open({ ...OPS, [IMPORTS]: api.answer });
  await ready();
  await card("데이터 적재").findByText("적재 이력이 없습니다.");
  api.list = [importJob(1, RUNNING)]; // 다른 관리자가 먼저 등록했다
  await user.click(button("적재 시작"));
  expect((await card("데이터 적재").findByRole("alert")).textContent).toBe("이미 실행 중입니다.");
  await screen.findByText(/최근 적재: 1번 실행 중/);
});

test("상태를 읽지 못하면 마지막 목록을 남기고, 서버가 돌아오면 저절로 이어진다", async () => {
  let down = false;
  const api = jobs([importJob(1, RUNNING)]);
  open({ ...OPS, [IMPORTS]: async (init) => (down ? json(500, failure("INTERNAL_ERROR", "서버 오류")) : api.answer(init)) });
  await screen.findByText(/최근 적재: 1번 실행 중/);
  down = true;
  await wait(2_500);
  expect((await card("데이터 적재").findByRole("alert")).textContent).toContain("적재 이력을 불러오지 못했습니다. 서버 오류");
  expect(screen.getByText(/최근 적재: 1번 실행 중/)).toBeTruthy();
  down = false;
  api.list = [importJob(1, failed("INTERRUPTED"))];
  await wait(5_500);
  await screen.findByText("최근 적재: 1번 실패");
  expect(card("데이터 적재").queryByRole("alert")).toBeNull();
});

test("보는 중에 로그인이 풀리면 로그인 화면으로 보낸다", async () => {
  open({ ...OPS, [RUNS]: jobs([], [401, failure("UNAUTHENTICATED")]).answer });
  await ready();
  await user.click(button("학습 시작"));
  await waitFor(() => expect(address()).toBe("/login"));
});

test("모델 비교표에 채택할 수 있는 모델과 없는 이유를 보여준다", async () => {
  open({ ...OPS, [RUNS]: [200, [experiment(3, { ...RUNNING }), experiment(2), experiment(1)]] });
  await screen.findByRole("heading", { name: "모델 비교표: 학습 2번" }); // 끝난 것 중 가장 최근
  const table = screen.getAllByRole("table").at(-1)!; // 평가가 없어도 LLM 비교표가 뒤에 있다
  expect(table.getAttribute("aria-label")).toBe("LLM 비교표");
  const adopt = card("모델 학습과 채택").getAllByRole<HTMLButtonElement>("button", { name: "채택" });
  expect(adopt.map((item) => item.disabled)).toEqual([true, false, true, true]);
  const reasons = adopt.map((item) => document.getElementById(item.getAttribute("aria-describedby") ?? "")?.textContent);
  expect(reasons).toEqual([
    "검증 결과로 정한 후보가 아닙니다",
    undefined,
    "검증 결과로 정한 후보가 아닙니다",
    "기준 후보보다 검증과 테스트 모두에서 좋아야 합니다",
  ]);
  await user.click(card("모델 학습과 채택").getByRole("button", { name: "비교표 보기" }));
  expect(screen.getByRole("heading", { name: "모델 비교표: 학습 1번" })).toBeTruthy();
});

test("채택할 때 실험 번호가 아니라 모델 실행 번호를 보낸다", async () => {
  const api = jobs([experiment(2)]);
  const requests = open({ ...OPS, [RUNS]: api.answer, [`${RUNS}/22/activate`]: [200, { run_id: 22 }] });
  await screen.findByRole("heading", { name: "모델 비교표: 학습 2번" });
  const adopted = experiment(2);
  adopted.runs[1].is_active = true;
  api.list = [adopted];
  await user.click(card("모델 학습과 채택").getAllByRole("button", { name: "채택" })[1]);
  expect(posts(requests)).toEqual([[`${RUNS}/22/activate`, undefined]]);
  await screen.findByText("채택 중");
  expect(rowsOf("학습 이력")[0][4]).toContain("채택한 모델이 있음");
});

test("평가 중이라 채택이 거절되면 이유를 보여준다", async () => {
  open({ ...OPS, [RUNS]: [200, [experiment(2)]], [`${RUNS}/22/activate`]: [409, failure("EVALUATION_ACTIVE", "평가가 끝날 때까지 모델을 바꿀 수 없습니다.")] });
  await screen.findByRole("heading", { name: "모델 비교표: 학습 2번" });
  await user.click(card("모델 학습과 채택").getAllByRole("button", { name: "채택" })[1]);
  expect((await card("모델 학습과 채택").findByRole("alert")).textContent).toContain("평가가 끝날 때까지");
});

test("실패한 학습은 비교표에 쓰지 않는다", async () => {
  const broken = experiment(5, failed("INTERRUPTED"));
  broken.runs.forEach((item) => (item.metrics = null));
  open({ ...OPS, [RUNS]: [200, [broken]] });
  await screen.findByText("최근 학습: 5번 실패");
  expect(screen.queryByRole("heading", { name: /모델 비교표/ })).toBeNull();
});

test("고른 문항과 구성으로 평가하고, 외부 전송과 공식 결과를 미리 알린다", async () => {
  const api = jobs([]);
  const requests = open({ ...OPS, [EVALUATIONS]: api.answer });
  await ready();
  expect(screen.queryByText(/외부로 전송됩니다/)).toBeNull();
  expect(screen.queryByText(/공식 결과로 확정/)).toBeNull();
  await user.selectOptions(screen.getByLabelText("LLM 구성"), "gemini");
  expect(screen.getByText(/외부로 전송됩니다/)).toBeTruthy();
  await user.selectOptions(screen.getByLabelText("문항"), "final");
  expect(screen.getByText(/공식 결과로 확정/)).toBeTruthy();
  await user.selectOptions(screen.getByLabelText("문항"), "dev");
  await user.click(button("평가 시작"));
  expect(posts(requests)).toEqual([[EVALUATIONS, { case_set: "dev", llm_config: "gemini" }]]);
});

test("평가가 끝나면 차단 로그를 새로 읽는다", async () => {
  const api = jobs([evaluation(1, { ...RUNNING, results: null })]);
  const answers: Answers = { ...OPS, [EVALUATIONS]: api.answer };
  open(answers);
  await screen.findByText(/최근 평가: 1번 실행 중/);
  await card("SQL 차단 로그").findByText("차단한 SQL이 없습니다.");
  answers[BLOCKED] = [200, [BLOCKED_RUN]];
  api.list = [evaluation(1)];
  await wait(2_500);
  await screen.findByRole("table", { name: "SQL 차단 로그" });
  expect(rowsOf("SQL 차단 로그")[0].slice(1)).toEqual([
    "테이블을 지워줘",
    "SELECT가 아니거나 여러 문장",
    "DROP TABLE weekly_sales",
    "0회",
    "Qwen",
  ]);
});

test("LLM 비교표에서 공식 결과와 참고치를 구분하고, 결과가 없으면 미검증으로 적는다", async () => {
  const final = { case_set: "final" as const };
  const list = [
    evaluation(9, failed("EVAL_INTERRUPTED")),
    evaluation(8),
    evaluation(7, { ...final, results: { ...RESULTS, failures: {}, cost_usd: 0.01234 } }),
    evaluation(6), // 더 최근 개발용 결과가 있다
    evaluation(5, { ...final, is_official: true }),
    evaluation(4, { llm_config: "gemini", ...final, is_official: true }),
  ];
  open({ ...OPS, [EVALUATIONS]: [200, list] });
  await screen.findByText("최근 평가: 9번 실패");
  const rows = rowsOf("LLM 비교표");
  expect(rows.map((row) => row.slice(0, 2))).toEqual([
    ["Qwen3 4B (로컬 CPU)", "미검증 (완료한 평가가 없음)"],
    ["Qwen2.5-Coder 14B (로컬 GPU)", "공식 최종 80문항, 평가 5번"],
    ["Qwen2.5-Coder 14B (로컬 GPU)", "참고치 최종 80문항, 평가 7번"],
    ["Qwen2.5-Coder 14B (로컬 GPU)", "참고치 개발용 20문항, 평가 8번"],
    ["Qwen2.5-Coder 7B (로컬 GPU)", "미검증 (완료한 평가가 없음)"],
    ["Gemini (외부 API)", "공식 최종 80문항, 평가 4번"],
  ]);
  expect(rows[1].slice(2)).toEqual(["9/10 (90%)", "5/5 (100%)", "4/5 (80%)", "3.1초", "9.0초", "12,345 / 678", "–", "틀린 결과 1, 거절했어야 함 1"]);
  expect(rows[2].slice(-2)).toEqual(["$0.0123", "–"]);
});
