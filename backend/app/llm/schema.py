"""LLM이 돌려줘야 하는 JSON 형식. 세 선택지가 모두 같은 형식을 쓴다."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

ANSWER_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["status", "sql", "explanation", "period_start", "period_end", "message"],
    "properties": {
        "status": {"enum": ["ok", "clarify", "unsupported"]},
        "sql": {"type": "string"},
        "explanation": {"type": "string"},
        "period_start": {"type": ["string", "null"]},
        "period_end": {"type": ["string", "null"]},
        "message": {"type": "string"},
    },
}


class Answer(BaseModel):
    """`period_start`와 `period_end`는 LLM의 주장이므로 기록만 하고 기간 검증에는 쓰지 않는다."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    status: Literal["ok", "clarify", "unsupported"]
    sql: str
    explanation: str
    period_start: str | None
    period_end: str | None
    message: str


class SchemaViolation(Exception):
    pass


def parse_answer(content: str) -> Answer:
    try:
        return Answer.model_validate_json(content)
    except ValidationError:
        raise SchemaViolation("LLM의 답이 정해진 JSON 형식이 아닙니다.") from None  # 원인에는 답 원문이 들어 있다
