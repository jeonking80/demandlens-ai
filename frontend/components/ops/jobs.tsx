import { useRouter } from "next/navigation";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Loading } from "@/components/state";
import { ApiError, post, type Schemas } from "@/lib/api";
import { elapsed, moment } from "@/lib/format";
import type { ApiState } from "@/lib/use-api";

type Job = Schemas["ImportJob"] | Schemas["Experiment"] | Schemas["Evaluation"];
type Status = Job["status"];
const idOf = (job: Job) => ("experiment_id" in job ? job.experiment_id : job.job_id);

const POLL_MS = 2_000;
const RETRY_MS = 5_000;
const isActive = (job: Job) => job.status === "QUEUED" || job.status === "RUNNING";

function idOfLastFinished(jobs: Job[]): number {
  const job = jobs.find((job) => !isActive(job));
  return job ? idOf(job) : 0;
}

/**
 * 작업이 끝날 때까지 목록을 새로 읽는다. 목록은 최근 것부터 온다.
 * 읽지 못하면 마지막으로 본 목록을 남기고, 서버 장애라면 돌아올 때까지 다시 읽는다.
 */
export function useJobs<T extends Job>(state: ApiState<T[]>, onFinish?: () => void) {
  const [seen, setSeen] = useState<{ jobs?: T[]; error?: ApiError }>({});
  if (!state.loading && (state.error ? state.error !== seen.error : seen.error || state.data !== seen.jobs)) {
    setSeen({ jobs: state.data ?? seen.jobs, error: state.error });
  }
  const { jobs, error } = seen;
  const busy = !!jobs?.some(isActive);

  const outage = error && (error.status === 0 || error.status >= 500);
  const delay = outage ? RETRY_MS : busy && !error ? POLL_MS : null;
  useEffect(() => {
    if (state.loading || delay === null) return;
    const timer = setTimeout(state.reload, delay);
    return () => clearTimeout(timer);
  }, [state.loading, delay]);

  // 새로 읽기 전에 끝난 짧은 작업도 놓치지 않도록, 실행 중이었는지가 아니라 마지막으로 끝난 작업의 번호를 본다.
  const finished = jobs && (idOfLastFinished(jobs));
  const previous = useRef(finished);
  useEffect(() => {
    if (previous.current !== undefined && finished !== previous.current) onFinish?.();
    previous.current = finished;
  }, [finished]);

  return { jobs, error, busy, reload: state.reload };
}

/** 작업 등록이나 모델 채택처럼 서버의 상태를 바꾸는 요청. 끝나면 거절됐더라도 목록을 새로 읽는다. */
export function useAction(onSettled: () => void) {
  const router = useRouter();
  const [sending, setSending] = useState(false);
  const [message, setMessage] = useState("");
  async function run(url: string, body?: unknown) {
    setSending(true);
    setMessage("");
    try {
      await post(url, body);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) return router.replace("/login");
      setMessage(error instanceof ApiError ? error.message : "요청하지 못했습니다.");
    }
    setSending(false);
    onSettled();
  }
  return { sending, message, run };
}

const STATUS: Record<Status, string> = { QUEUED: "대기 중", RUNNING: "실행 중", SUCCEEDED: "완료", FAILED: "실패" };

const CAUSES: Record<string, string> = {
  INTERRUPTED: "백엔드가 다시 시작됐거나 DB 연결이 끊겨 중단됐습니다.",
  FILE_NOT_FOUND: "data/raw 폴더에 그 파일이 없습니다.",
  INVALID_FILE: "원본과 형식이 달라 읽을 수 없는 파일입니다.",
  DATASET_ALREADY_LOADED: "다른 파일이 이미 적재돼 있습니다. 바꾸려면 README의 '데이터 교체'대로 DB를 초기화해야 합니다.",
  EVAL_CONDITION_CHANGED: "평가 조건이 등록할 때와 다릅니다.",
  EVAL_INTERRUPTED: "최종 평가 도중 LLM 서버를 쓸 수 없어 중단했습니다.",
};

type Props<T extends Job> = {
  name: string;
  state: ReturnType<typeof useJobs<T>>;
  columns: { label: string; number?: boolean; cell: (job: T) => ReactNode }[];
  retryDisabled: boolean;
  onRetry: (job: T) => void;
};

export function JobHistory<T extends Job>({ name, state, columns, retryDisabled, onRetry }: Props<T>) {
  const { jobs, error, reload } = state;
  const latest = jobs?.[0];
  return (
    <>
      {error && (
        <p role="alert" className="form-error">
          {name} 이력을 불러오지 못했습니다. {error.message}{" "}
          <button type="button" className="button small" onClick={reload}>
            다시 시도
          </button>
        </p>
      )}
      {!jobs && !error && <Loading />}
      {latest && (
        <p role="status" className="note">
          최근 {name}: {idOf(latest)}번 {STATUS[latest.status]}
          {isActive(latest) && ". 끝나면 자동으로 바뀝니다."}
        </p>
      )}
      {jobs?.length === 0 && <p className="none">{name} 이력이 없습니다.</p>}
      {latest && (
        <div className="scroll history">
          <table aria-label={`${name} 이력`}>
            <thead>
              <tr>
                <th scope="col">번호</th>
                <th scope="col">상태</th>
                <th scope="col">등록</th>
                <th scope="col">걸린 시간</th>
                {columns.map(({ label, number }) => (
                  <th key={label} scope="col" className={number ? "number" : undefined}>
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={idOf(job)}>
                  <th scope="row">{idOf(job)}</th>
                  <td>
                    <span className={`status ${job.status}`}>
                      {isActive(job) && <span className="spinner" aria-hidden="true" />}
                      {STATUS[job.status]}
                    </span>
                    {job.status === "FAILED" && (
                      <>
                        <Cause error={job.error} />
                        <button type="button" className="button small" disabled={retryDisabled} onClick={() => onRetry(job)}>
                          다시 실행
                        </button>
                      </>
                    )}
                  </td>
                  <td className="nowrap">{moment(job.created_at)}</td>
                  <td className="nowrap">{job.started_at && job.finished_at ? elapsed(job.started_at, job.finished_at) : "–"}</td>
                  {columns.map(({ label, number, cell }) => (
                    <td key={label} className={number ? "number" : undefined}>
                      {cell(job)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function Cause({ error }: { error: string | null }) {
  const cause = CAUSES[error?.split(":")[0] ?? ""];
  return (
    <p>
      {cause} <span className="note">{error ?? "원인이 기록되지 않았습니다."}</span>
    </p>
  );
}
