"""실험 1건: 4개 모델을 검증 구간에서 비교해 후보를 확정한 뒤, 테스트 구간을 한 번 채점한다."""

import hashlib
import json
import platform
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import timedelta
from pathlib import Path

import lightgbm
import numpy as np
import pandas as pd
import xgboost
from numpy.typing import ArrayLike
from sqlalchemy import Connection, Engine, text

from app.jobs.registry import Finalize, JobSpec
from app.jobs.worker import describe
from app.ml import boosting
from app.ml.baselines import BASELINES
from app.ml.features import build_features, load_weekly
from app.ml.metrics import Metrics, clip_units, score
from app.ml.split import SPLIT, split_rows

ALGORITHMS = (*BASELINES, *boosting.ALGORITHMS)
LIB_VERSIONS = {
    "python": platform.python_version(),
    **{module.__name__: module.__version__ for module in (lightgbm, xgboost, np, pd)},
}


@dataclass(frozen=True)
class Candidates:
    ml: str
    baseline: str


def pick_best(val: dict[str, Metrics]) -> str:
    """검증 WAPE가 최저값에 가까운 것들 중 치우침이 가장 작은 것. 입력 순서에 영향받지 않는다."""
    best = min(m.wape for m in val.values())
    near = {name: m for name, m in val.items() if m.wape - best <= 0.005 + 1e-9}
    return min(near, key=lambda n: (abs(near[n].bias), near[n].wape, n))


def select_candidates(val: dict[str, Metrics]) -> Candidates:
    """검증 지표만 받는다. 테스트 결과를 보고 고를 수 없게 하기 위해서다."""
    return Candidates(ml=pick_best({name: val[name] for name in boosting.ALGORITHMS}),
                      baseline=pick_best({name: val[name] for name in BASELINES}))


def is_ml_eligible(ml_val: Metrics, base_val: Metrics, ml_test: Metrics, base_test: Metrics) -> bool:
    return ml_val.wape < base_val.wape and ml_test.wape < base_test.wape


def eligible(candidates: Candidates, val: dict[str, Metrics], test: dict[str, Metrics]) -> set[str]:
    """채택할 수 있는 모델. 후보가 아닌 모델은 테스트 점수가 좋아도 들어가지 않는다."""
    ml, base = candidates.ml, candidates.baseline
    return {base, ml} if is_ml_eligible(val[ml], val[base], test[ml], test[base]) else {base}


class ModelFailed(Exception):
    """어느 모델에서 실패했는지 작업 기록에 남긴다."""

    code = "MODEL_FAILED"

    def __init__(self, algorithm: str, cause: Exception):
        super().__init__(f"{algorithm}: {describe(cause)}")


@contextmanager
def _blame(algorithm: str) -> Iterator[None]:
    try:
        yield
    except Exception as error:
        raise ModelFailed(algorithm, error) from error


@dataclass(frozen=True)
class Chosen:
    """검증 구간으로 고른 설정과 그 결과."""

    metrics: Metrics
    predicted: np.ndarray
    config: boosting.Config | None = None  # 기준 모델은 설정이 없다
    search: dict[str, Metrics] = field(default_factory=dict)


def _choose(algorithm: str, train: pd.DataFrame, validation: pd.DataFrame) -> Chosen:
    if algorithm in BASELINES:
        predicted = BASELINES[algorithm](validation)
        return Chosen(score(validation["y"], predicted), predicted)
    predictions = {name: boosting.fit(algorithm, config, train).predict(validation)
                   for name, config in boosting.CONFIGS.items()}
    search = {name: score(validation["y"], predicted) for name, predicted in predictions.items()}
    best = pick_best(search)
    return Chosen(search[best], predictions[best], boosting.CONFIGS[best], search)


def save_candidates(engine: Engine, experiment_id: int, candidates: Candidates) -> None:
    """테스트를 채점하기 전에 커밋한다."""
    with engine.begin() as conn:
        for role, algorithm in (("ml_candidate", candidates.ml), ("baseline_candidate", candidates.baseline)):
            conn.execute(text("UPDATE model_runs SET selection_role = :role "
                              "WHERE experiment_id = :id AND algorithm = :algorithm"),
                         {"role": role, "id": experiment_id, "algorithm": algorithm})


def score_test(engine: Engine, experiment_id: int, actual: ArrayLike,
               predicted: dict[str, ArrayLike]) -> dict[str, Metrics]:
    with engine.connect() as conn:
        roles = conn.scalar(text("SELECT count(selection_role) FROM model_runs WHERE experiment_id = :id"),
                            {"id": experiment_id})
    if roles != 2:
        raise RuntimeError("후보를 저장하기 전에는 테스트 구간을 채점할 수 없다")
    return {algorithm: score(actual, values) for algorithm, values in predicted.items()}


def _hash(weekly: pd.DataFrame) -> str:
    ordered = weekly.sort_values(["sku", "week_start"])
    return hashlib.sha256(ordered.to_csv(index=False, lineterminator="\n").encode()).hexdigest()


def run_experiment(engine: Engine, model_dir: Path, experiment_id: int) -> Finalize:
    with engine.connect() as conn:
        weekly = load_weekly(conn)
    if weekly.empty:
        raise ValueError("적재한 판매 데이터가 없음")
    parts = split_rows(build_features(weekly))

    chosen: dict[str, Chosen] = {}
    for algorithm in ALGORITHMS:
        with _blame(algorithm):
            chosen[algorithm] = _choose(algorithm, parts.train, parts.validation)
    val = {algorithm: choice.metrics for algorithm, choice in chosen.items()}
    candidates = select_candidates(val)
    save_candidates(engine, experiment_id, candidates)

    # 여기부터 테스트 구간을 쓴다. 고른 설정으로 검증 구간까지 다시 학습하고, 채점한 그 모델로 다음 주도 예측한다.
    folder = Path(f"experiment-{experiment_id}")
    (model_dir / folder).mkdir(parents=True, exist_ok=True)
    known = pd.concat([parts.train, parts.validation])
    test_predictions: dict[str, np.ndarray] = {}
    next_predictions: dict[str, np.ndarray] = {}
    paths: dict[str, str] = {}
    for algorithm, choice in chosen.items():
        with _blame(algorithm):
            if choice.config is None:
                predict = BASELINES[algorithm]
            else:
                fitted = boosting.fit(algorithm, choice.config, known)
                paths[algorithm] = (folder / fitted.save(model_dir / folder).name).as_posix()
                predict = fitted.predict
            test_predictions[algorithm] = predict(parts.test)
            next_predictions[algorithm] = predict(parts.next_week)
    test = score_test(engine, experiment_id, parts.test["y"], test_predictions)
    adoptable = eligible(candidates, val, test)

    targets = pd.concat([parts.validation, parts.test, parts.next_week])[["sku", "target_week"]]
    data_hash = _hash(weekly)

    def finalize(conn: Connection) -> None:
        for algorithm, choice in chosen.items():
            config = choice.config
            metrics = {"validation": asdict(val[algorithm]), "test": asdict(test[algorithm])}
            if config:
                metrics["search"] = {name: asdict(found) for name, found in choice.search.items()}
            run_id = conn.scalar(text("""
                UPDATE model_runs SET
                  train_cutoff = :train_cutoff, val_cutoff = :val_cutoff, test_cutoff = :test_cutoff,
                  anchor_date = :anchor_date, hyperparams = CAST(:hyperparams AS jsonb),
                  feature_list = CAST(:feature_list AS jsonb), lib_versions = CAST(:lib_versions AS jsonb),
                  metrics = CAST(:metrics AS jsonb), data_hash = :data_hash, model_path = :model_path,
                  is_eligible = :is_eligible
                WHERE experiment_id = :experiment_id AND algorithm = :algorithm RETURNING run_id"""), {
                "train_cutoff": SPLIT.train_end, "val_cutoff": SPLIT.val_end, "test_cutoff": SPLIT.test_end,
                "anchor_date": SPLIT.test_end + timedelta(days=6),
                "hyperparams": json.dumps(
                    {"config": config.name, **boosting.params(algorithm, config)} if config else {}),
                "feature_list": json.dumps(config.features if config else []),
                "lib_versions": json.dumps(LIB_VERSIONS), "metrics": json.dumps(metrics, allow_nan=False),
                "data_hash": data_hash, "model_path": paths.get(algorithm), "is_eligible": algorithm in adoptable,
                "experiment_id": experiment_id, "algorithm": algorithm})
            units = clip_units(np.concatenate(
                [choice.predicted, test_predictions[algorithm], next_predictions[algorithm]]))
            conn.execute(
                text("INSERT INTO forecasts (run_id, sku, origin_week, target_week, predicted_units) "
                     "VALUES (:run_id, :sku, :origin, :target, :units)"),
                [{"run_id": run_id, "sku": sku, "origin": week - timedelta(weeks=1), "target": week, "units": value}
                 for sku, week, value in zip(targets["sku"], targets["target_week"], units.tolist(), strict=True)])

    return finalize


def new_experiment(conn: Connection) -> tuple[int, list[int]]:
    """실험과 하위 모델 4행을 등록한다. 한 트랜잭션에서 부른다."""
    experiment_id = conn.scalar(text("INSERT INTO training_experiments DEFAULT VALUES RETURNING experiment_id"))
    sql = text("INSERT INTO model_runs (experiment_id, algorithm) VALUES (:id, :algorithm) RETURNING run_id")
    return experiment_id, [conn.scalar(sql, {"id": experiment_id, "algorithm": name}) for name in ALGORITHMS]


def _sync_runs(conn: Connection, experiment_id: int, status: str, error: str | None) -> None:
    """하위 4행을 실험과 같은 상태로 바꾼다. 오류는 원인 모델에만 적고 나머지는 중단으로 남긴다."""
    for algorithm in ALGORITHMS:
        cause = error
        if error is not None and error != "INTERRUPTED":
            prefix = f"{algorithm}: "
            cause = error.removeprefix(prefix) if error.startswith(prefix) else "EXPERIMENT_ABORTED"
        conn.execute(text("""
            UPDATE model_runs SET status = CAST(:status AS job_status), error = :error,
              started_at = CASE WHEN :status = 'RUNNING' THEN clock_timestamp() ELSE started_at END,
              finished_at = CASE WHEN :status = 'RUNNING' THEN NULL ELSE clock_timestamp() END
            WHERE experiment_id = :id AND algorithm = :algorithm"""),
            {"status": status, "error": cause, "id": experiment_id, "algorithm": algorithm})


def training_job(engine: Engine, model_dir: Path) -> JobSpec:
    return JobSpec("training_experiments", "experiment_id",
                   lambda experiment_id: run_experiment(engine, model_dir, experiment_id), _sync_runs)
