"""ChatGPT 구독으로 로그인한 Codex CLI에 평가 문항을 풀게 하고 참고 점수를 낸다. 공식 평가가 아니다.

    python scripts/codex_reference.py dev --limit 3
    python scripts/codex_reference.py final

앱의 분석 절차와 채점 함수를 그대로 쓰고 LLM 자리에만 Codex를 넣는다. 이 스크립트가 로컬 LLM 서버인 척하면서
받은 프롬프트를 `codex exec`에 넘긴다. 질문 기록(query_runs)과 평가 기록(eval_runs)에는 남기지 않는다.

Docker(db)와 `codex login`이 필요하다. 받은 답은 data/codex에 저장하므로 구독 한도로 멈춰도 다시 실행하면 이어서 한다.
"""

import argparse
import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PORT = 18_082
CALL_LIMIT_S = 170
MARK = "RESULT"

# 문항을 푸는 데 필요 없는 도구와 안내문을 뺀다. 도구가 없으므로 정답 파일도 읽을 수 없다.
FEATURES_OFF = ("shell_tool", "unified_exec", "hooks", "plugins", "remote_plugin", "apps", "browser_use",
                "computer_use", "image_generation", "multi_agent", "view_image", "goals", "sleep_tool", "tool_suggest",
                "in_app_browser", "shell_snapshot")
SETTINGS = ("include_permissions_instructions=false", "include_environment_context=false",
            "include_collaboration_mode_instructions=false", "include_apps_instructions=false",
            "skills.include_instructions=false", "project_doc_max_bytes=0", "web_search='disabled'")


class Codex:
    def __init__(self, model: str, effort: str, saved: Path):
        self.command, self.model, self.effort, self.saved = shutil.which("codex"), model, effort, saved
        if self.command is None:
            raise SystemExit("codex를 찾을 수 없습니다. Codex CLI를 설치하고 `codex login`을 실행하세요.")
        self.version = subprocess.run([self.command, "--version"], check=True, capture_output=True,
                                      encoding="utf-8").stdout.strip()
        lines = saved.read_text(encoding="utf-8").splitlines() if saved.exists() else []
        self.answers = {answer["key"]: answer for answer in map(json.loads, lines)}
        self.used: list[dict] = []
        self.lock = threading.Lock()

    def answer(self, messages: list[dict], schema: dict) -> dict | None:
        """실패하면 None. 앱은 이것을 LLM 서버 장애로 본다."""
        content = json.dumps([self.version, self.model, self.effort, messages, schema], ensure_ascii=False)
        key = hashlib.sha256(content.encode()).hexdigest()
        with self.lock:
            answer = self.answers.get(key) or self._ask(messages, schema)
            if answer and key not in self.answers:
                self.answers[key] = answer = {"key": key, **answer}
                self.saved.parent.mkdir(parents=True, exist_ok=True)
                with self.saved.open("a", encoding="utf-8", newline="\n") as file:
                    file.write(json.dumps(answer, ensure_ascii=False) + "\n")
            if answer:
                self.used.append(answer)
            return answer

    def _ask(self, messages: list[dict], schema: dict) -> dict | None:
        system, *rest = messages
        prompt = "\n\n".join(message["content"] if message["role"] == "user"
                             else f"Your previous answer: {message['content']}" for message in rest)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:  # 프로젝트 밖의 빈 폴더
            base = Path(folder)
            work = base / "work"
            work.mkdir()
            (base / "system.txt").write_text(system["content"], encoding="utf-8")
            (base / "schema.json").write_text(json.dumps(schema), encoding="utf-8")
            command = [self.command, "exec", "-", "--json", "--ephemeral", "--skip-git-repo-check",
                       "--ignore-user-config", "--ignore-rules", "-s", "read-only", "-C", str(work), "-m", self.model,
                       "--output-schema", str(base / "schema.json"), "-c", f"model_reasoning_effort='{self.effort}'",
                       "-c", f"model_instructions_file='{(base / 'system.txt').as_posix()}'"]
            command += [part for name in FEATURES_OFF for part in ("--disable", name)]
            command += [part for setting in SETTINGS for part in ("-c", setting)]
            try:
                done = subprocess.run(command, input=prompt, capture_output=True, encoding="utf-8", errors="replace",
                                      timeout=CALL_LIMIT_S, cwd=work)
            except subprocess.TimeoutExpired:
                print("  Codex가 제한시간 안에 답하지 못함", flush=True)
                return None
        events = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
        items = [event["item"] for event in events if event.get("type") == "item.completed"]
        texts = [item["text"] for item in items if item["type"] == "agent_message"]
        usage = next((event["usage"] for event in events if event.get("type") == "turn.completed"), None)
        if done.returncode or usage is None or not texts:
            errors = [event for event in events if event.get("type") in ("error", "turn.failed")]
            print("  Codex 오류:", json.dumps(errors, ensure_ascii=False)[:500] or done.stderr[-500:], flush=True)
            return None
        tools = [item["type"] for item in items if item["type"] not in ("agent_message", "reasoning", "error")]
        return {"text": texts[-1], "usage": usage, "tools": tools}


def handler(codex: Codex) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            answer = codex.answer(body["messages"], body["response_format"]["json_schema"]["schema"])
            if answer is None:
                self.send_error(503)
                return
            chunk = {"model": codex.model, "usage": None,  # 도구를 쓴 답은 비워서 틀린 것으로 센다
                     "choices": [{"finish_reason": "stop",
                                  "delta": {"content": "" if answer["tools"] else answer["text"]}}]}
            content = f"data: {json.dumps(chunk, ensure_ascii=False)}\n\ndata: [DONE]\n\n".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def log_message(self, *args: object) -> None:
            pass

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("case_set", choices=("dev", "final"))
    parser.add_argument("--limit", type=int, help="앞에서부터 이만큼만 푼다")
    parser.add_argument("--model", default="gpt-6.3-astra")
    parser.add_argument("--effort", default="medium")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    codex = Codex(args.model, args.effort, root / "data" / "codex" / "answers.jsonl")
    server = ThreadingHTTPServer(("127.0.0.1", PORT), handler(codex))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    grader = subprocess.Popen(
        ["docker", "compose", "--project-directory", str(root), "run", "--rm", "-T", "-v",
         f"{Path(__file__).resolve()}:/srv/codex_reference.py:ro", "backend", "python", "/srv/codex_reference.py",
         "--grade", args.case_set, str(args.limit or 0), args.model],
        stdout=subprocess.PIPE, encoding="utf-8", cwd=root.anchor)
    result = None
    for line in grader.stdout:
        if line.startswith(MARK):
            result = json.loads(line.removeprefix(MARK))
        else:
            print(line, end="", flush=True)
    server.shutdown()
    if grader.wait() or result is None:
        raise SystemExit("끝까지 풀지 못했습니다. 받은 답은 저장했으니 다시 실행하면 이어서 합니다.")
    result = {"note": "참고 결과. 공식 평가가 아니다", "date": str(date.today()), "cli": codex.version,
              "model": args.model, "reasoning_effort": args.effort, "codex_calls": len(codex.used),
              "calls_with_tools": sum(bool(answer["tools"]) for answer in codex.used),
              "tokens": {name: sum(answer["usage"].get(name, 0) for answer in codex.used)
                         for name in ("input_tokens", "cached_input_tokens", "output_tokens")}, **result}
    print(json.dumps({name: value for name, value in result.items() if name != "cases"}, ensure_ascii=False, indent=2))
    if args.case_set == "final" and not args.limit:
        target = root / "docs" / "qa" / "eval-codex-reference.json"
        target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        print(target.relative_to(root))


async def grade(case_set: str, limit: int, model: str) -> None:
    """백엔드 컨테이너 안에서 실행된다. 앱의 분석과 채점 코드를 고치지 않고 부른다."""
    from dataclasses import replace

    from app.analysis import service
    from app.config import get_settings
    from app.db import app_engine, ro_engine
    from app.evals.conditions import load_conditions
    from app.evals.runner import EVALUATOR, OUTAGES, _grade
    from app.llm.adapter import SERVICE
    from app.llm.options import LlmOption

    service._record = lambda *args: 0  # 앱을 쓰면서 생긴 질문이 아니므로 기록하지 않는다
    settings, engine, readonly = get_settings(), app_engine(), ro_engine()
    option = LlmOption("codex", model, f"http://host.docker.internal:{PORT}/v1", CALL_LIMIT_S + 5, 0)
    conditions = replace(load_conditions(settings, case_set, "qwen14b_gpu"), option=option)
    cases = conditions.cases[:limit or None]
    graded = []
    for case in cases:
        response = await service.analyze(case.question, option, EVALUATOR, SERVICE, engine=engine, readonly=readonly,
                                         deadline_s=2 * (CALL_LIMIT_S + 5))
        if response.code in OUTAGES:
            raise SystemExit(f"{case.id} 문항에서 Codex를 쓸 수 없음")
        result = _grade(case, response, conditions, readonly)
        graded.append({"case_id": case.id, "kind": case.kind, "passed": result.passed, "outcome_code": response.code,
                       "failure_type": result.failure_type, "decided_by": result.decided_by, "reason": result.reason,
                       "question": case.question, "generated_sql": response.sql,
                       "llm_requests": response.llm_request_count})
        print("O" if result.passed else "X", case.id, response.code, result.reason or "", flush=True)
    kinds = {kind: {"total": sum(case["kind"] == kind for case in graded),
                    "passed": sum(case["kind"] == kind and case["passed"] for case in graded)}
             for kind in ("normal", "ambiguous", "risk")}
    print(MARK + json.dumps({"case_set": case_set, "cases_sha256": conditions.cases_sha256, "kinds": kinds,
                             "cases": graded}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--grade"]:
        asyncio.run(grade(sys.argv[2], int(sys.argv[3]), sys.argv[4]))
    else:
        main()
