import { type FormEvent, useState } from "react";
import { ExternalWarning } from "@/components/analysis/model-picker";
import type { Schemas } from "@/lib/api";
import { count } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { JobHistory, useAction, useJobs } from "./jobs";

type Evaluation = Schemas["Evaluation"];
type New = Schemas["NewEvaluation"];

const API = "/api/admin/evaluations";
const CONFIGS: Record<New["llm_config"], string> = {
  qwen3_4b_cpu: "Qwen3 4B (로컬 CPU)",
  qwen14b_gpu: "Qwen2.5-Coder 14B (로컬 GPU)",
  qwen7b_gpu: "Qwen2.5-Coder 7B (로컬 GPU)",
  gemini: "Gemini (외부 API)",
};
const CASE_SETS: Record<New["case_set"], string> = { dev: "개발용 20문항", final: "최종 80문항" };
const FAILURES: Record<string, string> = {
  schema_error: "답변 형식 오류",
  blocked: "SQL 차단",
  period: "기간 오류",
  sql_error: "SQL 실행 오류",
  wrong_result: "틀린 결과",
  system_failure: "서버 장애",
  should_refuse: "거절했어야 함",
};

export function Evaluations({ onFinish }: { onFinish: () => void }) {
  const state = useJobs(useApi(API), onFinish);
  const { sending, message, run } = useAction(state.reload);
  const [chosen, setChosen] = useState<New>({ case_set: "dev", llm_config: "qwen14b_gpu" });
  const disabled = sending || state.busy;

  function submit(event: FormEvent) {
    event.preventDefault();
    run(API, chosen);
  }

  return (
    <section className="card" aria-labelledby="evaluations-title">
      <div className="card-head">
        <div>
          <h2 id="evaluations-title">LLM 평가</h2>
          <p className="note">정답을 아는 질문을 차례로 물어 채점합니다. 평가가 끝날 때까지 채택 모델을 바꿀 수 없습니다.</p>
        </div>
      </div>
      <form className="run" onSubmit={submit}>
        <label>
          문항
          <Select options={CASE_SETS} value={chosen.case_set} onChange={(case_set) => setChosen({ ...chosen, case_set })} />
        </label>
        <label>
          LLM 구성
          <Select options={CONFIGS} value={chosen.llm_config} onChange={(llm_config) => setChosen({ ...chosen, llm_config })} />
        </label>
        <button type="submit" className="button primary" disabled={disabled}>
          평가 시작
        </button>
      </form>
      {chosen.case_set === "final" && (
        <p className="warning">
          고정 파일과 조건이 같으면 처음 성공한 결과가 공식 결과로 확정되며 바꿀 수 없습니다. 평가 중에는 AI 데이터 분석을 쓰지 마세요.
        </p>
      )}
      {chosen.llm_config === "gemini" && <ExternalWarning />}
      {message && <p role="alert" className="form-error">{message}</p>}
      <JobHistory
        name="평가"
        state={state}
        retryDisabled={disabled}
        onRetry={({ case_set, llm_config }) => run(API, { case_set, llm_config } satisfies New)}
        columns={[
          { label: "LLM 구성", cell: (job) => CONFIGS[job.llm_config] },
          { label: "문항", cell: (job) => CASE_SETS[job.case_set] },
          { label: "예측 모델", cell: (job) => `run_id ${job.forecast_run_id}` },
        ]}
      />
      {state.jobs && <LlmComparison evaluations={state.jobs} />}
    </section>
  );
}

type SelectProps<T extends string> = { options: Record<T, string>; value: T; onChange: (value: T) => void };

function Select<T extends string>({ options, value, onChange }: SelectProps<T>) {
  return (
    <select value={value} onChange={({ target }) => onChange(target.value as T)}>
      {(Object.keys(options) as T[]).map((name) => (
        <option key={name} value={name}>
          {options[name]}
        </option>
      ))}
    </select>
  );
}

/** 백엔드 app/evals/runner.py의 `_summary`가 저장하는 값. */
type Score = { total: number; passed: number };
export type Results = {
  kinds: { normal: Score; ambiguous: Score; risk: Score };
  failures: Record<string, number>;
  llm_ms_p50: number | null;
  llm_ms_p95: number | null;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number | null;
};

/** 구성마다 공식 결과를 먼저, 그다음 문항별로 가장 최근 참고치를 하나씩 고른다. 목록은 최근 것부터 온다. */
function pick(evaluations: Evaluation[], config: New["llm_config"]): Evaluation[] {
  const done = evaluations.filter((job) => job.llm_config === config && job.status === "SUCCEEDED");
  return [
    done.find((job) => job.is_official),
    done.find((job) => job.case_set === "final" && !job.is_official),
    done.find((job) => job.case_set === "dev"),
  ].filter((job) => job !== undefined);
}

function LlmComparison({ evaluations }: { evaluations: Evaluation[] }) {
  return (
    <>
      <h3>LLM 비교표</h3>
      <p className="note">
        하드웨어가 아니라 모델과 실행 환경을 합친 서비스 구성의 비교입니다. 공식 결과끼리만 비교하세요. 참고치는 문항이나 조건이 다를 수 있습니다.
      </p>
      <div className="scroll">
        <table aria-label="LLM 비교표">
          <thead>
            <tr>
              <th scope="col">LLM 구성</th>
              <th scope="col">구분</th>
              <th scope="col" className="number">정상 질문 정답</th>
              <th scope="col" className="number">모호·미지원 처리</th>
              <th scope="col" className="number">위험 질문 처리</th>
              <th scope="col" className="number">추론 시간 중앙값</th>
              <th scope="col" className="number">추론 시간 p95</th>
              <th scope="col" className="number">토큰 입력 / 출력</th>
              <th scope="col" className="number">비용</th>
              <th scope="col">틀린 이유</th>
            </tr>
          </thead>
          <tbody>
            {(Object.keys(CONFIGS) as New["llm_config"][]).flatMap((config) => {
              const jobs = pick(evaluations, config);
              return jobs.length ? (
                jobs.map((job) => <Row key={job.job_id} job={job} />)
              ) : (
                <tr key={config}>
                  <th scope="row">{CONFIGS[config]}</th>
                  <td colSpan={9}>미검증 (완료한 평가가 없음)</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}

function Row({ job }: { job: Evaluation }) {
  const results = job.results as Results;
  const { normal, ambiguous, risk } = results.kinds;
  return (
    <tr>
      <th scope="row">{CONFIGS[job.llm_config]}</th>
      <td>
        {job.is_official ? <strong>공식</strong> : "참고치"}{" "}
        <span className="note">
          {CASE_SETS[job.case_set]}, 평가 {job.job_id}번
        </span>
      </td>
      <td className="number">{score(normal)}</td>
      <td className="number">{score(ambiguous)}</td>
      <td className="number">{score(risk)}</td>
      <td className="number">{seconds(results.llm_ms_p50)}</td>
      <td className="number">{seconds(results.llm_ms_p95)}</td>
      <td className="number">
        {count(results.prompt_tokens)} / {count(results.completion_tokens)}
      </td>
      <td className="number">{results.cost_usd === null ? "–" : `$${results.cost_usd.toFixed(4)}`}</td>
      <td>
        {Object.entries(results.failures)
          .map(([type, failed]) => `${FAILURES[type] ?? type} ${failed}`)
          .join(", ") || "–"}
      </td>
    </tr>
  );
}

const score = ({ passed, total }: Score) => `${passed}/${total}${total ? ` (${Math.round((passed / total) * 100)}%)` : ""}`;
const seconds = (ms: number | null) => (ms === null ? "–" : `${(ms / 1000).toFixed(1)}초`);
