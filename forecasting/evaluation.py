"""Forecast metrics and descriptive daily demand summaries."""

from collections import defaultdict
from math import fsum, isfinite, sqrt

from pyspark.sql import functions as F

from data_preparation import TARGETS


def metrics(actual, prediction):
    if len(actual) != len(prediction) or not actual:
        raise ValueError("Evaluation requires matching nonempty forecast and actual arrays.")
    observed = list(map(float, actual))
    if any(not isfinite(y) or y < 0 for y in (*observed, *prediction)):
        raise ValueError("Evaluation requires finite nonnegative values.")
    errors = [p - y for y, p in zip(observed, prediction)]
    size = len(errors)
    absolute = fsum(map(abs, errors))
    squared = fsum(error ** 2 for error in errors)
    mean = fsum(observed) / size
    variation = fsum((y - mean) ** 2 for y in observed)
    denominator = fsum(map(abs, observed))
    return {"rows": size, "mae": absolute / size, "rmse": sqrt(squared / size),
            "r2": 1 - squared / variation if variation else None,
            "wape_pct": 100 * absolute / denominator if denominator else None,
            "bias": fsum(errors) / size}


def score(rows):
    actual = [row["actual_value"] for row in rows]
    stats = metrics(actual, [row["predicted_value"] for row in rows])
    seasonal_mae = metrics(actual, [row["seasonal_naive"] for row in rows])["mae"]
    stats["mae_improvement_vs_seasonal_pct"] = 100 * (1 - stats["mae"] / seasonal_mae) if seasonal_mae else None
    return stats


def cases(dates, target, baselines):
    truth = dates.select("target_date", "forecast_origin", "potential_partial_boundary", TARGETS[target]).collect()
    reference = {row.target_date: row.asDict() for row in baselines}
    if len(truth) != len(reference) or {row.target_date for row in truth} != reference.keys():
        raise ValueError("Actual and baseline dates differ.")
    return {
        row.target_date: {"target_date": row.target_date, "forecast_origin": row.forecast_origin,
                          "potential_partial_boundary": row.potential_partial_boundary,
                          "actual_value": row[TARGETS[target]], **{key: value for key, value in
                          reference[row.target_date].items() if key != "target_date"}}
        for row in truth
    }


def prediction_rows(cases_by_day, predictions, target, model):
    if cases_by_day.keys() != predictions.keys():
        raise ValueError("Forecast dates differed from eligible evaluation dates.")
    return [{**cases_by_day[day], "prediction_target": target, "model": model, "predicted_value": value,
             "forecast_error": value - float(cases_by_day[day]["actual_value"])}
            for day, value in sorted(predictions.items())]


def monthly_errors(test_rows):
    months = defaultdict(list)
    for row in test_rows:
        key = (row["prediction_target"], row["model"], row["target_date"].isoformat()[:7])
        months[key].append(row)
    return [{"prediction_target": target, "model": model, "month": month, **score(rows)}
            for (target, model, month), rows in sorted(months.items())]


def exploratory(daily):
    calendar = (daily.withColumn("year", F.year("start_date")).withColumn("month", F.month("start_date"))
                .withColumn("weekday", F.pmod(F.dayofweek("start_date") + 5, F.lit(7)) + 1)
                .withColumn("day_type", F.when(F.col("weekday") >= 6, "weekend").otherwise("weekday")))

    def summarize(frame, *keys):
        columns = [F.count("*").alias("days")]
        for target, source in TARGETS.items():
            columns.extend([
                F.sum(source).alias(f"{target}_total"), F.avg(source).alias(f"{target}_mean"),
                F.stddev_pop(F.col(source).cast("double")).alias(f"{target}_stddev"),
            ])
        return [row.asDict() for row in frame.groupBy(*keys).agg(*columns).orderBy(*keys).collect()]

    def change(current, previous, key):
        base = float(previous[key])
        return 100 * (float(current[key]) / base - 1) if base else None

    years = summarize(calendar, "year")
    yoy = [{"year": current["year"], **{f"{target}_daily_mean_change_pct": change(current, previous, f"{target}_mean")
                                      for target in TARGETS},
            "partial_calendar_year_comparison": previous["year"] == 2011}
           for previous, current in zip(years, years[1:])]
    monthly = summarize(calendar.where(F.col("year").isin(2019, 2020)), "year", "month")
    by_month = {(row["year"], row["month"]): row for row in monthly}
    shifts = [{"month": month, **{f"{target}_daily_mean_change_pct": change(
        by_month[2020, month], by_month[2019, month], f"{target}_mean") for target in TARGETS}}
              for month in range(1, 13)]
    return {"overall_variability": summarize(calendar, "day_type"), "yearly": years, "year_over_year": yoy,
            "weekly_seasonality": summarize(calendar, "weekday"), "monthly_seasonality": summarize(calendar, "month"),
            "monthly_2019_2020": monthly, "monthly_distribution_shift_2020": shifts}
