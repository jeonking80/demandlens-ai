import { createServer } from "node:http";

/**
 * 로컬 LLM(llama.cpp) 대신 답하는 서버. 백엔드가 접속하는 포트(LOCAL_LLM_CODER_URL)에 띄운다.
 * `answers`는 질문마다 돌려줄 SQL이다. 없는 질문에는 400을 준다.
 */
export async function startFakeLlm(answers: Record<string, string>): Promise<() => Promise<void>> {
  const port = Number(new URL(process.env.LOCAL_LLM_CODER_URL || "http://host.docker.internal:8081").port);
  const server = createServer(async (request, response) => {
    if (request.url === "/health") return void response.end("{}");
    let body = "";
    for await (const chunk of request) body += chunk;
    const sql = Object.entries(answers).find(([question]) => body.includes(question))?.[1];
    if (!sql) return void response.writeHead(400).end();
    const answer = { status: "ok", sql, explanation: "시험용 답", period_start: null, period_end: null, message: "" };
    const chunks = [
      { model: "fake-llm", choices: [{ finish_reason: null, delta: { content: JSON.stringify(answer) } }] },
      { model: "fake-llm", choices: [{ finish_reason: "stop", delta: {} }] },
      { model: "fake-llm", choices: [], usage: { prompt_tokens: 1, completion_tokens: 1 } },
    ];
    response.writeHead(200, { "Content-Type": "text/event-stream" });
    response.end([...chunks.map((chunk) => JSON.stringify(chunk)), "[DONE]"].map((data) => `data: ${data}\n\n`).join(""));
  });
  await new Promise<void>((resolve, reject) => {
    server.once("error", (error: NodeJS.ErrnoException) =>
      reject(error.code === "EADDRINUSE" ? new Error(`${port} 포트를 쓰는 로컬 LLM 서버를 끄고 다시 실행하세요.`) : error),
    );
    server.listen(port, "127.0.0.1", resolve);
  });
  return () =>
    new Promise((resolve) => {
      server.close(() => resolve());
      server.closeAllConnections();
    });
}
