import { resolve } from "node:path";
import { defineConfig } from "@playwright/test";

// 포트와 계정은 docker compose와 같은 .env에서 읽는다. 이미 정해진 환경변수가 우선인 것도 같다.
process.loadEnvFile(resolve(__dirname, "../.env"));

export default defineConfig({
  testDir: "e2e",
  workers: 1, // 백엔드가 추론을 한 번에 하나만 처리한다
  reporter: "list",
  use: { baseURL: `http://127.0.0.1:${process.env.WEB_PORT ?? 3100}` },
});
