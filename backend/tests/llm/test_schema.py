import json

import pytest

from app.llm.schema import SchemaViolation, parse_answer
from tests.llm.fake import ANSWER


def test_valid_answer():
    answer = parse_answer(json.dumps(ANSWER | {"period_start": "2011-11-28"}))
    assert (answer.status, answer.sql, answer.period_start, answer.period_end) == ("ok", "SELECT 1", "2011-11-28", None)


@pytest.mark.parametrize("content", [
    "", "null", "[]", "SELECT 1", json.dumps(ANSWER)[:-5], json.dumps(ANSWER | {"status": "maybe"}),
    json.dumps(ANSWER | {"extra": 1}), json.dumps(ANSWER | {"sql": None}), json.dumps(ANSWER | {"sql": 1}),
    json.dumps({key: value for key, value in ANSWER.items() if key != "message"}),
    "```json\n" + json.dumps(ANSWER) + "\n```"])
def test_anything_else_is_a_violation(content):
    with pytest.raises(SchemaViolation):
        parse_answer(content)
