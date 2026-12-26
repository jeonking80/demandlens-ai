import type { ReactNode } from "react";
import { ApiError, type Schemas } from "@/lib/api";
import { weeksBetween } from "@/lib/format";
import { cellText, columnLabel } from "@/lib/result-table";
import { ResultChart } from "./result-chart";

type Response = Schemas["AnalysisResponse"];

export function Answer({ question, response }: { question: string; response: Response }) {
  const { columns, rows } = response;
  return (
    <section className="card answer" aria-labelledby="answer-title">
      <h2 id="answer-title">{question}</h2>
      <p role="status">{rows.length ? `결과 ${rows.length}행` : "조건에 맞는 결과가 없습니다."}</p>
      {response.truncated && (
        <p className="warning">결과가 {rows.length}행을 넘어 앞의 {rows.length}행만 보여줍니다. 조건을 좁혀 다시 물어보세요.</p>
      )}
      {response.uses_forecast && <p className="note">예측 판매량은 모델이 계산한 값이며 실제 판매량이 아닙니다.</p>}
      {rows.length > 0 && (
        <>
          <ResultChart key={response.query_id} table={response} />
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  {columns.map((name, index) => (
                    <th key={index} scope="col" title={name} className={typeof rows[0][index] === "number" ? "number" : undefined}>
                      {columnLabel(name)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row, index) => (
                  <tr key={index}>
                    {row.map((value, column) => (
                      <td key={column} className={typeof value === "number" ? "number" : undefined}>
                        {cellText(columns[column], value)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      <p className="note">
        서버는 SQL이 안전한지, 질문한 기간을 읽는지만 확인합니다. 계산 방법까지 맞는지는 보장하지 않으므로 아래 SQL을 함께 확인하세요.
      </p>
      <Details response={response} />
    </section>
  );
}

/** 코드마다 무슨 일이 있었고 무엇을 하면 되는지. 자세한 이유는 서버가 보낸 문구로 보여준다. */
const REASONS: Record<string, { title: string; label?: string; next?: string }> = {
  NEEDS_CLARIFICATION: { title: "질문을 조금 더 구체적으로 적어 주세요" },
  UNSUPPORTED: { title: "이 데이터로는 답할 수 없는 질문입니다" },
  PERIOD_OUT_OF_RANGE: { title: "데이터에 없는 기간입니다" },
  PERIOD_UNVERIFIABLE: {
    title: "조회 기간을 확인할 수 없어 결과를 내지 않았습니다",
    next: "질문을 더 단순하게 바꾸거나 다른 모델을 골라 다시 물어보세요.",
  },
  PERIOD_MISMATCH: {
    title: "모델이 질문과 다른 범위를 조회해 결과를 내지 않았습니다",
    next: "질문을 더 단순하게 바꾸거나 다른 모델을 골라 다시 물어보세요.",
  },
  SQL_BLOCKED: {
    title: "허용하지 않는 SQL이라 실행하지 않고 차단했습니다",
    label: "차단 이유",
    next: "데이터는 조회만 할 수 있고, 바뀐 것은 없습니다.",
  },
  SQL_FAILED: {
    title: "모델이 실행할 수 있는 SQL을 만들지 못했습니다",
    next: "질문을 더 단순하게 바꾸거나 다른 모델을 골라 다시 물어보세요.",
  },
  LLM_UNAVAILABLE: {
    title: "선택한 모델을 쓸 수 없습니다",
    next: "모델 서버가 켜져 있는지 확인하거나 다른 모델을 고르세요. 다른 모델로 자동으로 바꾸지 않습니다.",
  },
  LLM_TIMEOUT: {
    title: "모델이 제한시간 안에 답하지 못했습니다",
    next: "질문을 더 단순하게 바꾸거나 다른 모델을 고르세요.",
  },
  LLM_BUSY: { title: "모델이 다른 질문을 처리하고 있습니다", next: "한 번에 질문 하나만 처리합니다." },
};

export function Refusal({ question, error }: { question: string; error: ApiError }) {
  const reason = REASONS[error.code] ?? { title: "질문을 처리하지 못했습니다" };
  const response = (error.body as Partial<Schemas["AnalysisError"]> | null | undefined)?.analysis;
  return (
    <section className="card answer" aria-labelledby="answer-title">
      <h2 id="answer-title">{question}</h2>
      <div role="alert" className="refusal">
        <strong>{reason.title}</strong>
        <p>
          {reason.label && `${reason.label}: `}
          {error.message}
        </p>
        {reason.next && <p>{reason.next}</p>}
      </div>
      {response && <Details response={response} />}
    </section>
  );
}

/** 답했을 때도 거절했을 때도 무엇을 근거로 했는지 보여준다. */
function Details({ response }: { response: Response }) {
  const { period, llm_request_count: requests } = response;
  const times = [
    ["모델", response.llm_ms],
    ["SQL", response.sql_ms],
    ["순서 대기", response.queue_wait_ms || null],
  ].flatMap(([name, ms]) => (ms === null ? [] : `${name} ${seconds(ms as number)}`));
  return (
    <>
      <dl className="facts">
        <Fact name="적용 기간">
          {period ? periodText(period) : response.uses_forecast ? "판매 기간 없음" : response.code === "OK" ? "기간 조건 없음" : "정해지지 않음"}
          {response.uses_forecast && ", 다음 주 예측"}
          {response.forecast_run_id !== null && ` (학습 실행 ${response.forecast_run_id}번)`}
        </Fact>
        <Fact name="처리시간">
          {seconds(response.total_ms)}
          {times.length > 0 && ` (${times.join(", ")})`}
        </Fact>
        <Fact name="모델">
          {requests === 0
            ? "부르지 않음. 서버가 질문만 보고 판단했습니다"
            : `${response.model}${requests > 1 ? `, SQL을 고쳐 달라고 ${requests - 1}번 다시 요청` : ""}`}
        </Fact>
      </dl>
      {response.sql && (
        <div className="sql">
          <h3>생성된 SQL</h3>
          {response.sql_description && (
            <p className="note">조회 방법 설명(모델이 결과를 보기 전에 쓴 글): {response.sql_description}</p>
          )}
          <pre tabIndex={0}>{response.sql}</pre>
        </div>
      )}
    </>
  );
}

function Fact({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{children}</dd>
    </div>
  );
}

const seconds = (ms: number) => (ms < 100 ? "0.1초 미만" : `${(ms / 1000).toFixed(1)}초`);

function periodText({ start_week, end_week, weeks }: Schemas["Period"]): string {
  if (weeks.length === 1) return `${start_week} 주`;
  if (weeksBetween(start_week, end_week).length === weeks.length) return `${start_week} 주부터 ${end_week} 주까지 ${weeks.length}주`;
  return `${weeks.join(", ")} (${weeks.length}주)`;
}
