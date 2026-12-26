"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ApiError, type Body, type GetPath, type Params, request, urlOf } from "./api";

export type ApiState<T> = {
  /** 마지막으로 받은 값. 새 값을 불러오는 동안에도 남아 있다. */
  data: T | undefined;
  error: ApiError | undefined;
  loading: boolean;
  reload: () => void;
};

/** `path`가 null이면 부르지 않는다. 로그인이 풀렸으면 로그인 화면으로 보낸다. */
export function useApi<P extends GetPath>(path: P | null, params?: Params<P>): ApiState<Body<P>> {
  const router = useRouter();
  const url = path && urlOf(path, params);
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState<{ key?: string; data?: Body<P>; error?: ApiError }>({});
  const key = `${attempt} ${url}`;

  useEffect(() => {
    // 앞선 답은 새 답이 올 때까지 값만 남긴다. 오류까지 남기면 같은 주소로 돌아왔을 때 지난 오류가 다시 보인다.
    setResult(({ data }) => (url ? { data } : {}));
    if (!url) return;
    const controller = new AbortController(); // 먼저 보낸 요청이 늦게 끝나도 새 결과를 덮어쓰지 않는다
    request<Body<P>>(url, { signal: controller.signal }).then(
      (data) => {
        if (!controller.signal.aborted) setResult({ key, data });
      },
      (error) => {
        if (controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) router.replace("/login");
        else setResult({ key, error: error instanceof ApiError ? error : new ApiError(0, "UNEXPECTED", String(error)) });
      },
    );
    return () => controller.abort();
  }, [key, url, router]);

  const loading = url !== null && result.key !== key;
  return {
    data: url ? result.data : undefined,
    error: loading ? undefined : url ? result.error : undefined,
    loading,
    reload: () => setAttempt((count) => count + 1),
  };
}
