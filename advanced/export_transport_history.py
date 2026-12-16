"""Materialize the Phase 9A geographical site profiles for offline transport use."""

from collections import defaultdict
from dataclasses import asdict, replace
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from pyspark.sql import Window, functions as F

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "spark"), str(ROOT / "forecasting")]
from historical_profiles import clock_hours
from occupancy import hourly
from run_advanced import FIRST, LAST, PUBLISHED, clock_boundaries, output_path
from run_analytics import spark_session
from transport.history import (ARCHIVE_END, ARCHIVE_START, CATALOG_VERSION, MIN_PROFILE_DAYS,
                               MIN_RANKED_PERIODS, TIME_ZONE, HistoricalAnchor, HistoricalCatalog,
                               HistoricalSite, HistoricalSummary, HourPattern)

DESTINATION = ROOT / "outputs" / "transport_history.json"


def duration_summary(daily, valid, seconds):
    count = sum(row[valid] for row in daily)
    return count, sum(row[seconds] for row in daily) / count if count else None


def activity_ranks(hours):
    eligible = sorted(
        (hour for hour in hours if hour.activity_band == "unranked"),
        key=lambda hour: (hour.average_observed_occupied_ports, hour.average_arrivals_per_observed_day),
    )
    keys = [(hour.average_observed_occupied_ports, hour.average_arrivals_per_observed_day) for hour in eligible]
    if len(eligible) < MIN_RANKED_PERIODS or len(set(keys)) < 2:
        return hours
    ranks = {}
    for i, (hour, key) in enumerate(zip(eligible, keys)):
        if i == 0 or key != keys[i - 1]:
            percentile = i / (len(eligible) - 1)
        label = "quieter" if percentile <= .25 else "busier" if percentile >= .75 else "typical"
        ranks[(hour.weekday, hour.hour)] = label
    return tuple(replace(hour, activity_band=ranks.get((hour.weekday, hour.hour), hour.activity_band))
                 for hour in hours)


def exposure(dates, clock):
    days, hours = defaultdict(int), defaultdict(int)
    for day in dates:
        for hour in set(clock[day]):
            days[(day.isoweekday(), hour)] += 1
        for hour in clock[day]:
            hours[(day.isoweekday(), hour)] += 1
    return days, hours


def site_profile(site, daily, observed_dates, clock, arrivals, occupied, anchors):
    dates = {row["start_date"] for row in daily}
    arrival_days, _ = exposure(dates, clock)
    occupancy_days, occupancy_hours = exposure(observed_dates, clock)
    patterns = []
    for day in range(1, 8):
        for hour in range(24):
            key = (day, hour)
            count = arrivals.get(key, 0)
            seconds, peak = occupied.get(key, (0, 0))
            arrival_n = arrival_days[key]
            occupancy_n, real_hours = occupancy_days[key], occupancy_hours[key]
            patterns.append(HourPattern(
                day, hour, count, arrival_n, count / arrival_n if arrival_n else None,
                occupancy_n, real_hours, seconds, seconds / (3600 * real_hours) if real_hours else None,
                peak if real_hours else None,
                "unranked" if min(arrival_n, occupancy_n) >= MIN_PROFILE_DAYS else "insufficient_coverage",
            ))
    sessions = sum(row["sessions"] for row in daily)
    energy = sum((row["total_energy_kwh"] for row in daily), Decimal(0))
    port_seconds = sum(row.occupied_port_seconds for row in patterns)
    if (not anchors or sessions != site["sessions"] or sessions != sum(row.arrivals for row in patterns)
            or energy != site["total_energy_kwh"] or port_seconds != site["occupied_port_seconds"]):
        raise ValueError("Site export failed reconciliation against the published Phase 9A totals")
    connection_count, connection_avg = duration_summary(daily, "valid_connection_count", "connection_total_seconds")
    charging_count, charging_avg = duration_summary(daily, "valid_charging_count", "charging_total_seconds")
    clock_hours_count = sum(occupancy_hours.values())
    summary = HistoricalSummary(
        min(dates).isoformat(), max(dates).isoformat(), site["observed_devices"], site["observed_ports"],
        sessions, float(energy), float(energy / sessions), len(dates), connection_count, connection_avg,
        charging_count, charging_avg, len(observed_dates), clock_hours_count, port_seconds,
        port_seconds / (3600 * clock_hours_count) if clock_hours_count else None,
        max((peak for _, peak in occupied.values()), default=None),
    )
    return HistoricalSite(site["site_id"], anchors, summary, activity_ranks(tuple(patterns)))


def read_sites(spark):
    def read(name):
        return spark.read.parquet("hdfs://" + output_path(PUBLISHED, name))

    directory = read("station_directory/stations").where("site_id IS NOT NULL AND geo_eligible")
    members = F.broadcast(directory.select("station_id", "site_id"))
    published = read("geospatial/sites").select("site_id", "sessions", "total_energy_kwh",
        "observed_devices", "observed_ports", "occupied_port_seconds").orderBy("site_id").collect()
    anchors = defaultdict(list)
    for row in directory.select("site_id", "station_name", "address", "city", "state", "country",
                                "longitude", "latitude", "connector_types").distinct().orderBy(
                                "site_id", "station_name", "address", "city", "state", "country",
                                "longitude", "latitude", "connector_types").collect():
        anchors[row.site_id].append(HistoricalAnchor(
            row.station_name, row.address, row.city, row.state, row.country,
            float(row.longitude), float(row.latitude), tuple(row.connector_types),
        ))
    daily = defaultdict(list)
    additive = ("sessions", "total_energy_kwh", "valid_connection_count", "connection_total_seconds",
                "valid_charging_count", "charging_total_seconds")
    facts = read("station_comparison/daily_port_technology").join(members, "station_id").groupBy(
        "site_id", "start_date").agg(*(F.sum(field).alias(field) for field in additive))
    for row in facts.collect():
        daily[row.site_id].append(row.asDict())
    arrivals = defaultdict(dict)
    for row in read("historical_profiles/activity").where("scope = 'station' AND season = 'all'").join(
            members, "station_id").groupBy("site_id", "weekday", "hour").sum("arrivals").collect():
        arrivals[row.site_id][(row.weekday, row.hour)] = row["sum(arrivals)"]

    # Recompute simultaneous site occupancy from the validated device segments.
    # Individual device peaks can occur at different instants.
    segments = read("occupancy/segments").where("scope = 'station' AND occupied_ports > 0").join(
        members, "station_id").select("site_id", "start_epoch", "end_epoch", "occupied_ports")
    starts = segments.select("site_id", F.col("start_epoch").alias("epoch"), F.col("occupied_ports").alias("delta"))
    ends = segments.select("site_id", F.col("end_epoch").alias("epoch"), (-F.col("occupied_ports")).alias("delta"))
    events = starts.unionByName(ends).groupBy("site_id", "epoch").agg(F.sum("delta").alias("delta")).where("delta <> 0")
    ordered = Window.partitionBy("site_id").orderBy("epoch")
    result = events.select(
        F.col("site_id").alias("station_id"), F.lit("station").alias("scope"),
        F.col("epoch").alias("start_epoch"), F.lead("epoch").over(ordered).alias("end_epoch"),
        F.sum("delta").over(ordered.rowsBetween(Window.unboundedPreceding, 0)).alias("occupied_ports"),
    ).where("occupied_ports > 0 AND end_epoch IS NOT NULL")
    site_hours = hourly(result).persist()
    dates, occupied = defaultdict(set), defaultdict(dict)
    try:
        for row in site_hours.select("station_id", "local_date").distinct().collect():
            dates[row.station_id].add(row.local_date)
        for row in site_hours.withColumn("weekday", F.weekday("local_date") + 1).groupBy(
                "station_id", "weekday", "local_hour").agg(
                    F.sum("occupied_port_seconds").alias("seconds"),
                    F.max("peak_occupied_ports").alias("peak")).collect():
            occupied[row.station_id][(row.weekday, row.local_hour)] = (row.seconds, row.peak)
    finally:
        site_hours.unpersist()
    clock = {row.local_date: row.hours for row in clock_hours(
        spark, *clock_boundaries(spark, FIRST, LAST)).groupBy("local_date").agg(
            F.collect_list("local_hour").alias("hours")).collect()}
    if (FIRST, LAST) != (date.fromisoformat(ARCHIVE_START), date.fromisoformat(ARCHIVE_END)):
        raise ValueError("Unexpected archive coverage")
    return tuple(site_profile(site, daily[site.site_id], dates[site.site_id], clock, arrivals[site.site_id],
                              occupied[site.site_id], tuple(anchors[site.site_id])) for site in published)


def main():
    spark = spark_session("ChargeIQ Phase 9B.3 historical transport export")
    spark.sparkContext.setLogLevel("ERROR")
    temporary = None
    try:
        sites = read_sites(spark)
        payload = {"version": CATALOG_VERSION, "archive_start": ARCHIVE_START, "archive_end": ARCHIVE_END,
                   "timezone": TIME_ZONE, "sites": [asdict(site) for site in sites]}
        DESTINATION.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=DESTINATION.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(payload, handle, separators=(",", ":"), allow_nan=False)
            handle.write("\n")
        if HistoricalCatalog.load(temporary).sites != sites:
            raise ValueError("Historical export read-back did not match the validated snapshot")
        temporary.replace(DESTINATION)
        print(f"Exported {len(sites)} Phase 9A sites, {sum(site.summary.sessions for site in sites)} sessions, "
              f"{DESTINATION.stat().st_size} bytes")
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
        spark.stop()


if __name__ == "__main__":
    main()
