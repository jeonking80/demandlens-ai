"""고를 수 있는 LLM 세 가지와 호출 조건."""

from dataclasses import dataclass
from datetime import date

from pydantic import SecretStr

from app.config import Settings

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GEMINI_MODEL = "gemini-3.8-flash"


@dataclass(frozen=True)
class Price:
    """100만 토큰당 미국 달러. 출력 단가는 추론 토큰을 포함한 출력 전체에 적용된다."""

    since: date
    input_usd: float
    output_usd: float


# 유료 등급 단가. 공식 가격표에서 2026-12-26에 확인했다. 2027-01-01부터 두 배가 된다.
GEMINI_PRICES = (Price(date(2026, 12, 26), 0.75, 3.75), Price(date(2027, 1, 1), 1.50, 7.50))


@dataclass(frozen=True)
class LlmOption:
    name: str
    model: str
    base_url: str
    timeout_s: float  # 호출 1회의 제한시간
    max_tokens: int
    is_external: bool = False
    api_key: SecretStr | None = None


def llm_options(settings: Settings) -> dict[str, LlmOption]:
    """Gemini는 키가 있을 때만 들어간다."""
    options = [
        LlmOption("local_router", "Qwen/Qwen3-4B-GGUF:Q4_K_M", _local(settings.local_llm_router_url), 180, 1_000),
        LlmOption("local_coder", "Qwen/Qwen2.5-Coder-14B-Instruct-GGUF:Q4_K_M", _local(settings.local_llm_coder_url),
                  60, 1_000),
    ]
    if settings.gemini_api_key.get_secret_value():
        # 추론을 끌 수 없는 모델이라 답을 쓰기 전에 출력 한도를 다 쓰지 않도록 넉넉하게 준다.
        options.append(LlmOption("gemini", GEMINI_MODEL, GEMINI_BASE_URL, 60, 8_192, is_external=True,
                                 api_key=settings.gemini_api_key))
    return {option.name: option for option in options}


def _local(url: str) -> str:
    return url.rstrip("/") + "/v1"
