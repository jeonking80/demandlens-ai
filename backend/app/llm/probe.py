"""로컬 LLM 서버가 답할 준비가 됐는지 확인한다."""

import httpx

PROBE_TIMEOUT_S = 0.5


async def probe_llm(client: httpx.AsyncClient, base_url: str) -> str:
    try:
        response = await client.get(f"{base_url.rstrip('/')}/health")
    except (httpx.HTTPError, httpx.InvalidURL):
        return "down"
    # 모델을 불러오는 중이면 503이 온다. 아직 쓸 수 없으므로 down이다.
    return "ok" if response.status_code == 200 else "down"
