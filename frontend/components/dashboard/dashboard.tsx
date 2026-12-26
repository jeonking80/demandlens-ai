"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Empty, Failure, Loading } from "@/components/state";
import { useReloadNotice, useUser } from "@/components/shell";
import type { Schemas } from "@/lib/api";
import { useApi } from "@/lib/use-api";
import { Changes } from "./changes";
import { Filters } from "./filters";
import { Kpis } from "./kpis";
import { TopProducts } from "./top-products";
import { Trend } from "./trend";

/** 조회 조건은 주소에 둔다. 새로 고치거나 주소를 공유해도 같은 화면이 나온다. */
export function Dashboard() {
  const user = useUser();
  const reloadNotice = useReloadNotice();
  const router = useRouter();
  const pathname = usePathname();
  const search = useSearchParams();
  const sku = search.get("sku");
  const query = { start_week: search.get("start") ?? undefined, end_week: search.get("end") ?? undefined };

  const dashboard = useApi("/api/dashboard", { query });
  const products = useApi("/api/products");
  const product = useApi(sku ? "/api/products/{sku}" : null, { path: { sku: sku ?? "" } });

  function change(next: { start?: string; end?: string; sku?: string }) {
    const params = new URLSearchParams(search);
    for (const [name, value] of Object.entries(next)) {
      if (value) params.set(name, value);
      else params.delete(name);
    }
    router.replace(params.size ? `${pathname}?${params}` : pathname, { scroll: false });
  }

  if (dashboard.error?.code === "NO_SALES_DATA") {
    return (
      <Empty title="아직 판매 데이터가 없습니다">
        <p>
          {user.role === "admin"
            ? "원본 파일을 적재하면 이 화면에 판매 현황이 나타납니다."
            : "관리자가 판매 데이터를 적재하면 이 화면에 판매 현황이 나타납니다."}
        </p>
      </Empty>
    );
  }
  const failed = [dashboard, products, product].filter((state) => state.error);
  if (failed[0]?.error) {
    const retry = () => {
      for (const { reload } of failed) reload();
      reloadNotice();
    };
    return (
      <>
        <Failure error={failed[0].error} onRetry={retry} />
        {search.size > 0 && (
          <p className="state-extra">
            <button type="button" className="button" onClick={() => router.replace(pathname)}>
              조회 조건 지우기
            </button>
          </p>
        )}
      </>
    );
  }
  if (!dashboard.data || !products.data) return <Loading />;

  const data = dashboard.data;
  // 품목을 불러오는 동안에는 보던 값을 흐리게 남긴다. 화면이 통째로 바뀌었다 돌아오면 깜빡여 보인다.
  const shown = sku && product.data ? ofProduct(data, product.data) : ofAll(data);
  const reloading = dashboard.loading || product.loading;

  return (
    <>
      <div className="page-head">
        <h1>판매 대시보드</h1>
      </div>
      <Filters available={data.available_weeks} query={query} products={products.data} sku={sku} onChange={change} />
      <div className={reloading ? "content reloading" : "content"} aria-busy={reloading}>
        <Kpis {...shown} anchorWeek={data.this_week.week_start} period={data.period} />
        <Trend title={shown.title} weekly={shown.weekly} period={data.period} />
        <div className="columns">
          <TopProducts products={data.top_products} period={data.period} selected={sku} onSelect={(sku) => change({ sku })} />
          <Changes changes={data.changes} week={data.this_week.week_start} selected={sku} onSelect={(sku) => change({ sku })} />
        </div>
      </div>
    </>
  );
}

export type Shown = {
  title: string;
  thisWeek: { sold_units: number; previous_units: number; change_pct: number | null };
  totals: Schemas["Totals"];
  weekly: Schemas["WeekTotals"][];
};

function ofAll(data: Schemas["Dashboard"]): Shown {
  return {
    title: `전체 ${data.product_count}개 품목`,
    thisWeek: data.this_week,
    totals: data.totals,
    weekly: data.weekly,
  };
}

function ofProduct(data: Schemas["Dashboard"], product: Schemas["ProductDetail"]): Shown {
  const { start_week, end_week } = data.period;
  const weekly = product.history.filter((week) => start_week <= week.week_start && week.week_start <= end_week);
  const sum = (field: keyof Schemas["Totals"]) => weekly.reduce((total, week) => total + week[field], 0);
  return {
    title: `${product.sku} ${product.product_name}`,
    thisWeek: data.changes.find((change) => change.sku === product.sku) ?? {
      sold_units: 0,
      previous_units: 0,
      change_pct: null,
    },
    totals: {
      sold_units: sum("sold_units"),
      gross_sales_gbp: sum("gross_sales_gbp"),
      return_units: sum("return_units"),
    },
    weekly,
  };
}
