import { useSyncExternalStore } from "react";
import { vi } from "vitest";

/** next/navigation 대신 쓰는 가짜 주소창. `vi.mock("next/navigation", () => import("./navigation"))`로 바꿔 끼운다. */
let current = "/dashboard";
const listeners = new Set<() => void>();

export const go = vi.fn((url: string) => {
  current = url;
  for (const listener of listeners) listener();
});
export const address = () => current;

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};
const useAddress = () => useSyncExternalStore(subscribe, address);
const router = { replace: go, push: go };

export const useRouter = () => router;
export const usePathname = () => useAddress().split("?")[0];
export function useSearchParams() {
  return new URLSearchParams(useAddress().split("?")[1]);
}
