import type { Schemas } from "@/lib/api";

type Props = { product: Schemas["Product"]; selected: string | null; onSelect: (sku: string) => void };

export function ProductButton({ product, selected, onSelect }: Props) {
  return (
    <button type="button" className="product" aria-pressed={product.sku === selected} onClick={() => onSelect(product.sku)}>
      <span className="sku">{product.sku}</span> {product.product_name}
    </button>
  );
}
