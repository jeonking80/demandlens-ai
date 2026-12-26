"""LightGBM과 XGBoost의 비교 설정, 학습, 저장."""

from dataclasses import dataclass
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from xgboost import XGBRegressor

from app.ml.features import FEATURES

ALGORITHMS = ("lightgbm", "xgboost")
SUFFIX = {"lightgbm": ".txt", "xgboost": ".json"}
CALENDAR = ("month", "iso_week")

# 이름: (나무 깊이, 나무 수). 학습 행이 약 1,500개라 작은 모델 위주로 비교한다.
SIZES = {"small": (2, 100), "medium": (3, 200), "large": (4, 300)}
OBJECTIVES = {
    "lightgbm": {"mae": "regression_l1", "tweedie": "tweedie"},
    "xgboost": {"mae": "reg:absoluteerror", "tweedie": "reg:tweedie"},
}


@dataclass(frozen=True)
class Config:
    objective: str
    calendar: bool  # 1년치 데이터라 검증·테스트에 나오는 달을 배운 적이 없어 뺀 것과 비교한다
    size: str

    @property
    def name(self) -> str:
        return f"{self.objective}/{'calendar' if self.calendar else 'no-calendar'}/{self.size}"

    @property
    def features(self) -> list[str]:
        return [name for name in FEATURES if self.calendar or name not in CALENDAR]


CONFIGS = {config.name: config for config in (Config(*c) for c in product(("mae", "tweedie"), (True, False), SIZES))}


def params(algorithm: str, config: Config) -> dict:
    """스레드 1개와 고정 시드로 매번 같은 모델을 만든다. 데이터가 작아 스레드를 늘려도 빨라지지 않는다."""
    depth, trees = SIZES[config.size]
    common = {"objective": OBJECTIVES[algorithm][config.objective], "max_depth": depth, "n_estimators": trees,
              "learning_rate": 0.05, "random_state": 0, "n_jobs": 1}
    if algorithm == "lightgbm":
        return common | {"num_leaves": 2**depth, "deterministic": True, "force_row_wise": True, "verbosity": -1}
    return common | {"tree_method": "hist"}


@dataclass(frozen=True)
class Fitted:
    algorithm: str
    config: Config
    model: LGBMRegressor | XGBRegressor

    def predict(self, rows: pd.DataFrame) -> np.ndarray:
        """보정 전 예측. 음수가 나올 수 있다."""
        return self.model.predict(rows[self.config.features]).astype(float)

    def save(self, folder: Path) -> Path:
        path = folder / f"{self.algorithm}{SUFFIX[self.algorithm]}"
        (self.model.booster_ if self.algorithm == "lightgbm" else self.model).save_model(path)
        return path


def fit(algorithm: str, config: Config, rows: pd.DataFrame) -> Fitted:
    model = {"lightgbm": LGBMRegressor, "xgboost": XGBRegressor}[algorithm](**params(algorithm, config))
    return Fitted(algorithm, config, model.fit(rows[config.features], rows["y"]))
