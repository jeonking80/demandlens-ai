import type { Metadata } from "next";
import { Analysis } from "@/components/analysis/analysis";

export const metadata: Metadata = { title: "AI 데이터 분석 | DemandLens AI" };

export default function AnalysisPage() {
  return <Analysis />;
}
