import type { Metadata } from "next";
import { Ops } from "@/components/ops/ops";

export const metadata: Metadata = { title: "AI 검증·운영 | DemandLens AI" };

export default function OpsPage() {
  return <Ops />;
}
