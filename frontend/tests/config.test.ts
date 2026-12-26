import { expect, test } from "vitest";
import config from "../next.config";

test("프록시 제한시간이 분석 제한시간 240초보다 10초 넘게 길다", () => {
  expect(config.experimental?.proxyTimeout).toBeGreaterThan(250_000);
});
