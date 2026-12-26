import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { ReactNode } from "react";
import { Shell } from "@/components/shell";

/** 쿠키가 아예 없으면 화면을 보내지 않는다. 쿠키가 맞는지는 백엔드가 요청마다 확인한다. */
export default async function MainLayout({ children }: { children: ReactNode }) {
  if (!(await cookies()).has("demandlens_session")) redirect("/login");
  return <Shell>{children}</Shell>;
}
