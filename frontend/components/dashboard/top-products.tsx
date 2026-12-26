import type { Schemas } from "@/lib/api";
import { gbp, units } from "@/lib/format";
import { ProductButton } from "./product-button";

type Props = {
  products: Schemas["ProductSales"][];
  period: Schemas["Weeks"];
  selected: string | null;
  onSelect: (sku: string) => void;
};

export function TopProducts({ products, period, selected, onSelect }: Props) {
  const most = Math.max(...products.map((product) => product.sold_units), 1);
  return (
    <section className="card" aria-labelledby="top-title">
      <h2 id="top-title">판매량 상위 {products.length}개 품목</h2>
      <p className="note">
        {period.start_week} 주부터 {period.end_week} 주까지. 품목을 누르면 그 품목의 추이를 봅니다.
      </p>
      <ol className="bars">
        {products.map((product) => (
          <li key={product.sku} title={`판매액 ${gbp(product.gross_sales_gbp)}`}>
            <ProductButton product={product} selected={selected} onSelect={onSelect} />
            <span className="bar-row">
              <span className="bar" style={{ width: `${(product.sold_units / most) * 100}%` }} aria-hidden="true" />
              <span>{units(product.sold_units)}</span>
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
