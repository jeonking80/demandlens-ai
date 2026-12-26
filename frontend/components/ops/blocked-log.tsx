import { Failure, Loading } from "@/components/state";
import type { Schemas } from "@/lib/api";
import { moment } from "@/lib/format";
import type { ApiState } from "@/lib/use-api";

/** 백엔드 app/sqlguard가 막을 때 남기는 판정. */
const VERDICTS: Record<string, string> = {
  STATEMENT: "SELECT가 아니거나 여러 문장",
  TABLE: "허용하지 않는 테이블",
  FUNCTION: "허용하지 않는 함수",
  SYNTAX: "허용하지 않는 문법",
  TYPE: "허용하지 않는 자료형",
  OPERATOR: "허용하지 않는 연산자",
  DATE: "허용하지 않는 날짜 표기",
};

export function BlockedLog({ state }: { state: ApiState<Schemas["QueryRun"][]> }) {
  const { data, error, reload } = state;
  return (
    <section className="card" aria-labelledby="blocked-title">
      <div className="card-head">
        <div>
          <h2 id="blocked-title">SQL 차단 로그</h2>
          <p className="note">LLM이 만든 SQL 가운데 안전성 검사가 막은 최근 50건입니다. 평가에서 막은 것도 들어 있습니다.</p>
        </div>
        <button type="button" className="button" onClick={reload}>
          새로 고침
        </button>
      </div>
      {error ? (
        <Failure error={error} onRetry={reload} />
      ) : !data ? (
        <Loading />
      ) : data.length === 0 ? (
        <p className="none">차단한 SQL이 없습니다.</p>
      ) : (
        <div className="scroll history">
          <table aria-label="SQL 차단 로그">
            <thead>
              <tr>
                <th scope="col">시각</th>
                <th scope="col">질문</th>
                <th scope="col">차단 이유</th>
                <th scope="col">만들어진 SQL</th>
                <th scope="col" className="number">DB 실행</th>
                <th scope="col">모델</th>
              </tr>
            </thead>
            <tbody>
              {data.map((run) => (
                <tr key={run.query_id}>
                  <th scope="row" className="nowrap">{moment(run.created_at)}</th>
                  <td>{run.question}</td>
                  <td>{VERDICTS[run.sql_verdict ?? ""] ?? run.sql_verdict}</td>
                  <td>
                    <pre className="log-sql">{run.generated_sql}</pre>
                  </td>
                  <td className="number">{run.sql_execution_count}회</td>
                  <td>{run.model}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
