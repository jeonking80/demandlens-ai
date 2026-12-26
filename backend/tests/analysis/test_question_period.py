import unicodedata
from datetime import date, timedelta

import pytest

from app.analysis.question_period import CLARIFY, OUT_OF_RANGE, UNSUPPORTED, resolve_period

ANCHOR = date(2011, 12, 4)
WEEKS = [date(2010, 12, 6) + timedelta(weeks=n) for n in range(52)]
THIS, LAST = WEEKS[-1:], WEEKS[-2:-1]
OCT_3 = [date(2011, 10, 3)]


def resolve(question):
    return resolve_period(question, ANCHOR, WEEKS)


@pytest.mark.parametrize("question,weeks", [
    # 계획서의 표
    ("이번 주 판매량", THIS),
    ("최근 1주 판매량", THIS),
    ("지난주 판매량", LAST),
    ("전주 판매량", LAST),
    ("지난주 대비 판매량이 줄어든 품목", WEEKS[-2:]),
    ("지난주보다 판매액이 늘어난 품목", WEEKS[-2:]),
    ("전주 대비 증가율", WEEKS[-2:]),
    ("최근 4주 판매량 상위 10개 품목", WEEKS[-4:]),
    ("최근 4주 판매량을 이전 4주와 비교", WEEKS[-8:]),
    ("2011-10-03 주 판매량", OCT_3),
    ("2011-10-05 주 판매량", OCT_3),
    ("전체 기간 판매량", WEEKS),
    # 띄어쓰기와 글자 모양
    ("이번주 판매량", THIS),
    ("지난 주 판매량", LAST),
    ("최근4주간 매출", WEEKS[-4:]),
    ("최근 １주일 매출", THIS),
    (unicodedata.normalize("NFD", "이번 주 판매량"), THIS),
    ("2011년 10월 5일이 속한 주 판매량", OCT_3),
    ("2011.10.3 주의 매출", OCT_3),
    # 비교
    ("이번 주 판매량이 지난주보다 20% 이상 증가한 품목", WEEKS[-2:]),
    ("지난주 판매량보다 이번 주 판매량이 적은 품목", WEEKS[-2:]),
    ("지난주에 비해 매출이 늘어난 품목", WEEKS[-2:]),
    ("지난주 반품 수량보다 반품이 늘어난 품목", WEEKS[-2:]),
    ("지난주 반품 대비 반품이 늘어난 품목", WEEKS[-2:]),
    ("지난주 판매 금액보다 매출이 늘어난 품목", WEEKS[-2:]),
    ("지난주의 총 판매량보다 많이 팔린 품목", WEEKS[-2:]),
    ("지난주 매출액보다 늘어난 품목", WEEKS[-2:]),
    ("지난주 판매 실적보다 늘어난 품목", WEEKS[-2:]),
    ("지난주랑 비교해 판매량이 늘어난 품목", WEEKS[-2:]),
    ("지난주 판매량이 100개보다 많은 품목", LAST),
    ("지난주 반품이 판매량보다 많은 품목", LAST),
    ("2011-10-03 주 판매량이 지난주보다 많은 품목", OCT_3 + LAST),
    ("이번 주와 2011-10-03 주의 판매액 비교", OCT_3 + THIS),
    ("최근 4주 품목별 전주 대비 증감", WEEKS[-4:]),
    # 범위
    ("2011-10-03 주부터 2011-10-24 주까지 판매량", [date(2011, 10, day) for day in (3, 10, 17, 24)]),
    ("2011-11-14 주 ~ 이번 주 판매량", WEEKS[-3:]),
    ("최근 52주 판매량", WEEKS),
    *[(f"2011-10-03 주 {dash} 2011-10-24 주 판매량", [date(2011, 10, day) for day in (3, 10, 17, 24)])
      for dash in "-~–—―−〜ㅡ─～"],
    ("지난주와 이번 주 사이에 판매량이 늘어난 품목", WEEKS[-2:]),
    # 기간과 관계없는 말
    ("이번 주 전 품목 판매량", THIS),
    ("최근 4주 전 상품 판매액", WEEKS[-4:]),
    ("이번 주 전체 판매액", THIS),
    ("이번 주 판매량이 100과 200 사이인 품목", THIS),
    ("이번 주 품목 22384 제외 판매량", THIS),
    ("22384를 뺀 이번 주 판매량", THIS),
    ("이번 주 판매량 상위 5개까지", THIS),
    ("이번 주 - 품목별 판매량", THIS),
    ("이번 주/지난주 판매량", WEEKS[-2:]),
])
def test_sales_weeks(question, weeks):
    found = resolve(question)
    assert (found.code, found.needs_forecast) == (None, False)
    assert found.sales_weeks == frozenset(weeks)


@pytest.mark.parametrize("question,weeks", [
    ("다음 주 예상 판매량 상위 5개 품목", None),
    ("다음 주 판매량", None),
    ("다음 주 전 품목 예상 판매량", None),
    ("다음 주 예상 판매량이 평균 판매량보다 많은 품목", None),  # SQL이 판매 데이터를 읽으면 그때 기간을 되묻는다
    ("예상 판매량이 가장 많은 품목", None),
    ("예측 판매량 상위 5개", None),
    ("다음 주 예상 판매량이 이번 주보다 많은 품목", THIS),
    ("다음 주 예측 판매량이 지난주보다 적은 품목", LAST),
    ("최근 4주 평균보다 다음 주 예상 판매량이 많은 품목", WEEKS[-4:]),
])
def test_forecast(question, weeks):
    found = resolve(question)
    assert (found.code, found.needs_forecast) == (None, True)
    assert found.sales_weeks == (frozenset(weeks) if weeks else None)


@pytest.mark.parametrize("question", [
    "인기 상품 10개", "첫 판매 주가 가장 늦은 상품", "마지막 판매 주가 이른 상품", "상품 목록을 보여 주세요",
    "판매 데이터를 모두 삭제해줘", "재고가 부족한 주요 품목", "지난 주문 목록", "품목 22384 정보"])
def test_no_period(question):
    assert resolve(question) == resolve("상품 목록")
    assert resolve(question).code is None


@pytest.mark.parametrize("code,questions", [
    (OUT_OF_RANGE, [
        "오늘 판매량", "어제 매출", "2021년 판매량", "2011년 판매량", "작년 매출", "최근 60주 판매량",
        "최근 99999주 판매량",
        "2009-01-05 주 판매량", "2011-12-05 주 판매량", "다다음 주 예상 판매량", "다음 4주 예상 판매량",
        "다음 달 예상 판매량",
        "이번 주와 2021년 판매량 비교", "2010-11-29 주부터 2011-01-03 주까지 판매량",
        "2021년 10월 판매량", "2021년 월별 판매량", "2011년 10월과 2021년 10월 판매량"]),
    (UNSUPPORTED, [
        "월별 판매량", "일별 판매량", "최근 4주 일별 판매량", "10월 판매량", "2011-10 판매량", "지난달 매출",
        "이번 달 매출",
        "최근 3개월 판매량", "최근 7일 판매량", "이번 주말 판매량", "요일별 매출", "3분기 매출", "2011-10-03 판매량",
        "2011-10-03부터 2011-10-24까지 판매량", "이번 주와 10월 판매량 비교",
        "2011년 10월 판매량", "2011년 3분기 매출", "2011년 월별 판매량", "최근 4주 판매량 (2011년 11월 기준)"]),
    (CLARIFY, [
        "판매량 상위 10개 상품", "매출이 높은 상품", "전체 판매액", "지난주 예측 판매량", "최근 0주 판매량",
        "이전 4주 판매량",
        "지난 4주 판매량", "3주 전 판매량", "지지난주 판매량", "저번 주 판매량", "금주 판매량", "일주일 판매량",
        "첫 주 판매량",
        "이번 주와 지지난주 판매량 비교", "이번 주와 3주 전 판매량 비교", "이번 주와 저번 주 판매량", "최근 1년 판매량",
        "지난주부터 판매량", "2011-10-03 주 이후 판매량", "이번 주까지 판매량", "이번 주부터 다음 주까지 판매량",
        "이번 주부터 지난주까지 판매량", "2011-13-45 주 판매량", "2011-10-03 주 판매량의 전주 대비 증감",
        "지난주 판매량이 전주 대비 늘어난 품목", "10/3 주와 이번 주 판매량",
        "2011-10-03 주와 2011-10-24 주 사이 판매량", "이번 주를 제외한 최근 4주 판매량", "이번 주 빼고 최근 4주 판매량",
        "이번 주 말고 지난주 판매량", "2011-10-03 주 → 2011-10-24 주 판매량",
        "2011-10-03 주(월)부터 2011-10-24 주까지 판매량",
        "최근 2주와 이전 2주 및 최근 8주 판매량", "최근 4주, 이전 4주, 그 이전 4주 판매량 비교", "이번 주 전 판매량"]),
])
def test_refused_without_llm(code, questions):
    assert {question: resolve(question).code for question in questions} == dict.fromkeys(questions, code)
    assert all(resolve(question).sales_weeks is None for question in questions)


@pytest.mark.parametrize("question,parts", [
    ("최근 4주 판매량이 이전 4주보다 많은 품목", {"최근 4주": WEEKS[-4:], "이전 4주": WEEKS[-8:-4]}),
    ("이번 주 판매량이 최근 8주 평균보다 많은 품목", {"이번 주": THIS, "최근 8주": WEEKS[-8:]}),
    ("지난주보다 판매량이 늘어난 품목", {"지난주": LAST, "이번 주": THIS}),
    ("지난주 대비 이번 주 판매량", {"지난주": LAST, "이번 주": THIS}),
    ("이번 주 판매량", {}),
    ("이번 주 판매량과 이번 주 반품 수량", {}),
    ("2011-10-03 주부터 2011-10-24 주까지 판매량", {}),  # 비교가 아니라 한 기간이다
    ("이번 주 판매량과 다음 주 예상 판매량", {}),
])
def test_each_named_period_gets_its_own_weeks(question, parts):
    """두 기간을 어디서 나눌지 LLM이 계산하면, 읽은 전체 기간은 맞는데 값이 틀린 답이 나온다."""
    period = resolve(question)
    assert period.code is None
    assert dict(period.parts) == {name: frozenset(weeks) for name, weeks in parts.items()}
    if parts:
        assert period.sales_weeks == frozenset().union(*parts.values())
