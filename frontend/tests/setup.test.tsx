import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import Home from "@/app/page";
import config from "../next.config";

test("첫 화면에 서비스 이름과 데이터 출처 성격이 보인다", () => {
  const html = renderToStaticMarkup(<Home />);
  expect(html).toContain("DemandLens AI");
  expect(html).toContain("공개 과거 데이터");
});

test("프록시 제한시간이 분석 제한시간 240초보다 10초 넘게 길다", () => {
  expect(config.experimental?.proxyTimeout).toBeGreaterThan(250_000);
});
