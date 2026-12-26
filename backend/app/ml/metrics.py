"""예측 오차. 학습, 채점, 화면이 모두 이 정의를 쓴다."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike


@dataclass(frozen=True)
class Metrics:
    mae: float
    wape: float | None  # 실제 판매량 합계가 0이면 비율을 정할 수 없다
    bias: float | None  # 양수면 실제보다 많게 예측한 것
    clipped: int = 0  # 음수라서 0으로 보정한 예측 수


def clip_units(raw: np.ndarray) -> np.ndarray:
    """판매량은 음수일 수 없다. 채점할 때와 예측을 저장할 때 모두 이 함수를 쓴다."""
    return np.maximum(raw, 0)


def score(actual: ArrayLike, predicted: ArrayLike) -> Metrics:
    """`predicted`에는 보정 전 예측을 넣는다. 여기서 보정하고 보정한 건수를 센다."""
    actual, raw = np.asarray(actual, dtype=float), np.asarray(predicted, dtype=float)
    if actual.shape != raw.shape or actual.size == 0 or not np.isfinite([actual, raw]).all():
        raise ValueError("실제값과 예측값은 개수가 같고 빈 값이 없어야 한다")
    error = clip_units(raw) - actual
    total = actual.sum()
    return Metrics(
        mae=float(np.abs(error).mean()),
        wape=float(np.abs(error).sum() / total) if total else None,
        bias=float(error.sum() / total) if total else None,
        clipped=int((raw < 0).sum()),
    )
