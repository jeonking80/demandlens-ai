"""LLM 호출. 세 선택지 모두 OpenAI 호환 주소를 쓴다.

실패했다고 다른 모델로 바꿔 부르지 않는다. 로컬 모델이 꺼졌을 때 질문이 외부로 나가는 일을 막기 위해서다.
"""

import asyncio
import json
import logging
import random
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace

import httpx

from app.llm.options import LlmOption

logger = logging.getLogger(__name__)

QUEUE_LIMIT_S = 30
CONNECT_LIMIT_S = 5
MAX_RESEND_WAIT_S = 120
POLL_S = 0.05

# 추론은 한 번에 1개만 한다. 맨 앞에 있는 호출이 추론하고 나머지는 온 순서대로 기다린다.
# 화면 요청(이벤트 루프)과 평가(워커 스레드)가 함께 쓰므로 asyncio.Lock으로는 막을 수 없다.
# 백엔드를 여러 프로세스로 돌리면 이 줄이 프로세스마다 따로 생긴다.
_queue: deque[object] = deque()


class LlmError(Exception):
    code = "LLM_ERROR"
    message = "LLM 호출에 실패했습니다."

    def __init__(self, message: str | None = None):
        super().__init__(message or self.message)


class LlmBusy(LlmError):
    code = "LLM_BUSY"
    message = "다른 질문을 처리하고 있습니다. 잠시 뒤 다시 시도하세요."


class LlmTimeout(LlmError):
    code = "LLM_TIMEOUT"
    message = "LLM이 제한시간 안에 답하지 못했습니다."


class LlmUnavailable(LlmError):
    code = "LLM_UNAVAILABLE"
    message = "LLM 서버를 쓸 수 없습니다."


@dataclass(frozen=True)
class CallPolicy:
    max_resends: int
    exclude_wait: bool  # 대기열과 재호출에 쓴 시간을 요청 전체 기한에서 뺄지


SERVICE = CallPolicy(max_resends=0, exclude_wait=False)
EVALUATION = CallPolicy(max_resends=3, exclude_wait=True)


@dataclass
class CallStats:
    """질문 1건의 누적 기록. 예외로 끝나도 그때까지의 값이 남는다."""

    queue_wait_ms: int = 0
    resend_count: int = 0
    resend_wait_ms: int = 0  # 실패한 요청에 쓴 시간을 포함하고, 대기열 시간은 뺀다


class Deadline:
    """요청 전체의 마감 시각."""

    def __init__(self, seconds: float, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._end = clock() + seconds

    def remaining(self) -> float:
        return self._end - self._clock()

    def extend(self, seconds: float) -> None:
        self._end += seconds


@dataclass(frozen=True)
class Reply:
    """HTTP 응답에서 필요한 것만 옮긴 값."""

    status: int
    retry_after: float | None = None
    daily_quota_exhausted: bool = False
    body: object = None
    elapsed_ms: int = 0


@dataclass(frozen=True)
class LlmResult:
    content: str
    prompt_tokens: int | None
    completion_tokens: int | None
    llm_ms: int
    model: str | None = None  # 서버가 알려준 실제 모델. 8081 포트에는 14B 대신 7B가 떠 있을 수 있다


def effective_policy(option_name: str, policy: CallPolicy) -> CallPolicy:
    """로컬 서버의 5xx는 한도 문제가 아니라 장애이므로 다시 보내지 않고 바로 드러낸다."""
    return policy if option_name == "gemini" else replace(policy, max_resends=0)


async def generate(option: LlmOption, messages: list[dict], schema: dict, deadline: Deadline, policy: CallPolicy,
                   stats: CallStats) -> LlmResult:
    request = {
        "model": option.model,
        "messages": messages,
        "max_tokens": option.max_tokens,
        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}},
    }
    if not option.is_external:
        # llama.cpp는 답을 한 번에 보내는 방식이면 연결이 끊겨도 끝까지 추론한다. 조금씩 보내게 하면 바로 멈춘다.
        request |= {"temperature": 0, "stream": True, "stream_options": {"include_usage": True}}

    async def send(timeout: float) -> Reply:
        async with _turn(deadline, policy, stats):
            return await _post(option, request, min(timeout, deadline.remaining()))

    reply = await send_with_resend(send, effective_policy(option.name, policy), stats, deadline, option.timeout_s,
                                   clock=time.monotonic, sleep=_resend_sleep, jitter=_jitter)
    if reply.status != 200:
        raise LlmUnavailable
    return _result(option, reply)


async def send_with_resend(send: Callable[[float], Awaitable[Reply]], policy: CallPolicy, stats: CallStats,
                           deadline: Deadline, call_limit: float, clock: Callable[[], float],
                           sleep: Callable[[float], Awaitable[None]], jitter: Callable[[], float]) -> Reply:
    """429와 5xx만 같은 내용으로 다시 보낸다."""
    for n in range(policy.max_resends + 1):
        started, queued_ms = clock(), stats.queue_wait_ms
        reply = await send(min(call_limit, deadline.remaining()))
        if reply.status != 429 and reply.status < 500:
            return reply
        wait = reply.retry_after if reply.retry_after is not None else 10 * 2**n + jitter()
        if n == policy.max_resends or reply.daily_quota_exhausted or wait > MAX_RESEND_WAIT_S:
            break
        await sleep(wait)
        lost = clock() - started - (stats.queue_wait_ms - queued_ms) / 1000  # 대기열 시간은 이미 따로 셌다
        stats.resend_count += 1
        stats.resend_wait_ms += round(lost * 1000)
        if policy.exclude_wait:
            deadline.extend(lost)
    raise LlmUnavailable


async def _resend_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _jitter() -> float:
    return random.uniform(0, 5)


@asynccontextmanager
async def _turn(deadline: Deadline, policy: CallPolicy, stats: CallStats) -> AsyncIterator[None]:
    """차례가 될 때까지 기다린다. 취소되거나 실패해도 줄에서 빠진다."""
    ticket, started = object(), time.monotonic()
    _queue.append(ticket)
    try:
        try:
            while _queue[0] is not ticket:
                if time.monotonic() - started >= QUEUE_LIMIT_S:
                    raise LlmBusy
                if not policy.exclude_wait and deadline.remaining() <= 0:
                    raise LlmTimeout
                await asyncio.sleep(POLL_S)
        finally:
            waited = time.monotonic() - started
            stats.queue_wait_ms += round(waited * 1000)
            if policy.exclude_wait:
                deadline.extend(waited)
        yield
    finally:
        _queue.remove(ticket)


async def _post(option: LlmOption, request: dict, timeout: float) -> Reply:
    """httpx의 제한시간은 조각 하나를 받을 때마다 다시 시작하므로 전체 시간은 따로 잰다.

    시간 초과나 취소로 빠져나가면 연결이 닫히고 로컬 서버는 추론을 멈춘다.
    """
    if timeout <= 0:
        raise LlmTimeout
    headers = {"Authorization": f"Bearer {option.api_key.get_secret_value()}"} if option.api_key else {}
    started = time.monotonic()
    try:
        async with (asyncio.timeout(timeout),
                    httpx.AsyncClient(timeout=httpx.Timeout(None, connect=CONNECT_LIMIT_S)) as client):
            response = await client.post(f"{option.base_url}/chat/completions", json=request, headers=headers)
    except TimeoutError:
        raise LlmTimeout from None
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        logger.warning("LLM 연결 실패: %s %s", option.name, type(error).__name__)
        raise LlmUnavailable from None
    elapsed_ms = round((time.monotonic() - started) * 1000)
    try:
        streamed = response.status_code == 200 and "stream" in request
        body = _join_stream(response.content) if streamed else response.json()
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        body = None
    if response.status_code != 200:  # 오류 본문에는 질문이나 키가 섞일 수 있어 상태 코드만 남긴다
        logger.warning("LLM 오류 응답: %s HTTP %s", option.name, response.status_code)
        retry_after, daily = _quota(response.headers.get("Retry-After", ""), body)
        return Reply(response.status_code, retry_after, daily, elapsed_ms=elapsed_ms)
    return Reply(200, body=body, elapsed_ms=elapsed_ms)


def _join_stream(content: bytes) -> dict | None:
    """조각으로 온 답을 한 번에 받은 답과 같은 모양으로 합친다. 끝 표시가 없으면 도중에 끊긴 것이다."""
    parts, finish_reason, usage, model = [], None, None, None
    for line in content.split(b"\n"):
        if not line.startswith(b"data:"):
            continue
        data = line.removeprefix(b"data:").strip()
        if data == b"[DONE]":
            return {"choices": [{"finish_reason": finish_reason, "message": {"content": "".join(parts)}}],
                    "usage": usage, "model": model}
        chunk = json.loads(data)
        for choice in chunk["choices"]:  # 도중에 난 오류에는 choices가 없다
            parts.append(choice["delta"].get("content") or "")
            finish_reason = choice.get("finish_reason") or finish_reason
        usage, model = chunk.get("usage") or usage, chunk.get("model") or model
    return None


def _quota(header: str, body: object) -> tuple[float | None, bool]:
    """서버가 알려준 대기 시간(초)과 일일 한도를 다 썼는지."""
    wait = float(header) if re.fullmatch(r"\d+", header) else None
    daily = False
    if isinstance(body, list) and body:  # Gemini의 호환 주소는 오류를 목록으로 감싸 보내기도 한다
        body = body[0]
    error = body.get("error") if isinstance(body, dict) else None
    details = error.get("details") if isinstance(error, dict) else None
    for detail in details if isinstance(details, list) else []:
        if not isinstance(detail, dict):
            continue
        delay = re.fullmatch(r"(\d+(?:\.\d+)?)s", str(detail.get("retryDelay")))
        if delay:
            wait = float(delay[1])
        violations = detail.get("violations")
        for violation in violations if isinstance(violations, list) else []:
            daily = daily or isinstance(violation, dict) and "PerDay" in str(violation.get("quotaId"))
    return wait, daily


def _result(option: LlmOption, reply: Reply) -> LlmResult:
    try:
        choice = reply.body["choices"][0]
        content = choice["message"].get("content")
        usage = reply.body.get("usage") or {}
        tokens = usage.get("prompt_tokens"), usage.get("completion_tokens")
        model = reply.body.get("model")
    except (KeyError, IndexError, TypeError, AttributeError):
        logger.warning("LLM 응답 형식 오류: %s", option.name)
        raise LlmUnavailable from None
    if choice.get("finish_reason") != "stop":  # 답이 잘렸거나 걸러졌다. 스키마 검사에서 실패로 드러난다
        logger.warning("LLM 답이 끝까지 오지 않음: %s", option.name)
    return LlmResult(content if isinstance(content, str) else "", *tokens, llm_ms=reply.elapsed_ms,
                     model=model if isinstance(model, str) else None)
