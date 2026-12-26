import type { components, paths } from "./api-types";

export type Schemas = components["schemas"];

/** GET으로 JSON을 돌려주는 경로. */
export type GetPath = {
  [P in keyof paths]: paths[P] extends { get: { responses: { 200: { content: { "application/json": unknown } } } } }
    ? P
    : never;
}[keyof paths];
type Get<P extends GetPath> = paths[P] extends { get: infer G } ? G : never;
export type Body<P extends GetPath> =
  Get<P> extends { responses: { 200: { content: { "application/json": infer B } } } } ? B : never;
export type Params<P extends GetPath> =
  Get<P> extends { parameters: { path?: infer A; query?: infer Q } } ? { path?: A; query?: Q } : never;

export class ApiError extends Error {
  constructor(
    readonly status: number, // 서버에 닿지 못했으면 0
    readonly code: string,
    message: string,
    readonly body?: unknown, // 오류와 함께 온 본문 전체. 분석 API는 생성된 SQL과 처리시간도 보낸다
  ) {
    super(message);
  }
}

const UNREACHABLE = "서버에 연결할 수 없습니다. 잠시 뒤 다시 시도하세요.";

export async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, init);
  } catch (error) {
    if (init?.signal?.aborted) throw error;
    throw new ApiError(0, "NETWORK", UNREACHABLE);
  }
  if (response.status === 204) return undefined as T;
  const body = await response.json().catch(() => null);
  if (response.ok && body !== null) return body;
  // 백엔드가 꺼져 있으면 화면 서버가 JSON이 아닌 오류를 돌려준다.
  const detail = body?.error;
  throw new ApiError(response.status, detail?.code ?? "UNEXPECTED", detail?.message ?? UNREACHABLE, body);
}

export function post<T>(url: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  return request<T>(url, {
    method: "POST",
    signal,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

export function urlOf<P extends GetPath>(path: P, params?: Params<P>): string {
  const names = (params?.path ?? {}) as Record<string, string | number>;
  const url = path.replace(/\{(\w+)\}/g, (_, name) => encodeURIComponent(names[name]));
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(params?.query ?? {})) {
    if (value !== undefined && value !== null) query.set(name, String(value));
  }
  return query.size ? `${url}?${query}` : url;
}
