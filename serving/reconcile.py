"""Independent comparisons against the prior validated local reports."""

from csv import DictReader
from decimal import Decimal
from math import isclose
from pathlib import Path
from statistics import median

from .catalog import ROOT
from .snapshot import ServingError, parse_json


def require(condition, dataset):
    if not condition:
        raise ServingError("reconciliation_failed", "Serving data differs from its validated source.", dataset)


def compare_rows(rows, expected, keys, dataset):
    mapping = {tuple(str(row[key]) for key in keys): row for row in expected}
    require(len(rows) == len(mapping) == len(expected), dataset)
    for row in rows:
        reference = mapping.get(tuple(str(row[key]) for key in keys))
        require(reference is not None, dataset)
        for field, value in row.items():
            source = reference[field]
            if value is None:
                agrees = source in (None, "")
            elif type(value) is float:
                agrees = source not in (None, "") and isclose(value, float(source), rel_tol=1e-12, abs_tol=1e-12)
            elif type(value) is Decimal:
                agrees = source not in (None, "") and value == Decimal(str(source))
            else:
                agrees = str(value) == str(source)
            require(agrees, dataset)


def reconcile(service, sources=ROOT / "outputs"):
    sources = Path(sources)

    def report(name):
        return parse_json(sources / name, 32 * 1024 * 1024)

    def csv_rows(name):
        with (sources / name).open(encoding="utf-8-sig", newline="") as handle:
            return list(DictReader(handle))

    def aggregate(dataset, statement):
        with service._lock:
            conn, path = service._table(dataset)
            return conn.execute(statement, [path]).fetchone()

    previous = report("hive_report.json")
    mapreduce = report("mapreduce_report.json")["validation"]
    advanced = report("advanced_analytics_report.json")
    forecast = report("forecasting_report.json")
    overview, = service.query("overview", limit=1).rows
    sessions, energy = overview["sessions"], overview["total_energy_kwh"]
    for reference in (previous["overall_results"], mapreduce, forecast["data"]):
        count = next(reference[key] for key in ("sessions", "input_sessions") if key in reference)
        kwh = next(reference[key] for key in ("total_energy_kwh", "phase4_energy_kwh", "energy_kwh") if key in reference)
        require((sessions, energy) == (count, Decimal(kwh)), "overview")
    require(overview["distinct_station_ids"] == previous["overall_results"]["distinct_station_ids"]
            and overview["distinct_ports"] == previous["overall_results"]["distinct_ports"], "overview")
    daily = aggregate("daily_demand", "SELECT count(*), sum(sessions), sum(total_energy_kwh) FROM read_parquet(?)")
    require(daily == (forecast["data"]["days"], sessions, energy), "daily_demand")
    stations = aggregate("stations",
                         "SELECT count(*), sum(sessions), sum(total_energy_kwh) FROM read_parquet(?)")
    require(stations == (overview["distinct_station_ids"], sessions, energy), "stations")
    sites = aggregate("sites", "SELECT count(*), sum(sessions), sum(total_energy_kwh) FROM read_parquet(?)")
    geo = advanced["geospatial"]
    require(sites == (geo["sites"], geo["located_sessions"], Decimal(geo["located_energy_kwh"])), "sites")
    hourly = aggregate("occupancy_hourly", "SELECT count(*), sum(occupied_port_seconds), max(peak_occupied_ports)"
                       " FROM read_parquet(?) WHERE scope = 'network'")
    require(hourly[1:] == (advanced["validation"]["reconciled_port_seconds"],
                           advanced["occupancy"]["network_peak"]["occupied_ports"]), "occupancy_hourly")
    require(len(service.history().sites) == sites[0], "transport_history")

    metrics = service.query("forecast_metrics", limit=50).rows
    compare_rows(metrics, csv_rows("forecast_model_comparison.csv"),
                 ("prediction_target", "model", "evaluation"), "forecast_metrics")
    cutoff = service.query("forecast_cutoff", limit=10).rows
    compare_rows(cutoff, forecast["historical_cutoff"], ("prediction_target",), "forecast_cutoff")
    forecasts = aggregate("forecast_predictions", "SELECT count(*), count(DISTINCT target_date),"
                          " count(*) FILTER (WHERE recommended) FROM read_parquet(?)")
    require(forecasts[0] == forecast["outputs"]["test_predictions"]["rows"]
            and forecasts[1:] == (366, 732), "forecast_predictions")

    env = service.query("sustainability", limit=10).rows
    compare_rows(env, [previous["additional_results"]["environmental_estimates"]], ("sessions",), "sustainability")
    revenue = service.query("revenue", limit=50).rows
    reference = previous["additional_results"]["revenue_by_currency_status"]
    compare_rows(revenue, reference, ("currency_status", "currency"), "revenue")

    trials = service.query("benchmark_trials", limit=100).rows
    compare_rows(trials, csv_rows("benchmark_results.csv"), ("engine", "dataset_size", "trial"), "benchmark_trials")
    stats = service.query("benchmark_summary", limit=40).rows
    statistics = report("benchmark_report.json")["statistics"]
    expected_stats = [{"engine": engine, "dataset_size": size, **values}
                      for engine, sizes in statistics.items() for size, values in sizes.items()]
    compare_rows(stats, expected_stats, ("engine", "dataset_size"), "benchmark_summary")
    for row in stats:
        records = [trial for trial in trials if trial["engine"] == row["engine"]
                   and trial["dataset_size"] == row["dataset_size"] and not trial["warmup"]
                   and trial["status"] == "verified"]
        require(len(records) == row["measured_trials"]
                and isclose(median(trial["wall_seconds"] for trial in records), row["median_seconds"]),
                "benchmark_summary")

    quality = {row["metric"]: row["value"] for row in service.query("data_quality", limit=20).rows}
    preprocessed = report("preprocessing_report.json")["records"]
    require(quality["processed"] == sessions and quality["exact_duplicates_removed"] ==
            preprocessed["exact_duplicates_removed"] and quality["rejected"] == preprocessed["rejected"],
            "data_quality")

    return {
        "status": "reconciled", "content_id": service.snapshot.manifest["content_id"],
        "sessions": sessions, "total_energy_kwh": energy, "daily_rows": daily[0], "stations": stations[0],
        "sites": sites[0], "located_sessions": sites[1], "located_energy_kwh": sites[2],
        "network_occupied_port_seconds": hourly[1], "network_peak_occupied_ports": hourly[2],
        "forecast_metric_rows_compared": len(metrics), "holdout_forecast_rows": forecasts[0],
        "holdout_days": forecasts[1], "recommended_forecast_rows": forecasts[2], "cutoff_rows_compared": len(cutoff),
        "sustainability_rows_compared": len(env), "revenue_groups_compared": len(revenue),
        "benchmark_trials_compared": len(trials), "benchmark_summary_groups_compared": len(stats),
        "exact_duplicates_removed": quality["exact_duplicates_removed"], "rejected_sessions": quality["rejected"],
    }
