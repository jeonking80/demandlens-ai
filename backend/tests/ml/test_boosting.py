import lightgbm
import numpy as np
import pytest
import xgboost

from app.ml import boosting
from app.ml.features import FEATURES, build_features
from app.ml.split import split_rows


def test_search_covers_objective_and_calendar_within_the_limit():
    configs = boosting.CONFIGS
    assert len(configs) == 12
    assert {(c.objective, c.calendar) for c in configs.values()} == {
        ("mae", True), ("mae", False), ("tweedie", True), ("tweedie", False)}
    assert {tuple(c.features) for c in configs.values() if c.calendar} == {tuple(FEATURES)}
    assert {tuple(c.features) for c in configs.values() if not c.calendar} == {tuple(FEATURES[:-2])}


@pytest.mark.parametrize("algorithm", boosting.ALGORITHMS)
def test_objective_reaches_the_library(weekly, algorithm):
    """설정이 이름만 다르고 같은 모델이 되면 비교가 의미 없다."""
    parts = split_rows(build_features(weekly))
    results = {name: tuple(boosting.fit(algorithm, config, parts.train).predict(parts.validation))
               for name, config in boosting.CONFIGS.items()}
    assert len(set(results.values())) == len(boosting.CONFIGS)


@pytest.mark.parametrize("algorithm", boosting.ALGORITHMS)
def test_training_is_repeatable_and_the_file_is_the_same_model(weekly, tmp_path, algorithm):
    parts = split_rows(build_features(weekly))
    config = boosting.CONFIGS["mae/calendar/large"]
    first, second = (boosting.fit(algorithm, config, parts.train) for _ in range(2))
    predicted = first.predict(parts.validation)
    assert predicted.dtype == np.float64
    assert predicted.tolist() == second.predict(parts.validation).tolist()

    path = first.save(tmp_path)
    rows = parts.validation[config.features]
    if algorithm == "lightgbm":
        loaded = lightgbm.Booster(model_file=path).predict(rows)
    else:
        model = xgboost.XGBRegressor()
        model.load_model(path)
        loaded = model.predict(rows)
    np.testing.assert_allclose(loaded, predicted, rtol=1e-6)
