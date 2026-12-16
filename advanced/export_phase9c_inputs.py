"""Read validated Phase 9A products into the compact Phase 9C serving snapshot."""

from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from pyspark.sql import functions as F

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "spark"), str(ROOT / "forecasting")]
from geospatial import DEFAULT_WEIGHTS
from run_advanced import FIRST, LAST, PUBLISHED, output_path
from run_analytics import spark_session

DESTINATION = ROOT / "outputs" / "phase9c_inputs.json"
TABLES = ("network_evolution/network_periods", "station_comparison/daily_port_technology",
          "occupancy/daily", "geospatial/coverage_grid", "expansion/grid_indicators")


def snapshot(spark):
    sources = {name: "hdfs://" + output_path(PUBLISHED, name) for name in TABLES}
    periods, duration, occupancy, grid, indicators = [spark.read.parquet(sources[name]) for name in TABLES]
    totals = duration.groupBy(F.year("start_date").alias("year")).agg(
        F.sum("sessions").alias("fact_sessions"), F.sum("total_energy_kwh").alias("fact_kwh"),
        F.sum("valid_connection_count").alias("valid_connection_count"),
        F.sum("connection_total_seconds").alias("connection_total_seconds"),
    )
    connected = occupancy.where("scope = 'network'").groupBy(F.year("local_date").alias("year")).agg(
        F.sum("occupied_port_seconds").alias("occupied_port_seconds"),
        F.count("*").alias("positive_occupancy_days"),
        F.max("peak_occupied_ports").alias("peak_occupied_ports"),
    )
    years = periods.where("period_grain = 'year'").select(
        F.year("period_start").alias("year"), "sessions", "total_energy_kwh",
        F.col("active_ports").alias("distinct_observed_ports"), "arrival_days",
    ).join(totals, "year", "left").join(connected, "year", "left").orderBy("year").collect()
    baselines = []
    for row in years:
        if row.sessions != row.fact_sessions or row.total_energy_kwh != row.fact_kwh:
            raise ValueError("Yearly historical baselines do not reconcile")
        year = row.year
        first = max(FIRST, date(year, 1, 1))
        last = min(LAST, date(year, 12, 31))
        data = row.asDict()
        del data["fact_sessions"], data["fact_kwh"]
        data.update(first_date=first.isoformat(), last_date=last.isoformat(),
                    calendar_days=(last - first).days + 1,
                    partial_year=first != date(year, 1, 1) or last != date(year, 12, 31))
        baselines.append(data)
    if [row["year"] for row in baselines] != list(range(FIRST.year, LAST.year + 1)):
        raise ValueError("Missing annual archive evidence")

    candidates = grid.select(
        "cell_id", "grid_row", "grid_col", "latitude", "longitude", "grid_m", "nearby_sites",
        "nearby_sessions", "nearby_energy_kwh", "nearby_occupied_port_seconds", "nearest_site_m",
        "search_radius_m",
    ).join(indicators, "cell_id", "left").orderBy("cell_id").collect()
    if not candidates or len({row.cell_id for row in candidates}) != len(candidates):
        raise ValueError("Missing or duplicate archived grid cells")
    if any(row.evidence_status is None for row in candidates):
        raise ValueError("A grid cell has no published indicator row")
    return {"version": 1, "archive_start": FIRST.isoformat(), "archive_end": LAST.isoformat(),
            "timezone": "America/Los_Angeles", "sources": sources, "default_weights": DEFAULT_WEIGHTS,
            "baselines": baselines, "candidates": [row.asDict() for row in candidates]}


def encode_decimal(value):
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError("Unexpected snapshot value")


def main():
    spark = spark_session("ChargeIQ Phase 9C decision-support input export")
    spark.sparkContext.setLogLevel("ERROR")
    temporary = None
    try:
        data = snapshot(spark)
        DESTINATION.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=DESTINATION.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, default=encode_decimal, allow_nan=False, separators=(",", ":"), sort_keys=True)
            handle.write("\n")
        with temporary.open(encoding="utf-8") as handle:
            readback = json.load(handle)
        if len(readback["candidates"]) != len(data["candidates"]) or len(readback["baselines"]) != len(data["baselines"]):
            raise ValueError("Unexpected snapshot read-back counts")
        temporary.replace(DESTINATION)
        print(f"Exported {len(data['candidates'])} archived grid cells and {len(data['baselines'])} annual baselines")
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
        spark.stop()


if __name__ == "__main__":
    main()
