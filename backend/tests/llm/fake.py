"""시험용 LLM 서버. 받은 요청을 기록하고 미리 정한 응답을 차례로 돌려준다."""

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ANSWER = {"status": "ok", "sql": "SELECT 1", "explanation": "설명", "period_start": None, "period_end": None,
          "message": ""}


@dataclass
class Reply:
    status: int = 200
    content: str = json.dumps(ANSWER)
    body: object = None  # 지정하면 이 값을 그대로 보낸다
    headers: dict = field(default_factory=dict)
    delay_s: float = 0
    hang: bool = False  # 접속한 쪽이 끊을 때까지 답하지 않는다


def sse(content: str) -> str:
    """llama.cpp가 답을 조금씩 보낼 때의 모양."""
    pieces = [content[i:i + 5] for i in range(0, len(content), 5)]
    chunks = [{"choices": [{"finish_reason": None, "delta": {"role": "assistant", "content": None}}]}]
    chunks += [{"choices": [{"finish_reason": None, "delta": {"content": piece}}]} for piece in pieces]
    chunks += [{"choices": [{"finish_reason": "stop", "delta": {}}]},
               {"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 7}}]
    chunks = [chunk | {"model": "fake-model"} for chunk in chunks]
    return "".join(f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"


class FakeLlm:
    """`replies`는 순서대로 쓴다. 함수 하나를 주면 요청을 보고 답을 고른다."""

    def __init__(self, *replies: Reply | Callable[[dict], Reply]):
        self.replies = list(replies) or [Reply()]  # 마지막 응답은 계속 반복한다
        self.requests: list[dict] = []
        self.headers: list[dict] = []
        self.spans: list[tuple[float, float]] = []
        self.disconnected = threading.Event()
        self.props: dict | None = None  # 서버가 알려주는 모델과 ctx. 읽을 때마다 `on_props`를 부른다
        self.on_props: Callable[[], None] = lambda: None
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                fake.on_props()
                data = json.dumps(fake.props).encode()
                self.send_response(200 if self.path == "/props" and fake.props else 503)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                started = time.monotonic()
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                fake.headers.append(dict(self.headers) | {"path": self.path})
                fake.requests.append(json.loads(raw))
                reply = fake.replies.pop(0) if len(fake.replies) > 1 else fake.replies[0]
                if callable(reply):
                    reply = reply(fake.requests[-1])
                if reply.hang:
                    self.connection.settimeout(10)
                    if self.connection.recv(1) == b"":
                        fake.disconnected.set()
                    return
                time.sleep(reply.delay_s)
                body = reply.body if reply.body is not None else {
                    "model": "fake-model",
                    "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": reply.content}}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7}}
                if reply.body is None and reply.status == 200 and fake.requests[-1].get("stream"):
                    body = sse(reply.content)
                data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
                fake.spans.append((started, time.monotonic()))
                try:
                    self.send_response(reply.status)
                    for name, value in ({"Content-Length": str(len(data))} | reply.headers).items():
                        self.send_header(name, value)
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass  # 기다리다 끊은 요청

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
