import type { Metadata } from "next";
import { LoginForm } from "@/components/login-form";

export const metadata: Metadata = { title: "로그인 | DemandLens AI" };

export default function LoginPage() {
  return (
    <main className="login">
      <h1>DemandLens AI</h1>
      <p>공개 과거 데이터로 만든 판매 분석과 판매량 예측 데모입니다.</p>
      <LoginForm />
    </main>
  );
}
