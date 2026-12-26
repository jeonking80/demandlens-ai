"""학습·검증·테스트 구간. 무작위로 섞지 않고 시간 순서로 나눈다."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import NamedTuple

import pandas as pd

from app.etl.weekly import TRAIN_END


@dataclass(frozen=True)
class Split:
    """각 구간의 마지막 주 시작일."""

    train_end: date
    val_end: date
    test_end: date


SPLIT = Split(train_end=TRAIN_END, val_end=date(2011, 10, 3), test_end=date(2011, 11, 28))


class Parts(NamedTuple):
    train: pd.DataFrame
    validation: pd.DataFrame
    test: pd.DataFrame
    next_week: pd.DataFrame  # 아직 실적이 없는 예측 대상 주


def split_rows(features: pd.DataFrame, split: Split = SPLIT) -> Parts:
    """`build_features` 결과를 예측 대상 주를 기준으로 나눈다."""
    week = features["target_week"]
    if week.max() != split.test_end + timedelta(weeks=1):
        raise ValueError(f"판매 데이터는 {split.test_end} 주에서 끝나야 한다")
    return Parts(
        train=features[week <= split.train_end],
        validation=features[(week > split.train_end) & (week <= split.val_end)],
        test=features[(week > split.val_end) & (week <= split.test_end)],
        next_week=features[week > split.test_end],
    )
