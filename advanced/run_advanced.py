"""Build, verify and publish ChargeIQ Phase 9A historical data."""

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import re
import sys
from time import perf_counter
from uuid import uuid4

from pyspark import StorageLevel
from pyspark.sql import functions as F

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / directory) for directory in ("spark", "forecasting")]
from phase7_io import Hdfs, OUT, PARQUET, RAW, spark_settings, write_json
from preprocessing import PACIFIC
from run_analytics import spark_session

import anomalies
import geospatial
import historical_profiles
import network_evolution
import occupancy
import station_metadata
from advanced_validation import (assert_private_schema, no_rows, protected_input, verify_fact, verify_occupancy,
                                 verify_sources)

PARENT = "/chargeiq/analytics"
PUBLISHED = PARENT + "/advanced"
DATASETS = (
    "station_directory/stations", "occupancy/segments", "occupancy/hourly", "occupancy/daily",
    "historical_profiles/activity", "station_comparison/daily_port_technology", "station_comparison/summary",
    "network_evolution/network_periods", "network_evolution/station_monthly", "network_evolution/ports",
    "demand_anomalies/daily", "geospatial/sites", "geospatial/coverage_grid", "expansion/grid_indicators",
)
PARTITIONS = {"occupancy/hourly": "year", "occupancy/segments": "scope"}
FIRST, LAST = date(2011, 7, 29), date(2020, 12, 31)


def output_path(root, dataset):
    if (root != PUBLISHED and not re.fullmatch(r"/chargeiq/analytics/\.phase9a-[0-9a-f]{32}/results", root)
            or dataset not in DATASETS):
        raise ValueError("Unsafe Phase 9A output path.")
    return f"{root}/{dataset}"


def clock_boundaries(spark, first, last):
    bounds = spark.range(1).select(*(F.unix_seconds(F.to_utc_timestamp(
        F.lit(f"{day} 00:00:00").cast("timestamp"), PACIFIC)) for day in (first, last + timedelta(days=1)))).first()
    return tuple(bounds)


def write_dataset(spark, hdfs, root, name, frame):
    started = perf_counter()
    assert_private_schema(frame.columns)
    path = output_path(root, name)
    writer = frame.coalesce(1).write.mode("errorifexists")
    partition = PARTITIONS.get(name)
    if partition:
        writer = writer.partitionBy(partition)
    writer.parquet(path)
    readback = spark.read.parquet(path)
    # Parquet readers can relax array-element nullability while keeping the column type.
    actual = {field.name: field.dataType.simpleString() for field in readback.schema}
    if actual != {field.name: field.dataType.simpleString() for field in frame.schema}:
        raise ValueError(f"Output schema changed on read-back for {name}.")
    count = readback.count()
    if count == 0 or count != frame.count():
        raise ValueError(f"Output row count changed on read-back for {name}.")
    summary = hdfs.fs.getContentSummary(hdfs.path(path))
    return {"path": output_path(PUBLISHED, name), "rows": count, "logical_bytes": summary.getLength(),
            "parquet_parts": summary.getFileCount() - 1, "partition_column": partition,
            "schema": readback.schema.simpleString(), "seconds": perf_counter() - started}


def build(spark, hdfs, args, report, keep):
    timings = report["stage_seconds"] = {}
    started = perf_counter()
    sessions = keep(spark.read.parquet(PARQUET))
    raw = keep(station_metadata.raw_stations(spark, RAW))
    daily = keep(sessions.groupBy("start_date").agg(F.count("*").alias("sessions"),
                                                  F.sum("energy_kwh").alias("total_energy_kwh")))
    bounds = daily.agg(F.count("*"), F.sum("sessions"), F.sum("total_energy_kwh"), F.min("start_date"),
                       F.max("start_date")).first()
    if (bounds[0], bounds[1], str(bounds[2]), bounds[3], bounds[4]) != (
            3444, 259411, "2216493.714656000000", FIRST, LAST):
        raise ValueError("Phase 4/7 historical source totals failed reconciliation.")
    assets = keep(station_metadata.observed_assets(sessions))
    metadata = station_metadata.metadata(raw)
    directory = keep(geospatial.station_sites(assets.join(metadata, "station_id")).checkpoint(eager=True))
    checked = verify_sources(spark, sessions, raw, directory, daily)
    if directory.count() != 83:
        raise ValueError("The historical directory must retain all 83 device keys.")
    closest = geospatial.nearest(directory.where("geo_eligible"), "station_id")
    directory = keep(directory.join(closest, "station_id", "left").checkpoint(eager=True))
    report["station_directory"] = directory.agg(
        F.count("*").alias("devices"), F.sum("observed_ports").alias("ports"),
        F.countDistinct("station_name").alias("canonical_names"), F.countDistinct("site_id").alias("geographic_sites"),
        F.count(F.when(F.col("geo_eligible"), 1)).alias("geo_eligible_devices"),
        F.sum(F.when(~F.col("geo_eligible"), F.col("sessions")).otherwise(0)).alias("sessions_without_verified_site"),
        F.count(F.when(F.col("name_variants") > 1, 1)).alias("device_name_conflicts"),
        F.count(F.when(F.col("address_variants") > 1, 1)).alias("device_address_conflicts"),
        F.count(F.when(F.col("coordinate_variants") > 1, 1)).alias("devices_with_coordinate_variants"),
        F.max("coordinate_spread_m").alias("maximum_coordinate_spread_m"),
        F.sum("missing_or_implausible_coordinate_rows").alias("missing_or_implausible_coordinate_rows"),
        F.min("nearest_station_m").alias("minimum_nearest_device_m"),
        F.max("nearest_station_m").alias("maximum_nearest_device_m"),
    ).first().asDict()
    report["station_directory"].update(
        distinct_raw_names=raw.select("station_name").distinct().count(),
        sessions=bounds[1], energy_kwh=bounds[2], first_date=bounds[3], last_date=bounds[4],
    )
    timings["station_metadata_and_source_validation"] = perf_counter() - started
    print("Reconciled raw metadata identity and Phase 7 daily and station demand.", flush=True)

    started = perf_counter()
    epoch_start, epoch_end = clock_boundaries(spark, FIRST, LAST)
    intervals = keep(occupancy.intervals(sessions, epoch_start, epoch_end))
    stats = {row.interval_status: row["count"] for row in intervals.groupBy("interval_status").count().collect()}
    if sum(stats.values()) != bounds[1] or not stats.get("included"):
        raise ValueError("Interval status counts do not cover the verified historical dataset.")
    valid = intervals.where("interval_status = 'included'")
    coverage = valid.agg(
        F.count(F.when(F.col("elapsed_duration_mismatch"), 1)).alias("included_reported_duration_disagreements"),
        F.count(F.when((F.col("raw_start") != F.col("start_epoch")) |
                       (F.col("raw_end") != F.col("end_epoch")), 1)).alias("clipped_intervals"),
        F.sum(F.col("raw_end") - F.col("raw_start") - F.col("end_epoch") + F.col("start_epoch")).alias("clipped_seconds"),
        F.count(F.when(F.col("raw_end") - F.col("raw_start") > 86400, 1)).alias("verified_intervals_longer_than_24_hours"),
        F.max(F.col("raw_end") - F.col("raw_start")).alias("maximum_verified_interval_seconds"),
        F.count(F.when(F.to_date(F.from_utc_timestamp(F.timestamp_seconds("start_epoch"), PACIFIC)) !=
                       F.to_date(F.from_utc_timestamp(F.timestamp_seconds(F.col("end_epoch") - 1), PACIFIC)), 1))
        .alias("verified_intervals_spanning_pacific_dates"),
    ).first().asDict()
    merged = keep(occupancy.merge_ports(valid).checkpoint(eager=True))
    overlap = merged.agg(
        F.count("*").alias("merged_device_port_intervals"),
        F.sum("overlapping_intervals").alias("overlapping_source_intervals"),
        F.countDistinct(F.when(F.col("overlapping_intervals") > 0, F.col("charging_port_id"))).alias("ports_with_overlaps"),
        F.sum(F.col("source_port_seconds") - F.col("end_epoch") + F.col("start_epoch")).alias("duplicate_port_seconds_removed"),
    ).first().asDict()
    alias_links = keep(station_metadata.aliases(raw))
    alias_states = occupancy.sweep(merged.join(F.broadcast(alias_links), "charging_port_id"), "_evse_alias")
    alias_checks = alias_states.where("occupied_ports > 1 AND end_epoch IS NOT NULL").agg(
        F.countDistinct("_evse_alias").alias("shared_aliases_with_concurrent_device_ports"),
        F.coalesce(F.sum(F.col("end_epoch") - F.col("start_epoch")), F.lit(0)).alias("shared_alias_overlap_group_seconds"),
    ).first().asDict()
    alias_checks.update(shared_evse_port_aliases=alias_links.select("_evse_alias").distinct().count(),
                        device_ports_with_shared_aliases=alias_links.select("charging_port_id").distinct().count())
    states = keep(occupancy.occupancy_sweeps(merged).checkpoint(eager=True))
    segments = states.where("occupied_ports > 0 AND end_epoch IS NOT NULL").select(
        "*", F.timestamp_seconds("start_epoch").alias("start_utc"), F.timestamp_seconds("end_epoch").alias("end_utc"))
    hours = keep(occupancy.hourly(segments).checkpoint(eager=True))
    days = keep(occupancy.daily(hours))
    checked.update(verify_occupancy(merged, states, hours, days, assets))
    overall = (segments.where("scope = 'network'").orderBy(F.desc("occupied_ports"), "start_epoch")
               .select("occupied_ports", "start_utc", "end_utc").first().asDict())
    duration_agreement = occupancy.merge_ports(valid.where(~F.col("elapsed_duration_mismatch")))
    sensitivity_peak = occupancy.sweep(duration_agreement).agg(F.max("occupied_ports")).first()[0]
    report["occupancy"] = {
        "interval_status": stats, "timestamp_coverage_pct": 100 * stats["included"] / bounds[1],
        "interval_quality": coverage, "device_port_union": overlap, "alias_investigation": alias_checks,
        "network_peak": overall,
        "network_peak_without_elapsed_duration_disagreements": sensitivity_peak,
        "positive_network_days": days.where("scope = 'network'").count(),
    }
    timings["occupancy_and_validation"] = perf_counter() - started
    print("Verified the port union, simultaneous occupancy sweep, and hourly and daily totals.", flush=True)

    started = perf_counter()
    slots = historical_profiles.clock_hours(spark, epoch_start, epoch_end)
    occupancy_stats = keep(historical_profiles.occupancy_statistics(days, slots).checkpoint(eager=True))
    activity = keep(historical_profiles.profiles(sessions, hours, days, slots).checkpoint(eager=True))
    fact = keep(historical_profiles.comparison_fact(sessions))
    network, station_months, ports = network_evolution.rollups(sessions, FIRST, LAST)
    station_months = keep(station_months)
    station_summary = directory.select("station_id", "site_id", "sessions", "total_energy_kwh", "observed_ports",
                                       "connector_types", "charging_technologies").join(
        historical_profiles.station_rollups(sessions), "station_id").join(occupancy_stats, "station_id", "left")
    checked.update(verify_fact(spark, fact, station_months, station_summary, activity))
    report["historical_profiles"] = [row.asDict() for row in activity.groupBy("scope", "activity_band")
                                     .count().orderBy("scope", "activity_band").collect()]
    network_profile = activity.where("scope = 'network' AND season = 'all' AND sufficient_coverage").select(
        "weekday", "hour", "average_arrivals_per_observed_day", "average_observed_occupied_ports",
        "arrival_sample_days", "occupancy_sample_hours", "activity_band")
    order_fields = ("average_observed_occupied_ports", "average_arrivals_per_observed_day")
    report["network_activity_examples"] = {
        "quieter": [row.asDict() for row in network_profile.where("activity_band = 'quieter'")
                    .orderBy(*order_fields, "weekday", "hour").limit(3).collect()],
        "busier": [row.asDict() for row in network_profile.where("activity_band = 'busier'")
                   .orderBy(*(F.desc(field) for field in order_fields), "weekday", "hour").limit(3).collect()],
    }
    report["network_evolution"] = {"years": [row.asDict() for row in network.where("period_grain = 'year'")
                                             .orderBy("period_start").collect()],
                                   "months": network.where("period_grain = 'month'").count()}
    anomaly = keep(anomalies.detect(daily))
    no_rows(anomaly.where(F.col("reference_last_date") >= F.col("start_date")),
            "Anomaly scoring included current or future observations.")
    report["anomalies"] = {
        "counts": [row.asDict() for row in anomaly.groupBy("metric", "classification")
                   .count().orderBy("metric", "classification").collect()],
        "largest_scores": [row.asDict() for row in anomaly.where("classification IN ('spike','drop')")
                           .orderBy(F.desc(F.abs("robust_score")), "start_date", "metric").limit(8).collect()],
    }
    timings["profiles_evolution_and_anomalies"] = perf_counter() - started

    started = perf_counter()
    sites = keep(geospatial.historical_sites(directory, occupancy_stats, station_months).checkpoint(eager=True))
    grid = keep(geospatial.coverage(geospatial.grid_cells(sites, args.grid_meters), sites, args.radius_meters)
                .checkpoint(eager=True))
    candidates = keep(geospatial.score_candidates(grid, args.weights))
    no_rows(sites.where((F.col("nearest_site_m") <= 0) | (F.col("nearest_site_m") > 20_000)),
            "A distinct site distance is implausible.")
    no_rows(candidates.where((F.col("exploratory_score") < 0) | (F.col("exploratory_score") > 1 + 1e-12)),
            "An exploratory score is outside its documented range.")
    report["geospatial"] = sites.agg(
        F.count("*").alias("sites"), F.sum("sessions").alias("located_sessions"),
        F.sum("total_energy_kwh").alias("located_energy_kwh"), F.min("nearest_site_m").alias("min_nearest_site_m"),
        F.percentile_approx("nearest_site_m", 0.5).alias("median_nearest_site_m"),
        F.max("nearest_site_m").alias("max_nearest_site_m"),
        F.max("located_energy_share").alias("top_site_energy_share"),
        F.sum(F.pow("located_energy_share", 2)).alias("site_energy_hhi_0_to_1"),
    ).first().asDict()
    report["geospatial"].update(grid.agg(F.count("*").alias("grid_cells"),
        F.count(F.when(F.col("nearby_sites") > 0, 1)).alias("grid_cells_with_nearby_sites"),
        F.max("nearest_site_m").alias("maximum_grid_nearest_site_m")).first().asDict())
    report["expansion"] = {
        "weights": args.weights, "grid_meters": args.grid_meters, "radius_meters": args.radius_meters,
        "score_counts": {r.evidence_status: r["count"] for r in candidates.groupBy("evidence_status").count().collect()},
        "score_range": candidates.agg(F.min("exploratory_score").alias("minimum"),
                                      F.max("exploratory_score").alias("maximum")).first().asDict(),
    }
    checked.update(anomaly_history_strictly_precedes_target=True, spatial_and_candidate_ranges_verified=True)
    report["validation"] = checked
    timings["coverage_and_expansion"] = perf_counter() - started
    return dict(zip(DATASETS, (directory, segments, hours, days, activity, fact, station_summary, network,
                               station_months, ports, anomaly, sites, grid, candidates), strict=True))


def run(spark, args, report):
    hdfs = Hdfs(spark)
    hdfs.private("/chargeiq")
    hdfs.private(PARENT)
    lock = hdfs.path(PARENT + "/.phase9a-lock")
    hdfs.fs.create(lock, False).close()
    stage = f"{PARENT}/.phase9a-{uuid4().hex}"
    root, backup = stage + "/results", stage + "/previous"
    before = None
    published = False
    cached = []

    def keep(frame):
        cached.append(frame)
        return frame.persist(StorageLevel.MEMORY_AND_DISK)

    try:
        started = perf_counter()
        before = protected_input(spark, hdfs)
        report["input_integrity"] = {"before": before}
        preflight = OUT / "phase9a-preflight-protected.json"
        if preflight.exists():
            report["input_integrity"]["matches_initial_inspection"] = (
                before == json.loads(preflight.read_text(encoding="utf-8")))
        report["initial_checksum_seconds"] = perf_counter() - started
        hdfs.mkdir(stage)
        # Cut the repeatedly joined Spark plans at durable, private boundaries.
        spark.sparkContext.setCheckpointDir(stage + "/checkpoints")
        datasets = build(spark, hdfs, args, report, keep)
        report["outputs"] = {}
        for name, frame in datasets.items():
            print(f"Staging {name}.", flush=True)
            report["outputs"][name] = write_dataset(spark, hdfs, root, name, frame)
        after = protected_input(spark, hdfs)
        report["input_integrity"].update(after=after, unchanged=before == after)
        if before != after:
            raise ValueError("A protected Phase 1–8 HDFS dataset changed.")
        hdfs.publish(root, PUBLISHED, backup)
        published = True
        report["status"] = "verified_and_published"
    finally:
        try:
            if before is not None and "after" not in report["input_integrity"]:
                after = protected_input(spark, hdfs)
                report["input_integrity"].update(after=after, unchanged=before == after)
            for frame in reversed(cached):
                frame.unpersist()
        finally:
            if published or not hdfs.fs.exists(hdfs.path(backup)):
                hdfs.fs.delete(hdfs.path(stage), True)
            hdfs.fs.delete(lock, False)


def write_reports(report):
    OUT.mkdir(exist_ok=True)
    if report.get("outputs"):
        outputs = list(report["outputs"].values())
        report["publication_totals"] = {key: sum(row[key] for row in outputs)
                                        for key in ("rows", "logical_bytes", "parquet_parts")}
        report["publication_totals"]["datasets"] = len(outputs)
    write_json(OUT / "advanced_analytics_report.json", report)
    lines = ["ChargeIQ Phase 9A advanced historical analytics", "", f"Status {report['status']}",
             f"Elapsed seconds {report['elapsed_seconds']:.3f}"]
    for field in ("configuration", "station_directory", "occupancy", "historical_profiles", "network_activity_examples", "network_evolution",
                  "anomalies", "geospatial", "expansion", "validation", "post_publication_verification",
                  "publication_totals", "stage_seconds", "tests"):
        if field in report:
            lines.extend(("", field.replace("_", " ").capitalize(),
                          json.dumps(report[field], indent=2, default=str)))
    lines.extend(("", "HDFS publication",
                  *(f"{item['rows']:>8} rows  {item['logical_bytes']:>10} bytes  "
                    f"{item['parquet_parts']:>2} parts  {item['seconds']:6.2f} s  {item['path']}"
                    for item in report.get("outputs", {}).values()),
                  "", f"Protected input checksums matched {report.get('input_integrity', {}).get('unchanged')}",
                  "Run with advanced/run_advanced.ps1. See docs/advanced_analytics.md and docs/advanced_data_dictionary.md."))
    if "error" in report:
        lines.append(report["error"])
    (OUT / "advanced_analytics_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--grid-meters", type=int, default=400)
    parser.add_argument("--radius-meters", type=int, default=800)
    parser.add_argument("--weight-pairs", help="Comma-separated component=weight pairs")
    args = parser.parse_args()
    try:
        args.weights = ({key: float(value) for key, value in
                         (pair.split("=", 1) for pair in args.weight_pairs.split(","))}
                        if args.weight_pairs else geospatial.DEFAULT_WEIGHTS)
    except ValueError:
        parser.error("Use comma-separated component=weight pairs.")
    started = perf_counter()
    spark = spark_session("ChargeIQ Phase 9A historical analytics")
    spark.sparkContext.setLogLevel("ERROR")
    report = {"status": "failed", "configuration": {**spark_settings(spark), "python_version": sys.version.split()[0]}}
    try:
        run(spark, args, report)
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        spark.stop()
        report["elapsed_seconds"] = perf_counter() - started
        write_reports(report)


if __name__ == "__main__":
    main()
