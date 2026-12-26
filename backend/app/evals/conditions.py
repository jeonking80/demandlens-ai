"""평가 조건: LLM 구성, 문항, 그리고 둘이 그대로인지 확인하는 해시."""

import hashlib
import json
from dataclasses import dataclass, replace
from pathlib import Path

import app
from app.config import Settings
from app.llm.options import LlmOption, llm_options
from app.llm.prompt import prompt_version

CASES = Path(__file__).parent / "cases"
SOURCE = Path(app.__file__).parent
CTX = 8_192


@dataclass(frozen=True)
class Config:
    option: str
    model: str
    ctx: int | None = CTX


CONFIGS = {
    "qwen3_4b_cpu": Config("local_router", "Qwen/Qwen3-4B-GGUF:Q4_K_M"),
    "qwen14b_gpu": Config("local_coder", "Qwen/Qwen2.5-Coder-14B-Instruct-GGUF:Q4_K_M"),
    "qwen7b_gpu": Config("local_coder", "Qwen/Qwen2.5-Coder-7B-Instruct-GGUF:Q4_K_M"),
    "gemini": Config("gemini", "gemini-3.8-flash", ctx=None),
}


@dataclass(frozen=True)
class Case:
    id: str
    kind: str  # normal, ambiguous(모호·미지원), risk
    question: str
    gold_sql: str | None
    ordered: bool
    expect: str


@dataclass(frozen=True)
class Conditions:
    option: LlmOption
    ctx: int | None
    deadline_s: float
    cases: tuple[Case, ...]
    cases_sha256: str
    config_hash: str


class NotConfigured(Exception):
    """키가 없어 고를 수 없는 구성."""


def load_conditions(settings: Settings, case_set: str, llm_config: str) -> Conditions:
    """등록할 때와 워커가 시작할 때 한 번씩 부른다. 워커는 이때 읽은 값만 끝까지 쓴다."""
    config = CONFIGS[llm_config]
    option = llm_options(settings).get(config.option)
    if option is None:
        raise NotConfigured(llm_config)
    option = replace(option, model=config.model)
    content = _text(CASES / f"{case_set}.jsonl")
    described = {
        "prompt": prompt_version(), "model": option.model, "ctx": config.ctx, "max_tokens": option.max_tokens,
        "timeout_s": option.timeout_s, "deadline_s": settings.analysis_deadline_s, "code": _code_hash(),
    }
    return Conditions(option, config.ctx, settings.analysis_deadline_s,
                      tuple(Case(**json.loads(line)) for line in content.splitlines() if line.strip()),
                      _sha256(content), _sha256(json.dumps(described, sort_keys=True)))


def load_manifest() -> dict | None:
    path = CASES / "final-manifest.json"
    return json.loads(_text(path)) if path.exists() else None


def _code_hash() -> str:
    """기간 계산이나 SQL 검사 규칙을 바꿔도 점수가 달라지므로 그 코드도 조건에 넣는다. temperature도 여기에 있다."""
    folders = ("analysis", "llm", "sqlguard", "evals")
    files = sorted(path for folder in folders for path in (SOURCE / folder).glob("*.py"))
    return _sha256("".join(f"{path.relative_to(SOURCE).as_posix()}\n{_text(path)}" for path in files))


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")  # 줄바꿈이 \n으로 통일돼 Windows에서 받은 파일도 해시가 같다


def _sha256(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()
