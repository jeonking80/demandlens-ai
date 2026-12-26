import type { Metadata } from "next";
import { Suspense } from "react";
import { Forecast } from "@/components/forecast/forecast";
import { Loading } from "@/components/state";

export const metadata: Metadata = { title: "판매량 예측·재고 검토 | DemandLens AI" };

export default function ForecastPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Forecast />
    </Suspense>
  );
}
