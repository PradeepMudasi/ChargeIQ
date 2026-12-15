"""Historical forecasting rules on the same eligible dates as Spark models."""

from pyspark.sql import functions as F

BASELINES = {"persistence": "lag_1", "seasonal_naive": "lag_7", "moving_average_7": "mean_7"}


def nonnegative(value):
    return F.when(value < 0, F.lit(0.0)).otherwise(value)


def baseline_predictions(features, target):
    return features.select("target_date", *(nonnegative(F.col(f"{target}_{feature}")).alias(name)
                                            for name, feature in BASELINES.items()))
