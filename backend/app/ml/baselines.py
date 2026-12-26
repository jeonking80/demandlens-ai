"""학습 없이 최근 판매량만으로 예측하는 기준 모델. 이름은 `model_runs.algorithm`에 저장하는 값이다."""

from collections.abc import Callable

import numpy as np
import pandas as pd

BASELINES: dict[str, Callable[[pd.DataFrame], np.ndarray]] = {
    "naive_last_week": lambda features: features["lag_1"].to_numpy(),
    "moving_avg_4w": lambda features: features["ma_4"].to_numpy(),
}
