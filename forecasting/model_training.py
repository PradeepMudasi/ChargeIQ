"""Small, reproducible Spark ML regression grids and fold-local training."""

from math import isfinite
from time import perf_counter

from pyspark.ml import Pipeline, PipelineModel
from pyspark.ml.feature import VectorAssembler
from pyspark.ml.regression import GBTRegressor, LinearRegression, RandomForestRegressor
from pyspark.sql import functions as F

from availability import available_labels
from baselines import nonnegative
from data_preparation import TARGETS
from features import FEATURES

SEED = 42
GRIDS = {
    "linear_regression": (
        {"regParam": 0.01, "elasticNetParam": 0.0, "standardization": True, "maxIter": 60},
        {"regParam": 0.15, "elasticNetParam": 0.0, "standardization": True, "maxIter": 60},
    ),
    "random_forest": (
        {"maxDepth": 4, "numTrees": 32, "seed": SEED},
        {"maxDepth": 7, "numTrees": 32, "seed": SEED},
    ),
    "gradient_boosted_trees": (
        {"maxDepth": 2, "maxIter": 25, "stepSize": 0.1, "seed": SEED},
        {"maxDepth": 4, "maxIter": 25, "stepSize": 0.1, "seed": SEED},
    ),
}
ESTIMATORS = {"linear_regression": LinearRegression, "random_forest": RandomForestRegressor,
              "gradient_boosted_trees": GBTRegressor}


def fit_model(history, target, model, parameters, origin):
    training = available_labels(history, origin).select(*FEATURES, F.col(TARGETS[target]).cast("double").alias("label"))
    pipeline = Pipeline(stages=[
        VectorAssembler(inputCols=list(FEATURES), outputCol="features", handleInvalid="error"),
        ESTIMATORS[model](featuresCol="features", labelCol="label", **parameters),
    ])
    started = perf_counter()
    fitted = pipeline.fit(training)
    return fitted, perf_counter() - started


def predict(model, dates):
    # The inference frame has dates and historical features, with neither current target column.
    inputs = dates.select("target_date", *FEATURES)
    started = perf_counter()
    values = model.transform(inputs).select("target_date", nonnegative(F.col("prediction")).alias("value")).collect()
    if any(row.value is None or not isfinite(row.value) for row in values):
        raise ValueError("Spark returned a missing or non-finite prediction.")
    if len({row.target_date for row in values}) != len(values):
        raise ValueError("Spark returned duplicate forecast dates.")
    return {row.target_date: row.value for row in values}, perf_counter() - started


def save_and_verify(model, path, dates, expected):
    model.write().save(path)
    reread, seconds = predict(PipelineModel.load(path), dates)
    if reread.keys() != expected.keys() or any(abs(reread[day] - value) > 1e-9 for day, value in expected.items()):
        raise ValueError("Reloaded pipeline predictions differed from the fitted model.")
    return {"verified_rows": len(reread), "absolute_tolerance": 1e-9, "prediction_seconds": seconds}
