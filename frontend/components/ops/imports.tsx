import type { FormEvent } from "react";
import type { Schemas } from "@/lib/api";
import { count } from "@/lib/format";
import { useApi } from "@/lib/use-api";
import { JobHistory, useAction, useJobs } from "./jobs";

const API = "/api/admin/imports";
const FILE = "online_retail.xlsx"; // scripts/fetch_data.py가 내려받는 이름

const REASONS: Record<string, string> = {
  NON_PRODUCT: "상품이 아닌 항목",
  NON_PRODUCT_CANCELLATION: "상품이 아닌 항목의 취소",
  OTHER_INVOICE: "판매가 아닌 전표",
  NON_POSITIVE_QUANTITY: "수량이 0 이하",
  NON_POSITIVE_PRICE: "단가가 0 이하",
};

export function Imports({ onFinish }: { onFinish: () => void }) {
  const state = useJobs(useApi(API), onFinish);
  const { sending, message, run } = useAction(state.reload);
  const register = (file_name: string) => run(API, { file_name } satisfies Schemas["ImportRequest"]);
  const disabled = sending || state.busy;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    register(String(new FormData(event.currentTarget).get("file_name")).trim());
  }

  return (
    <section className="card" aria-labelledby="imports-title">
      <div className="card-head">
        <div>
          <h2 id="imports-title">데이터 적재</h2>
          <p className="note">data/raw 폴더의 원본 파일을 읽어 주간 판매량과 가상 재고를 만듭니다. 원본 파일은 하나만 적재할 수 있습니다.</p>
        </div>
      </div>
      <form className="run" onSubmit={submit}>
        <label>
          파일 이름
          <input name="file_name" defaultValue={FILE} required maxLength={200} />
        </label>
        <button type="submit" className="button primary" disabled={disabled}>
          적재 시작
        </button>
      </form>
      {message && <p role="alert" className="form-error">{message}</p>}
      <JobHistory
        name="적재"
        state={state}
        retryDisabled={disabled}
        onRetry={(job) => register(job.file_name)}
        columns={[
          { label: "파일", cell: (job) => job.file_name },
          { label: "원본 행", number: true, cell: (job) => rows(job.source_rows) },
          { label: "저장한 행", number: true, cell: (job) => rows(job.accepted_rows) },
          { label: "제외한 행", number: true, cell: (job) => rows(job.rejected_rows) },
          {
            label: "제외한 이유",
            cell: (job) =>
              Object.entries(job.rejected_by_reason ?? {}).map(([reason, rejected]) => (
                <div key={reason}>
                  {REASONS[reason] ?? reason} {count(rejected)}
                </div>
              )),
          },
        ]}
      />
    </section>
  );
}

const rows = (value: number | null) => (value === null ? "–" : count(value));
