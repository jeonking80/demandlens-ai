"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { ModelComparison } from "@/components/model-comparison";
import { NoSales } from "@/components/no-sales";
import { useReloadNotice, useUser } from "@/components/shell";
import { Failure, Loading } from "@/components/state";
import type { Schemas } from "@/lib/api";
import { addDays, decimal, percent, units } from "@/lib/format";
import { algorithmName, underforecasts } from "@/lib/models";
import { useApi } from "@/lib/use-api";
import { ForecastTrend } from "./forecast-trend";
import { Replenishment } from "./replenishment";

/** 고른 품목은 대시보드와 같이 주소에 둔다. 고르지 않았으면 첫 품목을 보여준다. */
export function Forecast() {
  const reloadNotice = useReloadNotice();
  const router = useRouter();
  const pathname = usePathname();
  const chosen = useSearchParams().get("sku");
  const products = useApi("/api/products");
  const sku = chosen ?? products.data?.[0]?.sku;
  const product = useApi(sku ? "/api/products/{sku}" : null, { path: { sku: sku ?? "" } });

  if (products.data?.length === 0) return <NoSales />;
  const failed = [products, product].filter((state) => state.error);
  if (failed[0]?.error) {
    const retry = () => {
      for (const { reload } of failed) reload();
      reloadNotice();
    };
    return (
      <>
        <Failure error={failed[0].error} onRetry={retry} />
        {chosen && (
          <p className="state-extra">
            <button type="button" className="button" onClick={() => router.replace(pathname)}>
              첫 품목 보기
            </button>
          </p>
        )}
      </>
    );
  }
  if (!products.data || !product.data) return <Loading />;

  const { data } = product;
  const { model } = data;
  const switching = data.sku !== sku; // 새 품목이 올 때까지 이전 품목을 흐리게 남기고, 잘못 계산하지 않게 막는다
  return (
    <>
      <div className="page-head">
        <h1>판매량 예측과 재고 검토</h1>
      </div>
      <div className="filters">
        <label className="grow">
          품목
          <select value={sku} onChange={({ target }) => router.replace(`${pathname}?sku=${encodeURIComponent(target.value)}`, { scroll: false })}>
            {products.data.map((item) => (
              <option key={item.sku} value={item.sku}>
                {item.sku} {item.product_name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className={product.loading ? "content reloading" : "content"} aria-busy={product.loading} inert={switching}>
        {model ? <Summary product={data} model={model} /> : <OnHold />}
        <ForecastTrend product={data} />
        {model && <Replenishment key={data.sku} product={data} model={model} onModelChange={product.reload} />}
        {model && (
          <section className="card" aria-labelledby="comparison-title">
            <div className="card-head">
              <div>
                <h2 id="comparison-title">후보 모델 비교</h2>
                <p className="note">분석 대상 품목 전체의 성적입니다. 고른 품목만의 성적이 아닙니다.</p>
              </div>
            </div>
            <ModelComparison models={model.comparison} />
          </section>
        )}
      </div>
    </>
  );
}

function Summary({ product, model }: { product: Schemas["ProductDetail"]; model: Schemas["ActiveModel"] }) {
  const thisWeek = addDays(product.anchor_date, -6);
  const next = model.forecasts.find((forecast) => forecast.target_week === model.target_week);
  const bias = model.comparison.find((run) => run.is_active)?.test.bias ?? null;
  return (
    <>
      {underforecasts(bias) && (
        <p className="warning" role="note">
          <strong>과소예측 경향.</strong> 채택 모델은 테스트 구간에서 실제보다 적게 예측했습니다(Bias {percent(bias! * 100)}).
          다음 주도 예상보다 많이 팔릴 수 있으니 발주 검토량을 그대로 믿지 마세요.
        </p>
      )}
      <dl className="kpis">
        <div>
          <dt>다음 주 예상 판매량</dt>
          <dd className="value">{next ? `${decimal(next.predicted_units)}개` : "없음"}</dd>
          <dd className="note">
            예측 대상 주 {model.target_week} ~ {addDays(model.target_week, 6)}
          </dd>
        </div>
        <div>
          <dt>이번 주 판매량</dt>
          <dd className="value">{units(product.history.find((week) => week.week_start === thisWeek)?.sold_units ?? 0)}</dd>
          <dd className="note">
            {thisWeek} ~ {product.anchor_date}
          </dd>
        </div>
        <div>
          <dt>채택 모델</dt>
          <dd className="value">{algorithmName(model.algorithm)}</dd>
          <dd className="note">run_id {model.run_id}</dd>
        </div>
      </dl>
    </>
  );
}

function OnHold() {
  const admin = useUser().role === "admin";
  return (
    <section className="card" aria-labelledby="hold-title">
      <h2 id="hold-title">발주 검토 보류</h2>
      <p>
        채택한 모델이 없어 다음 주 판매량을 예측할 수 없습니다.{" "}
        {admin ? "AI 검증·운영 화면에서 모델을 학습하고 채택하면" : "관리자가 모델을 채택하면"} 예측과 발주 검토량이 나타납니다.
      </p>
    </section>
  );
}
