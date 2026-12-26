import asyncio
import time

import httpx
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.jobs.worker import Worker
from tests.jobs.test_worker import enqueue, finished, noop, spec, wait_for


def test_api_answers_while_a_job_uses_the_cpu(test_db_urls, clean_db):
    engine = create_engine(test_db_urls["app"], poolclass=NullPool)
    app = FastAPI()
    app.get("/ping")(lambda: "pong")

    def busy(job_id):
        until = time.monotonic() + 2
        while time.monotonic() < until:
            sum(range(1000))
        return noop

    async def scenario():
        worker = Worker(engine, [spec(busy)], poll_s=0.02)
        job = enqueue(engine)
        task = asyncio.create_task(worker.run())
        await asyncio.sleep(0.3)
        slowest = 0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test") as client:
            for _ in range(10):
                started = time.monotonic()
                assert (await client.get("/ping")).status_code == 200
                slowest = max(slowest, time.monotonic() - started)
        assert not finished(engine, job)()  # 응답을 잰 동안 작업이 실제로 돌고 있었다
        await asyncio.to_thread(wait_for, finished(engine, job))
        worker.stop()
        await task
        return slowest

    assert asyncio.run(scenario()) < 1
    engine.dispose()
