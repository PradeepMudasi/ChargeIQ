"""Read and reconcile the published Phase 7 daily demand before modeling."""

from datetime import date
from decimal import Decimal

from pyspark.sql import functions as F

from phase7_io import SPARK_OUTPUT
from phase7_validation import compare, output_schema, reference

SOURCE = f"{SPARK_OUTPUT}/dataframe/daily_demand"
FIRST, LAST = date(2011, 7, 29), date(2020, 12, 31)
TRAIN_END, VALIDATION_END = date(2017, 12, 31), date(2019, 12, 31)
TARGETS = {"energy_kwh": "total_energy_kwh", "sessions": "sessions"}
EXPECTED = (3444, 259411, Decimal("2216493.714656"), FIRST, LAST)


def observed_daily(spark, hdfs):
    frame = spark.read.parquet(SOURCE)
    if frame.schema != output_schema("daily_demand"):
        raise ValueError(f"Unexpected Phase 7 daily Parquet schema: {frame.schema.simpleString()}")
    checks = frame.agg(
        F.count("*"), F.sum("sessions"), F.sum("total_energy_kwh"), F.min("start_date"), F.max("start_date"),
        F.countDistinct("start_date"),
        F.count(F.when(F.col("sessions").isNull() | F.col("total_energy_kwh").isNull()
                       | (F.col("sessions") <= 0) | (F.col("total_energy_kwh") < 0), 1)),
    ).first()
    if tuple(checks) != (*EXPECTED, EXPECTED[0], 0) or (LAST - FIRST).days + 1 != EXPECTED[0]:
        raise ValueError("Daily coverage, uniqueness, quality, or exact Phase 7 totals failed reconciliation.")
    daily = [row.asDict() for row in frame.collect()]
    groups = {}
    for engine in ("rdd", "sql"):
        other = spark.read.parquet(f"{SPARK_OUTPUT}/{engine}/daily_demand")
        groups[f"spark_{engine}"] = compare("daily_demand", daily, [row.asDict() for row in other.collect()], engine)
    for engine, pattern in (("hive", "[0-9]*"), ("mapreduce", "part-*")):
        path = f"/chargeiq/analytics/{engine}/daily_demand/{pattern}"
        groups[engine] = compare("daily_demand", daily, reference("daily_demand", hdfs.lines(path),
                                                                engine == "mapreduce"), engine)
    return frame, {
        "path": SOURCE, "schema": frame.schema.simpleString(), "days": checks[0], "sessions": checks[1],
        "energy_kwh": checks[2], "first_date": FIRST, "last_date": LAST, "missing_calendar_dates": 0,
        "matched_daily_groups": groups,
        "boundary_days": sorted((row for row in daily if row["start_date"] in (FIRST, LAST)),
                                key=lambda row: row["start_date"]),
    }


def calendar_daily(daily, end=None):
    """Retain missing dates and the optional future date as null observations."""
    bounds = daily.agg(F.min("start_date").alias("first"), F.max("start_date").alias("last"))
    final = F.greatest(F.col("last"), F.lit(end)) if end else F.col("last")
    calendar = bounds.select(F.explode(F.sequence("first", final)).alias("start_date"), "first", "last")
    return (calendar.join(daily.select("start_date", *TARGETS.values()), "start_date", "left")
            .withColumn("potential_partial_boundary",
                        (F.col("start_date") == F.col("first")) | (F.col("start_date") == F.col("last")))
            .withColumn("observed", F.col("sessions").isNotNull() & F.col("total_energy_kwh").isNotNull())
            .drop("first", "last"))


def chronological_sets(features):
    history = features.where("eligible AND observed")
    day = F.col("target_date")
    return {
        "training": history.where(day <= TRAIN_END),
        "validation": history.where((day > TRAIN_END) & (day <= VALIDATION_END)),
        "test": history.where((day > VALIDATION_END) & (day <= LAST)),
    }


def expanding_folds(sets):
    """2018 is predicted from training through 2017, and 2019 from data through 2018."""
    history = sets["training"]
    for year in (2018, 2019):
        score = sets["validation"].where(F.year("target_date") == year)
        yield year, history, score
        history = history.unionByName(score)
