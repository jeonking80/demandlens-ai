import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, test, vi } from "vitest";
import LoginPage from "@/app/login/page";
import { address, go } from "./navigation";
import { failure, serve, STAFF } from "./server";

vi.mock("next/navigation", () => import("./navigation"));
beforeEach(() => go("/login"));

async function submit() {
  render(<LoginPage />);
  await userEvent.type(screen.getByLabelText("아이디"), "staff");
  await userEvent.type(screen.getByLabelText("비밀번호"), "secret");
  await userEvent.click(screen.getByRole("button", { name: "로그인" }));
}

test("로그인하면 대시보드로 간다", async () => {
  const requests = serve({ "/api/auth/login": [200, STAFF] });
  await submit();
  expect(address()).toBe("/dashboard");
  expect(requests).toHaveLength(1);
  expect(JSON.parse(String(requests[0].init?.body))).toEqual({ username: "staff", password: "secret" });
});

test("틀리면 이유를 보여주고 다시 시도할 수 있다", async () => {
  serve({ "/api/auth/login": [401, failure("INVALID_CREDENTIALS", "아이디나 비밀번호가 맞지 않습니다.")] });
  await submit();
  expect((await screen.findByRole("alert")).textContent).toBe("아이디나 비밀번호가 맞지 않습니다.");
  expect(address()).toBe("/login");
  expect(screen.getByRole<HTMLButtonElement>("button", { name: "로그인" }).disabled).toBe(false);
});
