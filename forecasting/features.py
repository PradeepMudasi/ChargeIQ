"""Calendar-aligned history at the close of the day before the target."""

from math import pi

from pyspark.sql import functions as F

from data_preparation import FIRST, TARGETS

LAGS = (1, 2, 3, 7, 14, 28)
WINDOWS = (7, 14, 28)
CALENDAR = ("weekday", "month", "weekend", "trend_day", "weekday_sin", "weekday_cos", "month_sin", "month_cos")
HISTORY = tuple(name for target in TARGETS for name in (
    *(f"{target}_lag_{lag}" for lag in LAGS),
    *(f"{target}_{stat}_{days}" for days in WINDOWS for stat in ("mean", "stddev")),
))
FEATURES = (*HISTORY, *CALENDAR)


def build_features(calendar, history):
    """Build lag and rolling features from each origin's completed-record snapshot."""
    age = F.col("age")
    historical = []
    for target in TARGETS:
        value = F.col(target).cast("double")
        historical.extend(F.max(F.when(age == lag, value)).alias(f"{target}_lag_{lag}") for lag in LAGS)
        for days in WINDOWS:
            previous = F.when(age <= days, value)
            complete = F.count(previous) == days
            historical.extend([
                F.when(complete, F.avg(previous)).alias(f"{target}_mean_{days}"),
                F.when(complete, F.stddev_pop(previous)).alias(f"{target}_stddev_{days}"),
            ])
    day = F.col("start_date")
    weekday = F.pmod(F.dayofweek(day) + 5, F.lit(7)) + 1
    month = F.month(day)
    weekly_angle = (weekday - 1) * (2 * pi / 7)
    monthly_angle = (month - 1) * (2 * pi / 12)
    return calendar.select(
        day.alias("target_date"), F.date_sub(day, 1).alias("forecast_origin"),
        F.date_sub(day, 28).alias("history_start_date"), "observed", "potential_partial_boundary",
        *TARGETS.values(), "label_available_from", weekday.alias("weekday"), month.alias("month"),
        (weekday >= 6).cast("int").alias("weekend"), F.datediff(day, F.lit(FIRST)).alias("trend_day"),
        F.sin(weekly_angle).alias("weekday_sin"), F.cos(weekly_angle).alias("weekday_cos"),
        F.sin(monthly_angle).alias("month_sin"), F.cos(monthly_angle).alias("month_cos"),
    ).join(history.groupBy("target_date").agg(*historical), "target_date", "left").withColumn(
        "eligible", F.col("energy_kwh_mean_28").isNotNull() & F.col("sessions_mean_28").isNotNull())
