"""로컬 LLM 서버가 답할 준비가 됐는지 확인한다."""

from dataclasses import dataclass

import httpx

PROBE_TIMEOUT_S = 0.5


async def probe_llm(client: httpx.AsyncClient, base_url: str) -> str:
    try:
        response = await client.get(f"{base_url.rstrip('/')}/health")
    except (httpx.HTTPError, httpx.InvalidURL):
        return "down"
    # 모델을 불러오는 중이면 503이 온다. 아직 쓸 수 없으므로 down이다.
    return "ok" if response.status_code == 200 else "down"


@dataclass(frozen=True)
class ServerProps:
    model: str
    ctx: int
    build: str


async def read_props(client: httpx.AsyncClient, base_url: str) -> ServerProps | None:
    """서버를 띄울 때 정해진 실제 모델과 ctx. 접속하지 못하면 None이다. 모델 파일의 경로는 읽지 않는다."""
    try:
        response = await client.get(f"{base_url.rstrip('/')}/props")
        body = response.raise_for_status().json()
        return ServerProps(body["model_alias"], body["default_generation_settings"]["n_ctx"], body["build_info"])
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError):
        return None
