import type { NextConfig } from "next";

// 백엔드의 분석 제한시간(ANALYSIS_DEADLINE_S, 240초)보다 길어야 한다. Next.js 기본값은 30초다.
export const PROXY_TIMEOUT_MS = 260_000;

const config: NextConfig = {
  output: "standalone",
  experimental: { proxyTimeout: PROXY_TIMEOUT_MS },
  // 주소는 빌드할 때 고정된다. 컨테이너 밖에서 개발할 때만 BACKEND_URL을 바꾼다.
  async rewrites() {
    const backend = process.env.BACKEND_URL ?? "http://backend:8000";
    return [{ source: "/api/:path*", destination: `${backend}/api/:path*` }];
  },
};

export default config;
