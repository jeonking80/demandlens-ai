"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useContext, useState } from "react";
import { post, type Schemas } from "@/lib/api";
import { type ApiState, useApi } from "@/lib/use-api";
import { Failure, Loading } from "./state";

const MENU: { href: string; label: string; adminOnly?: boolean }[] = [
  { href: "/dashboard", label: "판매 대시보드" },
  { href: "/analysis", label: "AI 데이터 분석" },
  { href: "/forecast", label: "판매량 예측·재고 검토" },
  { href: "/ops", label: "AI 검증·운영", adminOnly: true },
];

const ShellContext = createContext<{ user: Schemas["User"]; reloadNotice: () => void } | null>(null);

function useShell() {
  const shell = useContext(ShellContext);
  if (!shell) throw new Error("Shell 안에서만 쓸 수 있습니다.");
  return shell;
}

export const useUser = () => useShell().user;

/** 상단의 데이터 기준을 다시 불러온다. 오류에서 복구했거나 데이터를 새로 적재했을 때 부른다. */
export const useReloadNotice = () => useShell().reloadNotice;

/** 로그인한 뒤의 모든 화면이 함께 쓰는 틀. */
export function Shell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const user = useApi("/api/auth/me");
  const notice = useApi(user.data ? "/api/dashboard" : null);
  const [leaving, setLeaving] = useState<"no" | "sending" | "failed">("no");

  async function logout() {
    setLeaving("sending");
    try {
      await post("/api/auth/logout");
      router.replace("/login");
    } catch {
      setLeaving("failed"); // 쿠키가 남아 있으므로 로그아웃한 것처럼 보이면 안 된다
    }
  }

  return (
    <>
      <header className="topbar">
        <Link href="/dashboard" className="brand">
          DemandLens AI
        </Link>
        <nav aria-label="주 메뉴">
          {MENU.filter(({ adminOnly }) => !adminOnly || user.data?.role === "admin").map(({ href, label }) => (
            <Link key={href} href={href} aria-current={pathname === href ? "page" : undefined}>
              {label}
            </Link>
          ))}
        </nav>
        {user.data && (
          <div className="account">
            <span>
              {user.data.username} · {user.data.role === "admin" ? "관리자" : "담당자"}
            </span>
            {leaving === "failed" && <span role="alert">로그아웃하지 못했습니다.</span>}
            <button type="button" className="button" onClick={logout} disabled={leaving === "sending"}>
              로그아웃
            </button>
          </div>
        )}
      </header>
      <DataNotice {...notice} />
      <main>
        {user.data ? (
          <ShellContext value={{ user: user.data, reloadNotice: notice.reload }}>{children}</ShellContext>
        ) : user.error ? (
          <Failure error={user.error} onRetry={user.reload} />
        ) : (
          <Loading />
        )}
      </main>
    </>
  );
}

/** 오류나 빈 화면에서도 사라지지 않는다. 기준일과 품목 수는 적재한 데이터에서 읽는다. */
function DataNotice({ data, error }: ApiState<Schemas["Dashboard"]>) {
  return (
    <ul className="notice" aria-label="데이터 기준">
      <li>
        기준일 <strong>{data?.anchor_date ?? (error?.code === "NO_SALES_DATA" ? "데이터 없음" : "확인 전")}</strong>
      </li>
      <li>
        통화 <strong>GBP</strong>
      </li>
      <li>공개 과거 데이터</li>
      <li>분석 대상 {data?.product_count ?? 50}개 품목 기준</li>
    </ul>
  );
}
