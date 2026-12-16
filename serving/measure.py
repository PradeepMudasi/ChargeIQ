"""Representative serving latency and process-memory measurements."""

from math import ceil
from statistics import median
from time import perf_counter_ns

from .engine import AnalyticalService
from .snapshot import ServingError


def stats(values):
    ordered = sorted(values)
    return {"samples": len(ordered), "median_ms": median(ordered) / 1e6,
            "p95_ms": ordered[ceil(.95 * len(ordered)) - 1] / 1e6}


def measure(root, *, cold_runs=5, warm_runs=25):
    if any(type(runs) is not int or not 1 <= runs <= 100 for runs in (cold_runs, warm_runs)):
        raise ServingError("invalid_query", "Measurement sample counts must be integers from 1 to 100.")
    try:
        import psutil
    except ImportError:
        process = None
    else:
        process = psutil.Process()

    def memory():
        if process is None:
            return {"rss_bytes": None, "process_peak_rss_bytes": None}
        info = process.memory_info()
        return {"rss_bytes": info.rss, "process_peak_rss_bytes": getattr(info, "peak_wset", None)}

    def elapsed(call):
        started = perf_counter_ns()
        call()
        return perf_counter_ns() - started

    before = memory()
    workloads = {
        "overview": lambda service: service.query("overview", limit=1),
        "one_month_demand": lambda service: service.query("daily_demand", date_from="2019-10-01",
                                                         date_to="2019-10-31", limit=31),
        "one_week_network_occupancy": lambda service: service.query(
            "occupancy_hourly", filters={"scope": "network"}, date_from="2019-10-01", date_to="2019-10-07", limit=168),
        "forecast_scorecard": lambda service: service.query("forecast_metrics", filters={"evaluation": "test"}, limit=30),
        "ranked_candidates": lambda service: service.rankings(limit=20),
    }
    results = {}
    for name, query in workloads.items():
        def cold_call():
            with AnalyticalService(root) as service:
                query(service)
        cold = [elapsed(cold_call) for _ in range(cold_runs)]
        with AnalyticalService(root) as service:
            query(service)
            warm = [elapsed(lambda: query(service)) for _ in range(warm_runs)]
        results[name] = {"fresh_service": stats(cold), "reused_service": stats(warm)}
    return {"workloads": results, "memory_before": before, "memory_after": memory(),
            "memory_source": "psutil process working set" if process else "unavailable",
            "cold_definition": "New serving instance and connection, including manifest and dataset validation.",
            "warm_definition": "Same serving instance after one unmeasured query. OS caches were not flushed."}
