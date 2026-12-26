import numpy as np
import pandas as pd
import pytest

from app.ml.metrics import Metrics, clip_units, score


def test_bias_sign_and_zero_actuals():
    assert score([100, 100], [120, 100]).bias == pytest.approx(0.10)   # 과대예측은 양수
    assert score([100, 100], [80, 100]).bias == pytest.approx(-0.10)
    m = score([0, 0], [1, 0])
    assert (m.mae, m.wape, m.bias) == (0.5, None, None)                # 화면에는 N/A


def test_wape_is_weighted_by_volume():
    m = score([100, 300], [150, 290])
    assert (m.mae, m.wape, m.bias) == (30, pytest.approx(60 / 400), pytest.approx(40 / 400))


def test_clip_units():
    assert clip_units(np.array([-31.1, 0, 5])).tolist() == [0, 0, 5]


def test_negative_predictions_are_clipped_before_scoring_and_counted():
    assert score([10, 10], [-50, 10]) == Metrics(mae=5.0, wape=0.5, bias=-0.5, clipped=1)
    assert score([10, 10], [0, 10]).clipped == 0


def test_series_are_compared_by_position_not_by_index():
    assert score(pd.Series([1, 2], index=[0, 1]), pd.Series([1, 2], index=[1, 0])).mae == 0


@pytest.mark.parametrize("actual, predicted", [([1, 2], [1]), ([], []), ([1, 2], [1, np.nan]), ([1, np.nan], [1, 2])])
def test_unusable_input_is_rejected(actual, predicted):
    with pytest.raises(ValueError):
        score(actual, predicted)
