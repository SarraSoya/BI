"""Tests rapides des règles de préparation et du pipeline ML."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pandas as pd


ML_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ML_DIR))

from utils_ml import (  # noqa: E402
    SCORE_TO_CLASS,
    build_pipeline,
    load_harmonized_data,
    prepare_experiment_data,
    scores_to_classes,
)


def load_config(script_name: str):
    path = ML_DIR / script_name
    spec = importlib.util.spec_from_file_location(f"test_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.CONFIG


def test_required_columns_exist():
    data = load_harmonized_data()
    for script in [
        "01_performance_xgboost.py",
        "02_motivation_random_forest.py",
        "03_ai_literacy_logistic.py",
        "04_pensee_critique_svm.py",
    ]:
        config = load_config(script)
        assert set(config.features + [config.target]).issubset(data.columns)


def test_score_mapping_1_to_5():
    scores = pd.Series([1, 2, 3, 4, 5])
    assert scores_to_classes(scores).tolist() == [0, 0, 1, 2, 2]
    assert SCORE_TO_CLASS == {1: 0, 2: 0, 3: 1, 4: 2, 5: 2}


def test_targets_have_no_missing_values_after_filtering():
    data = load_harmonized_data()
    for script in [
        "01_performance_xgboost.py",
        "02_motivation_random_forest.py",
        "03_ai_literacy_logistic.py",
        "04_pensee_critique_svm.py",
    ]:
        _, y, _ = prepare_experiment_data(data, load_config(script))
        assert not y.isna().any()


def test_target_is_never_a_feature():
    for script in [
        "01_performance_xgboost.py",
        "02_motivation_random_forest.py",
        "03_ai_literacy_logistic.py",
        "04_pensee_critique_svm.py",
    ]:
        config = load_config(script)
        assert config.target not in config.features


def test_pipeline_fits_a_small_real_sample():
    data = load_harmonized_data()
    config = load_config("02_motivation_random_forest.py")
    X, y, _ = prepare_experiment_data(data, config)
    # Échantillon stratifié simple : 30 lignes par classe suffisent à ce test.
    indices = y.groupby(y).head(30).index
    pipeline = build_pipeline(config)
    pipeline.fit(X.loc[indices], y.loc[indices])
    predictions = pipeline.predict(X.loc[indices].head(10))
    assert len(predictions) == 10
