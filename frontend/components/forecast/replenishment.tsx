"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, post, type Schemas } from "@/lib/api";
import { decimal, units } from "@/lib/format";

const FIELDS = [
  { name: "available_units", label: "가상 판매 가능 재고" },
  { name: "inbound_units", label: "가상 입고 예정량" },
  { name: "safety_stock", label: "가상 안전재고" },
] as const;

type Props = {
  product: Schemas["ProductDetail"];
  model: Schemas["ActiveModel"];
  onModelChange: () => void;
};

/** 예측값은 보내지 않는다. 서버가 채택 모델에서 읽어 계산하고 기록한다. */
export function Replenishment({ product, model, onModelChange }: Props) {
  const router = useRouter();
  const { inventory } = product;
  const [result, setResult] = useState<Schemas["Preview"]>();
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const request = useRef<AbortController>(null);
  useEffect(() => () => request.current?.abort(), []);

  /** 입력을 고치면 앞의 결과는 더 이상 그 입력의 답이 아니다. */
  function clear() {
    request.current?.abort();
    setResult(undefined);
    setMessage("");
    setSending(false);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const value = (name: (typeof FIELDS)[number]["name"]) => Number(form.get(name));
    clear();
    const controller = new AbortController();
    request.current = controller;
    setSending(true);
    try {
      const body = {
        sku: product.sku,
        available_units: value("available_units"),
        inbound_units: value("inbound_units"),
        safety_stock: value("safety_stock"),
      } satisfies Schemas["PreviewRequest"];
      const preview = await post<Schemas["Preview"]>("/api/replenishment/preview", body, controller.signal);
      if (controller.signal.aborted) return;
      setResult(preview);
      if (preview.run_id !== model.run_id) onModelChange();
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof ApiError && error.status === 401) return router.replace("/login");
      setMessage(error instanceof ApiError ? error.message : "계산하지 못했습니다.");
      if (error instanceof ApiError && error.code === "NO_ACTIVE_MODEL") onModelChange();
    }
    setSending(false);
  }

  return (
    <section className="card" aria-labelledby="review-title">
      <div className="card-head">
        <div>
          <h2 id="review-title">재고와 발주 검토</h2>
          <p className="note">
            {product.sku} {product.product_name}. {model.target_week} 주에 필요한 수량
          </p>
        </div>
        <p className="tags">
          <span>가상 데이터</span>
          <span>실제 발주가 아님</span>
        </p>
      </div>
      <p className="note">
        원본 데이터에는 재고가 없어 {inventory ? "가상으로 만든 값을 미리 넣어 두었습니다. 바꿔서 계산할 수 있습니다." : "값을 직접 넣어야 합니다."}
      </p>
      <form className="review" onSubmit={submit} onChange={clear}>
        {FIELDS.map(({ name, label }) => (
          <label key={name}>
            {label}
            <input type="number" name={name} defaultValue={inventory?.[name]} min={0} max={10_000_000} step={1} required />
          </label>
        ))}
        <button type="submit" className="button primary" disabled={sending}>
          {sending ? "계산하는 중" : "발주 검토량 계산"}
        </button>
      </form>
      <p className="formula">
        발주 검토량 = 예상 판매량 + 안전재고 − 판매 가능 재고 − 입고 예정량
        <span className="note"> 소수는 올리고, 0보다 작으면 0으로 봅니다.</span>
      </p>
      {message && (
        <p role="alert" className="form-error">
          {message}
        </p>
      )}
      <div role="status">{result && <Result preview={result} />}</div>
    </section>
  );
}

function Result({ preview }: { preview: Schemas["Preview"] }) {
  const { predicted_units, safety_stock, available_units, inbound_units, suggested_order_units } = preview;
  const exact = Math.round((predicted_units + safety_stock - available_units - inbound_units) * 100) / 100;
  return (
    <div className="review-result">
      <p>
        발주 검토량 <strong>{units(suggested_order_units)}</strong>
      </p>
      <p className="number">
        {decimal(predicted_units)} + {decimal(safety_stock)} − {decimal(available_units)} − {decimal(inbound_units)} ={" "}
        {decimal(exact)}
        {exact < 0 ? " → 0보다 작아 0" : Number.isInteger(exact) ? "" : ` → 올려서 ${decimal(suggested_order_units)}`}
      </p>
      <p className="note">
        가상 재고로 계산한 참고값이며 실제 발주가 아닙니다. 공급 기간과 최소 주문 수량은 반영하지 않았습니다. 최종 결정은 담당자가 합니다.
      </p>
      <p className="note">
        검토 기록 {preview.review_id}번. 예측 모델 run_id {preview.run_id}, 기준일 {preview.anchor_date}
      </p>
    </div>
  );
}
