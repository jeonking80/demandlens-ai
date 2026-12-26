from itertools import permutations

import pytest

from app.ml.metrics import Metrics
from app.ml.train import Candidates, eligible, is_ml_eligible, pick_best, select_candidates


def test_pick_best_does_not_depend_on_order():
    val = {"a": Metrics(1, .500, .10), "b": Metrics(1, .504, .05), "c": Metrics(1, .508, .01)}
    assert {pick_best(dict(p)) for p in permutations(val.items())} == {"b"}


def test_pick_best_breaks_exact_ties_by_name():
    assert pick_best({"b": Metrics(1, .5, .1), "a": Metrics(1, .5, -.1)}) == "a"


def test_pick_best_includes_the_exact_boundary():
    assert pick_best({"a": Metrics(1, .500, .10), "b": Metrics(1, .505, .01)}) == "b"
    assert pick_best({"a": Metrics(1, .500, .10), "b": Metrics(1, .5051, .01)}) == "a"


def m(wape):
    return Metrics(1, wape, .1)


VAL = {"naive_last_week": m(.65), "moving_avg_4w": m(.57), "lightgbm": m(.50), "xgboost": m(.52)}


def test_candidates_are_one_ml_and_one_baseline():
    assert select_candidates(VAL) == Candidates(ml="lightgbm", baseline="moving_avg_4w")
    ml_is_worse = VAL | {"lightgbm": m(.9), "xgboost": m(.8)}
    assert select_candidates(ml_is_worse) == Candidates(ml="xgboost", baseline="moving_avg_4w")


@pytest.mark.parametrize("test, expected", [
    ({"lightgbm": .50, "moving_avg_4w": .60}, {"lightgbm", "moving_avg_4w"}),
    ({"lightgbm": .70, "moving_avg_4w": .60}, {"moving_avg_4w"}),
    ({"lightgbm": .70, "moving_avg_4w": .60, "xgboost": .40}, {"moving_avg_4w"}),  # 2위 ML로 바꾸지 않음
    ({"lightgbm": .50, "moving_avg_4w": .60, "naive_last_week": .30}, {"lightgbm", "moving_avg_4w"}),
    ({"lightgbm": .70, "moving_avg_4w": .60, "naive_last_week": .30}, {"moving_avg_4w"}),
    ({"lightgbm": .60, "moving_avg_4w": .60}, {"moving_avg_4w"}),  # 같으면 더 좋은 것이 아님
])
def test_eligibility_after_the_test_period(test, expected):
    scores = {name: m(.99) for name in VAL} | {name: m(wape) for name, wape in test.items()}
    assert eligible(select_candidates(VAL), VAL, scores) == expected


def test_ml_must_also_win_on_validation():
    assert is_ml_eligible(m(.5), m(.6), m(.5), m(.6))
    assert not is_ml_eligible(m(.6), m(.6), m(.5), m(.6))
