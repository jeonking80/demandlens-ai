"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { ApiError, post, type Schemas } from "@/lib/api";

export function LoginForm() {
  const router = useRouter();
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    setSending(true);
    setMessage("");
    try {
      await post<Schemas["User"]>("/api/auth/login", {
        username: form.get("username"),
        password: form.get("password"),
      } satisfies Record<keyof Schemas["LoginRequest"], unknown>);
      router.replace("/dashboard");
    } catch (error) {
      setMessage(error instanceof ApiError ? error.message : "로그인하지 못했습니다.");
      setSending(false);
    }
  }

  return (
    // 스크립트를 불러오기 전에 제출해도 비밀번호가 주소에 남지 않도록 post로 둔다.
    <form method="post" onSubmit={submit}>
      <label>
        아이디
        <input name="username" autoComplete="username" required maxLength={100} />
      </label>
      <label>
        비밀번호
        <input name="password" type="password" autoComplete="current-password" required maxLength={200} />
      </label>
      {message && (
        <p role="alert" className="form-error">
          {message}
        </p>
      )}
      <button type="submit" className="button primary" disabled={sending}>
        {sending ? "확인하는 중" : "로그인"}
      </button>
    </form>
  );
}
