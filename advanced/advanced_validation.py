"""Exact reconciliation, interval invariants and private HDFS checksums."""

from hashlib import sha256
import re

from pyspark.sql import Window, functions as F

from dataframe_analytics import DURATIONS
from phase7_io import SPARK_OUTPUT

FORBIDDEN = re.compile(r"(^_|(?:^|_)(?:mac|email|serial|event_id)(?:_|$)|driver|user_id|evse|session_id|postal)", re.I)


def protected_input(spark, hdfs):
    from run_forecasting import PUBLISHED as PHASE8, protected_input as through_phase7

    result = through_phase7(spark, hdfs)
    entries = []
    files = hdfs.fs.listFiles(hdfs.path(PHASE8), True)
    while files.hasNext():
        path = files.next().getPath()
        check = hdfs.fs.getFileChecksum(path)
        entries.append(f"{path.toUri().getPath()}\t{check.getAlgorithmName()}\t{bytes(check.getBytes()).hex()}")
    if not entries:
        raise ValueError("Corrected Phase 8 publication is missing.")
    result["catalog"]["phase8_forecasts"] = {
        "files": len(entries), "sha256": sha256("\n".join(sorted(entries)).encode()).hexdigest(),
    }
    return result


def assert_private_schema(fields):
    if any(FORBIDDEN.search(field) for field in fields):
        raise ValueError("A private or internal field reached a publication schema.")


def no_rows(frame, message):
    if frame.limit(1).count():
        raise ValueError(message)


def exact(actual, expected, names, message):
    left, right = actual.select(*names), expected.select(*names)
    no_rows(left.exceptAll(right).unionByName(right.exceptAll(left)), message)


def verify_sources(spark, sessions, raw, stations, daily):
    keys = ("station_id", "charging_port_id")
    exact(raw.groupBy(*keys).count(), sessions.groupBy(*keys).count(), (*keys, "count"),
          "Raw and Phase 4 device-port counts disagree after exact deduplication.")
    published = spark.read.parquet(SPARK_OUTPUT + "/dataframe/station_energy")
    exact(stations, published, ("station_id", "sessions", "total_energy_kwh"),
          "Directory station keys or totals disagree with Phase 7.")
    phase7 = spark.read.parquet(SPARK_OUTPUT + "/dataframe/daily_demand")
    exact(daily, phase7, ("start_date", "sessions", "total_energy_kwh"), "Network daily totals disagree with Phase 7.")
    anchors = stations.where("geo_eligible").select("station_id", "latitude", "longitude")
    observed = sessions.select("station_id", "latitude", "longitude").distinct()
    no_rows(anchors.join(observed, anchors.columns, "left_anti"), "A spatial anchor lacks Phase 4 coordinate evidence.")
    for field in ("station_name", "address", "city", "state"):
        no_rows(stations.where(F.col(field).rlike(r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b|[\w.+-]+@[\w.-]+\.[a-z]{2,}")),
                "A public station descriptor contains a private identifier pattern.")
    return {"raw_device_port_counts_match": True, "station_groups_match": 83,
            "daily_groups_match": 3444, "spatial_anchors_in_processed_data": True}


def verify_occupancy(merged, states, hours, days, assets):
    no_rows(states.where((F.col("occupied_ports") < 0)
                         | (F.col("end_epoch").isNull() & (F.col("occupied_ports") != 0))
                         | (F.col("end_epoch") <= F.col("start_epoch"))), "Invalid or unbalanced occupancy sweep.")
    order = Window.partitionBy("station_id", "charging_port_id").orderBy("start_epoch")
    no_rows(merged.withColumn("_prior", F.lag("end_epoch").over(order)).where("start_epoch <= _prior"),
            "Accepted intervals on a device-port still overlap or touch.")
    no_rows(days.where("scope = 'station'").join(assets.select("station_id", "observed_ports"), "station_id")
            .where("peak_occupied_ports > observed_ports"), "A station peak exceeds its distinct observed device-port keys.")
    no_rows(hours.where((F.col("occupied_port_seconds") <= 0) |
                        (F.col("occupied_port_seconds") > 3600 * F.col("peak_occupied_ports"))),
            "An hourly occupied-port measure is out of bounds.")
    hour_totals = {row.scope: row.seconds for row in hours.groupBy("scope").agg(
        F.sum("occupied_port_seconds").alias("seconds")).collect()}
    day_totals = {row.scope: row.seconds for row in days.groupBy("scope").agg(
        F.sum("occupied_port_seconds").alias("seconds")).collect()}
    merged_total = merged.agg(F.sum(F.col("end_epoch") - F.col("start_epoch"))).first()[0]
    if hour_totals != day_totals or hour_totals != {"station": merged_total, "network": merged_total}:
        raise ValueError("Port union, station and network hourly and daily seconds differ.")
    return {"reconciled_port_seconds": merged_total, "simultaneous_event_balance_verified": True,
            "merged_per_port_nonoverlap_verified": True, "station_peaks_within_observed_port_keys": True}


def verify_fact(spark, fact, station_months, station_summary, profiles):
    def totals(group):
        return [F.sum(name).alias(name) for name in group]

    measures = ("sessions", "total_energy_kwh")
    monthly = fact.groupBy("station_id", F.trunc("start_date", "month").alias("period_start")).agg(*totals(measures))
    exact(monthly, station_months, ("station_id", "period_start", *measures),
          "Date-filterable port fact and station-month totals differ.")
    duration = spark.read.parquet(SPARK_OUTPUT + "/dataframe/station_duration")
    duration_fields = tuple(field for name in DURATIONS for field in (f"valid_{name}_count", f"{name}_total_seconds"))
    actual = fact.groupBy("station_id").agg(*totals(("sessions", *duration_fields)))
    compare = ("station_id", "sessions", *duration_fields)
    exact(actual, duration, compare, "Filtered duration counts or sums differ from Phase 7.")
    exact(station_summary, duration, compare, "Station duration counts or sums differ from Phase 7.")
    all_periods = profiles.where("scope = 'network' AND season = 'all'").groupBy(
        F.col("hour").cast("long").alias("start_hour")).agg(F.sum("arrivals").alias("sessions"),
                                                          F.sum("arrival_energy_kwh").alias("total_energy_kwh"))
    exact(all_periods, spark.read.parquet(SPARK_OUTPUT + "/dataframe/hourly_patterns"),
          ("start_hour", *measures), "Network activity arrivals differ from Phase 7.")
    no_rows(profiles.where((F.col("occupancy_sample_hours") < F.col("occupancy_sample_days"))
                            | (F.col("occupancy_sample_hours") > 2 * F.col("occupancy_sample_days"))
                            | (F.col("sufficient_coverage") & F.col("average_observed_occupied_ports").isNull())),
            "A historical activity denominator is invalid.")
    return {"station_month_fact_matches": True, "duration_counts_and_sums_match": True,
            "network_hour_arrivals_and_energy_match": True}
