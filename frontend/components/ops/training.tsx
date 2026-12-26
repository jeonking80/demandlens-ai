import { useState } from "react";
import { type Model, ModelComparison } from "@/components/model-comparison";
import type { Schemas } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { JobHistory, useAction, useJobs } from "./jobs";

const API = "/api/admin/model-runs";

export function Training() {
  const state = useJobs(useApi(API));
  const training = useAction(state.reload);
  const adoption = useAction(state.reload);
  const [chosen, setChosen] = useState<number>();
  const done = state.jobs?.filter((job) => job.status === "SUCCEEDED") ?? [];
  const shown = done.find((job) => job.experiment_id === chosen) ?? done[0]; // 고르지 않았으면 가장 최근 실험
  const disabled = training.sending || state.busy;

  return (
    <section className="card" aria-labelledby="training-title">
      <div className="card-head">
        <div>
          <h2 id="training-title">모델 학습과 채택</h2>
          <p className="note">학습 1번에 기준 모델 2개와 LightGBM, XGBoost를 함께 학습하고 채점합니다. 채택해야 예측과 발주 검토에 쓰입니다.</p>
        </div>
      </div>
      <div className="run">
        <button type="button" className="button primary" disabled={disabled} onClick={() => training.run(API)}>
          학습 시작
        </button>
      </div>
      {training.message && <p role="alert" className="form-error">{training.message}</p>}
      <JobHistory
        name="학습"
        state={state}
        retryDisabled={disabled}
        onRetry={() => training.run(API)}
        columns={[
          {
            label: "모델",
            cell: (job) => (
              <>
                {job.status === "SUCCEEDED" && (
                  <button
                    type="button"
                    className="button small"
                    aria-pressed={job === shown}
                    onClick={() => setChosen(job.experiment_id)}
                  >
                    {job === shown ? "아래에 표시 중" : "비교표 보기"}
                  </button>
                )}
                {job.runs.some((run) => run.is_active) && " 채택한 모델이 있음"}
              </>
            ),
          },
        ]}
      />
      {shown && (
        <>
          <h3>모델 비교표: 학습 {shown.experiment_id}번</h3>
          {adoption.message && <p role="alert" className="form-error">{adoption.message}</p>}
          <ModelComparison
            models={shown.runs.map(compared)}
            decide={(model) => (
              <Adopt model={model} sending={adoption.sending} onAdopt={() => adoption.run(`${API}/${model.run_id}/activate`)} />
            )}
          />
        </>
      )}
    </section>
  );
}

/** 완료한 학습에는 두 구간의 지표가 모두 있다. */
const compared = (run: Schemas["ModelRun"]) => ({ ...run, ...(run.metrics as Pick<Model, "validation" | "test">) });

function Adopt({ model, sending, onAdopt }: { model: Model; sending: boolean; onAdopt: () => void }) {
  if (model.is_active) return <strong>채택 중</strong>;
  const reason = model.is_eligible
    ? undefined
    : model.selection_role
      ? "기준 후보보다 검증과 테스트 모두에서 좋아야 합니다"
      : "검증 결과로 정한 후보가 아닙니다";
  const id = `reason-${model.run_id}`;
  return (
    <div className="adopt">
      <button
        type="button"
        className="button small"
        disabled={!model.is_eligible || sending}
        aria-describedby={reason && id}
        onClick={onAdopt}
      >
        채택
      </button>
      {reason && (
        <span id={id} className="note">
          {reason}
        </span>
      )}
    </div>
  );
}
