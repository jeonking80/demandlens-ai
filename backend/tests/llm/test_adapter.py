import asyncio
import threading
import time
from dataclasses import replace

import pytest

from app.config import Settings
from app.llm import adapter
from app.llm.adapter import (
    EVALUATION,
    SERVICE,
    CallPolicy,
    CallStats,
    Deadline,
    LlmBusy,
    LlmTimeout,
    LlmUnavailable,
    Reply,
    effective_policy,
    generate,
    send_with_resend,
)
from app.llm.options import llm_options
from app.llm.schema import ANSWER_SCHEMA
from tests.llm.fake import ANSWER, sse
from tests.llm.fake import Reply as Fake

MESSAGES = [{"role": "system", "content": "규칙"}, {"role": "user", "content": "질문"}]
KEY = "gemini-secret-123"
CLOSED = "http://127.0.0.1:9/v1"


def option(name, url, **changes):
    options = llm_options(Settings(local_llm_router_url="http://r", local_llm_coder_url="http://c", gemini_api_key=KEY))
    return replace(options[name], base_url=url, **changes)


def call(target, policy=SERVICE, stats=None, seconds=240):
    stats = stats if stats is not None else CallStats()
    return asyncio.run(generate(target, MESSAGES, ANSWER_SCHEMA, Deadline(seconds), policy, stats))


@pytest.fixture
def no_wait(monkeypatch):
    """재호출 대기를 건너뛰고 기다리려던 시간만 기록한다."""
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(adapter, "_resend_sleep", sleep)
    monkeypatch.setattr(adapter, "_jitter", lambda: 1.5)
    return waits


@pytest.mark.parametrize("name", ["local_router", "local_coder", "gemini"])
def test_every_option_returns_the_same_shape(fake_llm, name):
    server, stats = fake_llm(), CallStats()
    result = call(option(name, server.url), stats=stats)
    assert (result.content, result.prompt_tokens, result.completion_tokens) == (server.replies[0].content, 11, 7)
    assert result.llm_ms >= 0
    assert result.model == "fake-model"  # 요청한 이름이 아니라 서버가 알려준 이름
    assert (stats.resend_count, stats.resend_wait_ms) == (0, 0)
    request, = server.requests
    assert request["messages"] == MESSAGES
    assert request["response_format"] == {
        "type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": ANSWER_SCHEMA}}
    assert server.headers[0]["path"] == "/v1/chat/completions"


def test_only_gemini_gets_the_key_and_no_temperature(fake_llm):
    local, gemini = fake_llm(), fake_llm()
    call(option("local_coder", local.url))
    call(option("gemini", gemini.url))
    assert "Authorization" not in local.headers[0]
    assert local.requests[0]["temperature"] == 0
    assert gemini.headers[0]["Authorization"] == f"Bearer {KEY}"
    assert "temperature" not in gemini.requests[0]


def test_only_local_answers_are_streamed(fake_llm):
    """llama.cpp는 조금씩 보내는 방식일 때만 연결이 끊긴 것을 알고 추론을 멈춘다(docs/qa/llm-adapter.md)."""
    local, gemini = fake_llm(Fake(content="한글과 \u2028 줄바꿈\n")), fake_llm()
    assert call(option("local_router", local.url)).content == "한글과 \u2028 줄바꿈\n"
    call(option("gemini", gemini.url))
    assert local.requests[0]["stream"] is True
    assert "stream" not in gemini.requests[0]


@pytest.mark.parametrize("body", [
    sse("답").replace("data: [DONE]", ""),
    'data: {"error": {"message": "x"}}\n\ndata: [DONE]\n\n',
    sse("답").replace('"delta"', '"other"')])
def test_a_broken_stream_is_unavailable(fake_llm, body):
    with pytest.raises(LlmUnavailable):
        call(option("local_coder", fake_llm(Fake(body=body)).url))


def test_slow_inference_is_a_timeout(fake_llm):
    server = fake_llm(Fake(hang=True))
    started = time.monotonic()
    with pytest.raises(LlmTimeout):
        call(option("local_coder", server.url, timeout_s=0.3))
    with pytest.raises(LlmTimeout):  # 요청 전체의 남은 시간이 더 짧으면 그것을 따른다
        call(option("local_coder", server.url, timeout_s=60), seconds=0.3)
    assert time.monotonic() - started < 3
    assert server.disconnected.wait(3)


def test_a_slowly_dripping_answer_is_also_a_timeout(fake_llm):
    server = fake_llm(Fake(delay_s=0.2, body="{" + " " * 10))
    with pytest.raises(LlmTimeout):
        call(option("local_coder", server.url, timeout_s=0.1))


@pytest.mark.parametrize("reply", [
    Fake(status=500, body="x"), Fake(status=400, body={"error": {"message": "x"}}), Fake(body="not json"),
    Fake(body={"choices": []}), Fake(body=[1])])
def test_broken_servers_are_unavailable(fake_llm, reply):
    with pytest.raises(LlmUnavailable):
        call(option("local_coder", fake_llm(reply).url))


def test_empty_content_is_left_to_the_schema_check(fake_llm):
    body = {"choices": [{"finish_reason": "content_filter", "message": {"role": "assistant"}}]}
    result = call(option("gemini", fake_llm(Fake(body=body)).url))
    assert (result.content, result.prompt_tokens) == ("", None)


@pytest.mark.parametrize("name", ["local_router", "local_coder"])
def test_local_failure_never_reaches_gemini(fake_llm, monkeypatch, name):
    gemini = fake_llm()
    monkeypatch.setattr("app.llm.options.GEMINI_BASE_URL", gemini.url)
    for policy in (SERVICE, EVALUATION):
        with pytest.raises(LlmUnavailable):
            call(option(name, CLOSED), policy)
    assert gemini.requests == []


def test_inferences_never_overlap_even_across_threads(fake_llm):
    """평가는 워커 스레드에서, 화면 요청은 서버의 이벤트 루프에서 돈다."""
    server = fake_llm(Fake(delay_s=0.3))
    stats = [CallStats(), CallStats(), CallStats()]
    threads = [threading.Thread(target=call, args=(option("local_coder", server.url), SERVICE, one)) for one in stats]
    [thread.start() for thread in threads]
    [thread.join() for thread in threads]
    spans = sorted(server.spans)
    assert len(spans) == 3
    assert all(first[1] <= second[0] for first, second in zip(spans, spans[1:], strict=False))
    waits = sorted(one.queue_wait_ms for one in stats)
    assert waits[0] < 200 and waits[1] >= 200 and waits[2] >= 500


def test_waiting_too_long_is_busy(fake_llm, monkeypatch):
    monkeypatch.setattr(adapter, "QUEUE_LIMIT_S", 0.3)
    server = fake_llm(Fake(delay_s=1))
    thread = threading.Thread(target=call, args=(option("local_coder", server.url),))
    thread.start()
    time.sleep(0.2)
    stats = CallStats()
    with pytest.raises(LlmBusy):
        call(option("local_coder", server.url), stats=stats)
    thread.join()
    assert 250 <= stats.queue_wait_ms < 900
    assert len(server.requests) == 1
    assert call(option("local_coder", server.url)).prompt_tokens == 11


@pytest.mark.parametrize("policy,extended", [(SERVICE, False), (EVALUATION, True)])
def test_queue_time_counts_only_for_screen_requests(fake_llm, policy, extended):
    server = fake_llm(Fake(delay_s=0.5))
    thread = threading.Thread(target=call, args=(option("local_coder", server.url),))
    thread.start()
    time.sleep(0.1)
    deadline = Deadline(100)

    async def second():
        await generate(option("local_coder", server.url), MESSAGES, ANSWER_SCHEMA, deadline, policy, CallStats())

    asyncio.run(second())
    thread.join()
    used = 100 - deadline.remaining()
    assert (used < 0.8) is extended


def test_cancelling_closes_the_connection_and_frees_the_queue(fake_llm):
    server = fake_llm(Fake(hang=True), Fake())

    async def scenario():
        target = option("local_coder", server.url)
        task = asyncio.create_task(generate(target, MESSAGES, ANSWER_SCHEMA, Deadline(60), SERVICE, CallStats()))
        while not server.requests:
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return await generate(target, MESSAGES, ANSWER_SCHEMA, Deadline(60), SERVICE, CallStats())

    assert asyncio.run(scenario()).prompt_tokens == 11
    assert server.disconnected.wait(3)


def test_waiting_calls_run_in_order_of_arrival(fake_llm):
    """먼저 온 화면 요청이 평가의 다음 문항에 계속 밀리지 않아야 한다."""
    server, order = fake_llm(Fake(delay_s=0.2)), []

    async def one(name):
        await generate(option("local_coder", server.url), MESSAGES, ANSWER_SCHEMA, Deadline(60), SERVICE, CallStats())
        order.append(name)

    async def scenario():
        tasks = []
        for name in range(4):
            tasks.append(asyncio.create_task(one(name)))
            await asyncio.sleep(0.02)
        tasks[2].cancel()  # 기다리다 취소한 요청은 줄에서 빠진다
        await asyncio.gather(*tasks, return_exceptions=True)

    asyncio.run(scenario())
    assert order == [0, 1, 3]
    assert len(server.requests) == 3


# 재호출

def test_only_gemini_is_resent():
    assert effective_policy("gemini", EVALUATION) == CallPolicy(3, True)
    assert effective_policy("local_coder", EVALUATION) == CallPolicy(0, True)
    assert SERVICE == CallPolicy(0, False)


def test_one_failure_then_success(fake_llm, no_wait):
    server, stats = fake_llm(Fake(status=503, body="x"), Fake()), CallStats()
    assert call(option("gemini", server.url), EVALUATION, stats).prompt_tokens == 11
    assert (stats.resend_count, len(server.requests), no_wait) == (1, 2, [11.5])
    assert server.requests[0] == server.requests[1]


def test_giving_up_after_three_resends(fake_llm, no_wait):
    server, stats = fake_llm(Fake(status=503, body="x")), CallStats()
    with pytest.raises(LlmUnavailable):
        call(option("gemini", server.url), EVALUATION, stats)
    assert (stats.resend_count, len(server.requests), no_wait) == (3, 4, [11.5, 21.5, 41.5])


def test_timeout_after_a_resend_keeps_the_record(fake_llm, no_wait):
    server, stats = fake_llm(Fake(status=503, body="x"), Fake(hang=True)), CallStats()
    with pytest.raises(LlmTimeout):
        call(option("gemini", server.url, timeout_s=0.3), EVALUATION, stats)
    assert stats.resend_count == 1


@pytest.mark.parametrize("name,policy,status", [
    ("gemini", SERVICE, 503), ("gemini", SERVICE, 429), ("local_coder", EVALUATION, 503),
    ("gemini", EVALUATION, 400), ("gemini", EVALUATION, 403)])
def test_not_resent(fake_llm, no_wait, name, policy, status):
    server, stats = fake_llm(Fake(status=status, body="x")), CallStats()
    with pytest.raises(LlmUnavailable):
        call(option(name, server.url), policy, stats)
    assert (len(server.requests), no_wait, stats.resend_count) == (1, [], 0)


def quota_error(delay, quota_id):
    return {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": quota_id}]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}}


MINUTE, DAY = "GenerateRequestsPerMinutePerProjectPerModel", "GenerateRequestsPerDayPerProjectPerModel-FreeTier"


@pytest.mark.parametrize("reply,waits", [
    (Fake(status=429, body=quota_error("58.5s", MINUTE)), [58.5]),
    (Fake(status=429, body=[quota_error("7s", MINUTE)]), [7]),               # 호환 주소는 목록으로 감싸 보내기도 한다
    (Fake(status=429, body="x", headers={"Retry-After": "33"}), [33]),
    (Fake(status=429, body="x", headers={"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}), [11.5]),
    (Fake(status=429, body={"error": {"details": "?"}}), [11.5]),
])
def test_wait_time_from_the_server(fake_llm, no_wait, reply, waits):
    call(option("gemini", fake_llm(reply, Fake()).url), EVALUATION)
    assert no_wait == waits


@pytest.mark.parametrize("body", [quota_error("5s", DAY), quota_error("121s", MINUTE)])
def test_long_waits_and_daily_limits_are_not_resent(fake_llm, no_wait, body):
    server = fake_llm(Fake(status=429, body=body))
    with pytest.raises(LlmUnavailable):
        call(option("gemini", server.url), EVALUATION)
    assert (len(server.requests), no_wait) == (1, [])


@pytest.mark.parametrize("exclude_wait,ok", [(True, True), (False, False)])
def test_waiting_for_quota_does_not_use_up_the_deadline(exclude_wait, ok):
    """70초씩 세 번 기다린 뒤 추론에 50초가 걸리는 경우를 가짜 시계로 본다."""
    now, stats = [0.0], CallStats()
    replies = [Reply(429, retry_after=70)] * 3 + [Reply(200)]

    async def send(timeout):
        reply = replies.pop(0)
        if reply.status == 200:
            if timeout < 50:
                raise LlmTimeout
            now[0] += 50
        return reply

    async def sleep(seconds):
        now[0] += seconds

    run = send_with_resend(send, CallPolicy(3, exclude_wait), stats, Deadline(240, clock=lambda: now[0]), 60,
                           clock=lambda: now[0], sleep=sleep, jitter=lambda: 0)
    if ok:
        assert asyncio.run(run).status == 200
    else:
        with pytest.raises(LlmTimeout):
            asyncio.run(run)
    assert (stats.resend_count, stats.resend_wait_ms) == (3, 210_000)


def test_others_can_run_while_a_resend_is_waiting(fake_llm, monkeypatch):
    server, local, stats = fake_llm(Fake(status=503, body="x"), Fake()), fake_llm(Fake(delay_s=0.4)), CallStats()
    monkeypatch.setattr(adapter, "_jitter", lambda: 0)
    deadline = Deadline(100)

    async def scenario():
        waiting, resume = asyncio.Event(), asyncio.Event()

        async def sleep(_):
            waiting.set()
            await resume.wait()

        monkeypatch.setattr(adapter, "_resend_sleep", sleep)
        gemini = asyncio.create_task(
            generate(option("gemini", server.url), MESSAGES, ANSWER_SCHEMA, deadline, EVALUATION, stats))
        await waiting.wait()
        other = asyncio.create_task(
            generate(option("local_coder", local.url), MESSAGES, ANSWER_SCHEMA, Deadline(9), SERVICE, CallStats()))
        while not local.requests:
            await asyncio.sleep(0.01)
        resume.set()
        await asyncio.gather(gemini, other)

    asyncio.run(scenario())
    assert stats.queue_wait_ms >= 200  # 재호출은 다른 요청이 끝난 뒤에 나간다
    assert stats.resend_count == 1


def test_queue_time_is_not_counted_again_as_resend_time():
    now, stats = [0.0], CallStats()
    deadline = Deadline(240, clock=lambda: now[0])
    replies = [Reply(503), Reply(200)]

    async def send(_):
        if len(replies) == 2:  # 첫 요청은 차례를 20초 기다렸다
            now[0] += 20
            stats.queue_wait_ms += 20_000
            deadline.extend(20)
        now[0] += 1
        return replies.pop(0)

    async def sleep(seconds):
        now[0] += seconds

    asyncio.run(send_with_resend(send, EVALUATION, stats, deadline, 60, clock=lambda: now[0], sleep=sleep,
                                 jitter=lambda: 0))
    assert (stats.queue_wait_ms, stats.resend_wait_ms) == (20_000, 11_000)
    assert deadline.remaining() == 239  # 성공한 추론에 쓴 1초만 줄어든다


def test_the_key_and_the_question_are_not_logged(fake_llm, caplog):
    with pytest.raises(LlmUnavailable) as error:
        call(option("gemini", fake_llm(Fake(status=400, body={"error": {"message": f"{KEY} 질문"}})).url))
    assert KEY not in caplog.text + str(error.value) and "질문" not in caplog.text
    assert KEY not in repr(option("gemini", CLOSED))


def test_answer_constant_matches_the_schema():
    assert list(ANSWER) == ANSWER_SCHEMA["required"]
