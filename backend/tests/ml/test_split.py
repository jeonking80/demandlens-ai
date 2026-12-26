from datetime import date

import pytest

from app.ml.features import build_features
from app.ml.split import SPLIT, Split, split_rows


def test_boundaries_match_the_plan():
    assert SPLIT == Split(train_end=date(2011, 8, 8), val_end=date(2011, 10, 3), test_end=date(2011, 11, 28))


def test_each_part_covers_its_weeks_once(weekly):
    table = build_features(weekly)
    parts = split_rows(table)
    weeks = {name: (part.target_week.min(), part.target_week.max(), len(part))
             for name, part in parts._asdict().items()}
    assert weeks == {
        "train": (date(2011, 1, 3), date(2011, 8, 8), 32 + 32 + 23),
        "validation": (date(2011, 8, 15), date(2011, 10, 3), 8 * 3),
        "test": (date(2011, 10, 10), date(2011, 11, 28), 8 * 3),
        "next_week": (date(2011, 12, 5), date(2011, 12, 5), 3),
    }
    assert sum(map(len, parts)) == len(table)
    assert parts.next_week["y"].isna().all()
    assert not any(part["y"].isna().any() for part in parts[:3])


@pytest.mark.parametrize("last", [date(2011, 11, 21), date(2011, 10, 3)])
def test_data_that_ends_early_is_rejected(weekly, last):
    """마지막 주가 다르면 아직 오지 않은 주가 채점 구간에 섞인다."""
    with pytest.raises(ValueError, match="2011-11-28"):
        split_rows(build_features(weekly[weekly.week_start <= last]))
