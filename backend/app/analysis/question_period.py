"""질문에 적힌 기간을 LLM 없이 계산한다.

아는 표현을 모두 표시로 바꾼 뒤, 남은 글에 기간을 뜻하는 말이 있으면 답하지 않는다. 못 알아들은 말을 무시하면
"이번 주와 저저번 주 판매량"이라는 질문에 이번 주만 답하게 된다.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

CLARIFY, UNSUPPORTED, OUT_OF_RANGE = "NEEDS_CLARIFICATION", "UNSUPPORTED", "PERIOD_OUT_OF_RANGE"

WEEK = timedelta(weeks=1)
SALES, FORECAST = "\ue000", "\ue001"  # 알아들은 판매 기간과 "다음 주"가 있던 자리
ALONE = r"(?<![가-힣\d])"
JU = r"\s*주(?![문요말])"  # 주문, 주요, 주말은 주가 아니다

KNOWN = re.compile(rf"""
    (?<!\d)(?P<year>\d{{4}})(?:\s*[-./]\s*|\s*년\s*)(?P<month>\d{{1,2}})(?:\s*[-./]\s*|\s*월\s*)(?P<day>\d{{1,2}})(?!\d)
        (?:\s*일)?(?P<week>(?:[이가에]?\s*(?:속한|포함된|시작하는|시작한))?{JU})?
    | 최근\s*(?P<recent>\d+){JU}(?:일|간)?
    | (?:이전|직전)\s*(?P<before>\d+){JU}(?:일|간)?
    | {ALONE}(?P<this>이번){JU}
    | {ALONE}(?P<last>지난){JU}
    | {ALONE}(?P<previous>전){JU}
    | {ALONE}(?P<all>전체|전)\s*기간
    | {ALONE}(?P<next>다음){JU}
    """, re.VERBOSE)
RANGE = re.compile(rf"{SALES}(\d+){SALES}\s*(?:부터|에서|[~-]+)\s*{SALES}(\d+){SALES}(?:\s*까지)?")
COMPARED = re.compile(r"""(?:지난|전)\s*주(?:의)?\s*(?:(?:총|전체|품목별|상품별)\s*)?
    (?:판매\s*(?:량|액|수량|금액|실적)?|매출\s*액?|반품\s*(?:수량|량)?|실적)?\s*
    (?:대비|보다|에\s*비[해하]|(?:와|과|랑|하고)\s*비교)""", re.VERBOSE)
DASHES = str.maketrans(dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2500\u1173", "-")
                       | dict.fromkeys("\u301c\u223c", "~"))  # \u1173은 줄표 대신 친 한글 "ㅡ"

NO_DATA = re.compile(r"""오늘|어제|그저께|엊그제|내일|모레|\d{4}\s*년|올해|금년|작년|지난해|재작년|내년
    |다다음|다음\s*(?:달|\d+\s*주)|앞으로|향후""", re.VERBOSE)
NOT_WEEKLY = re.compile(rf"""일별|일자별|날짜별|요일|하루|매일|주말|평일|시간별|시간대|(?<!\d)\d{{1,3}}\s*일(?!반)
    |월별|매월|매달|월간|월\s*평균|월\s*단위|\d\s*월|개월|(?:이번|지난|저번|{ALONE}(?:이|한|두|세))\s*달
    |분기|상반기|하반기|연도별|연간|(?<!\d)(?:19|20)\d\d[-./]\d{{1,2}}(?!\d)""", re.VERBOSE)
UNKNOWN = re.compile(rf"""(?<!\d)\d{{1,3}}\s*주(?![문요말별])|(?<!\d)\d{{1,2}}\s*(?:년|/\s*\d{{1,2}})
    |(?:지지난|저저번|저번|지난|이번|다음|이전|직전|전전|첫|첫째|둘째|셋째|넷째|마지막){JU}
    |{ALONE}(?:한|두|세|네|몇|그|이|전|금|일){JU}
    |[{SALES}{FORECAST}]\s*(?:\([^)]*\)\s*)?(?:부터|까지|이후|이전|전(?!\s*(?:품목|상품|제품|국가)|[가-힣])|~)
    |[{SALES}{FORECAST}]\s*(?:을|를|은|는|만)?\s*(?:제외|빼고|뺀|말고)
    |{SALES}\s*[^\w\s,.·/&+(){SALES}{FORECAST}]+\s*{SALES}""", re.VERBOSE)
BETWEEN = re.compile(rf"{SALES}\s*사이")
YEAR = re.compile(r"(\d{4})\s*년")
METRIC = re.compile(r"판매\s*(?:량|액|수량|금액)|매출|반품")
FORECAST_WORD = re.compile(r"예상|예측")


@dataclass(frozen=True)
class QuestionPeriod:
    sales_weeks: frozenset[date] | None
    needs_forecast: bool
    code: str | None  # 있으면 LLM을 부르지 않고 이 코드로 끝낸다
    # 기간이 둘 이상이면 질문의 표현과 그 기간의 주. 어디서 나눌지도 LLM이 계산하지 않게 한다
    parts: tuple[tuple[str, frozenset[date]], ...] = ()


def resolve_period(question: str, anchor: date, data_weeks: list[date]) -> QuestionPeriod:
    original = text = re.sub(f"[{SALES}{FORECAST}]", " ", unicodedata.normalize("NFKC", question).translate(DASHES))
    this_week = anchor - timedelta(days=6)
    kinds = {match.lastgroup for match in KNOWN.finditer(text)}
    recents = {min(int(match["recent"]), 999) for match in KNOWN.finditer(text) if match["recent"]}
    recent = max(recents, default=0)
    found: list[set[date]] = []
    parts: dict[str, frozenset[date]] = {}
    codes: set[str] = set()

    def last(count: int, end: date = this_week) -> set[date]:
        return {end - WEEK * n for n in range(count)}

    def weeks_of(match: re.Match) -> set[date]:
        if match["year"]:
            try:
                day = date(int(match["year"]), int(match["month"]), int(match["day"]))
            except ValueError:
                codes.add(CLARIFY)
                return set()
            if not match["week"]:  # 하루의 판매량을 묻는 말이다
                codes.add(UNSUPPORTED)
            return {day - timedelta(days=day.weekday())}
        if match["recent"] or match["before"]:
            count = min(int(match["recent"] or match["before"]), 999)
            if count == 0 or not recent:  # "이전 4주"는 "최근 N주"와 함께 써야 뜻이 정해진다
                codes.add(CLARIFY)
            return last(count) if match["recent"] else last(count, this_week - WEEK * recent)
        if match["all"]:
            return set(data_weeks)
        return {this_week} if match["this"] else {this_week - WEEK}

    def mark(match: re.Match) -> str:
        if match["next"]:
            return FORECAST
        found.append(weeks_of(match))
        parts[" ".join(match[0].split())] = frozenset(found[-1])
        return f"{SALES}{len(found) - 1}{SALES}"

    text = KNOWN.sub(mark, text)
    weeks = set().union(*found)
    for match in RANGE.finditer(text):  # "A 주부터 B 주까지"는 그 사이의 모든 주다
        parts.clear()  # A와 B를 비교하는 것이 아니다
        first, end = found[int(match[1])], found[int(match[2])]
        if not first or not end or min(first) > max(end):
            codes.add(CLARIFY)
        else:
            weeks |= last((max(end) - min(first)) // WEEK + 1, max(end))
    text = re.sub(rf"{SALES}\d+{SALES}", SALES, RANGE.sub(SALES, text))

    if BETWEEN.search(text) and weeks and max(weeks) - min(weeks) != WEEK * (len(weeks) - 1):
        codes.add(CLARIFY)  # "A 주와 B 주 사이"에 A와 B가 들어가는지 확실하지 않다
    if len(recents) > 1 and "before" in kinds or sum(bool(match["before"]) for match in KNOWN.finditer(original)) > 1:
        codes.add(CLARIFY)  # 어느 구간의 이전인지 확실하지 않다
    if "previous" in kinds and kinds & {"week", "day", "last", "next"}:
        codes.add(CLARIFY)  # "2011-10-03 주의 전주"처럼 어느 주의 전주인지 확실하지 않다
    if COMPARED.search(original) and FORECAST not in text and weeks == {this_week - WEEK}:
        weeks.add(this_week)  # 비교할 다른 기간을 적지 않았으면 이번 주와 비교한다
        parts["이번 주"] = frozenset([this_week])

    needs_forecast = FORECAST in text or bool(FORECAST_WORD.search(text))
    if NOT_WEEKLY.search(text):
        codes.add(UNSUPPORTED)
        # "2011년 10월"은 데이터에 있는 기간이지만 주 단위가 아니다. "2021년 10월"은 없는 기간이다.
        years = {str(week.year) for week in data_weeks}
        text = YEAR.sub(lambda match: "" if match[1] in years else match[0], text)
    if NO_DATA.search(text) or not weeks <= set(data_weeks):
        codes.add(OUT_OF_RANGE)
    if UNKNOWN.search(text):
        codes.add(CLARIFY)
    if weeks and needs_forecast and FORECAST not in text:  # "지난주 예측 판매량"은 뜻이 분명하지 않다
        codes.add(CLARIFY)
    if not weeks and not needs_forecast and METRIC.search(text):
        codes.add(CLARIFY)
    for code in (OUT_OF_RANGE, UNSUPPORTED, CLARIFY):
        if code in codes:
            return QuestionPeriod(None, False, code)
    several = len(set(parts.values())) > 1
    return QuestionPeriod(frozenset(weeks) or None, needs_forecast, None, tuple(parts.items()) if several else ())
