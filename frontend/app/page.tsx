import { redirect } from "next/navigation";

export default function Home() {
  redirect("/dashboard"); // 로그인하지 않았으면 거기서 로그인 화면으로 간다
}
