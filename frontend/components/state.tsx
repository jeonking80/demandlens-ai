import type { ReactNode } from "react";
import type { ApiError } from "@/lib/api";

export function Loading({ label = "불러오는 중입니다" }: { label?: string }) {
  return (
    <div className="state" role="status">
      <span className="spinner" aria-hidden="true" />
      <p>{label}</p>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state">
      <h2>{title}</h2>
      {children}
    </div>
  );
}

export function Failure({ error, onRetry }: { error: ApiError; onRetry: () => void }) {
  return (
    <div className="state" role="alert">
      <h2>데이터를 불러오지 못했습니다</h2>
      <p>{error.message}</p>
      <button type="button" className="button" onClick={onRetry}>
        다시 시도
      </button>
    </div>
  );
}
