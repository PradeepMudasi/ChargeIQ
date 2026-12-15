"""Measure equivalent queries and capture Spark job and physical-plan evidence."""

from statistics import median
from time import perf_counter
from uuid import uuid4

from pyspark import StorageLevel
from pyspark.sql import functions as F

from phase7_io import CSV, PARQUET
from preprocessing import CSV_OPTIONS, FEATURES, FLAGS


def job_evidence(context, group):
    tracker = context.statusTracker()
    jobs = sorted(tracker.getJobIdsForGroup(group))
    stages = {}
    for job_id in jobs:
        job = tracker.getJobInfo(job_id)
        for stage_id in job.stageIds if job else ():
            stage = tracker.getStageInfo(stage_id)
            if stage:
                stages[stage_id] = {"stage": stage_id, "planned_tasks": stage.numTasks,
                                    "completed_tasks": stage.numCompletedTasks, "failed_tasks": stage.numFailedTasks}
    return {"jobs": jobs, "stages": [stages[index] for index in sorted(stages)]}


def timed_action(context, label, action):
    group = f"{label}-{uuid4().hex}"
    context.setJobGroup(group, label)
    started = perf_counter()
    try:
        result = action()
        seconds = perf_counter() - started
        return result, {"seconds": seconds, **job_evidence(context, group)}
    finally:
        for key in ("spark.jobGroup.id", "spark.job.description", "spark.job.interruptOnCancel"):
            context.setLocalProperty(key, None)


def station_workload(frame):
    return frame.groupBy("station_id").agg(
        F.count("*").alias("sessions"), F.sum("energy_kwh").alias("total_energy_kwh"),
    )


def plan(frame):
    return frame._jdf.queryExecution().executedPlan().toString()


def measure_query(context, label, query, expected):
    def checked():
        rows = {row.station_id: (row.sessions, row.total_energy_kwh) for row in query.collect()}
        if rows != expected:
            raise ValueError(f"Optimization workload {label} failed grouped validation.")
        return len(rows)

    _, timing = timed_action(context, label, checked)
    return timing


def measure_series(context, label, source, expected, count=3):
    trials = []
    query = None
    for _ in range(count):
        # Distinct QueryExecution instances prevent repeat collect() from reusing a completed shuffle.
        query = station_workload(source)
        trials.append(measure_query(context, label, query, expected))
    return {"trials": trials, "median_seconds": median(t["seconds"] for t in trials),
            "physical_plan": plan(query)}


def run(spark, hdfs, parquet, station_rows):
    context = spark.sparkContext
    expected = {row["station_id"]: (row["sessions"], row["total_energy_kwh"]) for row in station_rows}
    fields = ("station_id", "energy_kwh")
    source = parquet.select(*fields)
    # Use the positional Phase 4 schema, since partition discovery appends year and month in Parquet.
    csv_source = spark.read.schema(parquet.select(*FEATURES, *FLAGS).schema).options(
        **CSV_OPTIONS, mode="FAILFAST").csv(CSV + "/part-*.csv").select(*fields)
    results = {"format_comparison": {}}
    format_sources = {"csv": csv_source, "parquet": source}
    format_trials = {name: [] for name in format_sources}
    format_plans = {}
    for order in (("csv", "parquet"), ("parquet", "csv"), ("csv", "parquet")):
        for name in order:
            query = station_workload(format_sources[name])
            format_trials[name].append(measure_query(context, name, query, expected))
            format_plans[name] = plan(query)
    for name, pattern in (("csv", CSV + "/part-*.csv"), ("parquet", PARQUET + "/year=*/month=*/part-*.parquet")):
        files = hdfs.files(pattern)
        results["format_comparison"][name] = {
            "files": len(files), "logical_bytes": sum(file.getLen() for file in files),
            "trials": format_trials[name], "median_seconds": median(t["seconds"] for t in format_trials[name]),
            "physical_plan": format_plans[name],
        }
    uncached = measure_series(context, "uncached", source, expected)
    source.persist(StorageLevel.MEMORY_AND_DISK)
    try:
        sessions, setup = timed_action(context, "cache-materialization", source.count)
        if sessions != sum(count for count, _ in expected.values()):
            raise ValueError("Spark cache setup did not materialize the complete projection.")
        cached = measure_series(context, "cached", source, expected)
        if "InMemoryTableScan" not in cached["physical_plan"]:
            raise ValueError("Cached query did not use the materialized Spark projection.")
    finally:
        source.unpersist(blocking=True)
    results["cache_comparison"] = {
        "setup": setup, "materialized_sessions": sessions,
        "uncached": uncached, "cached": cached,
    }

    year, month = 2020, 12
    scans = {
        "partition_columns": parquet.where((F.col("year") == year) & (F.col("month") == month)),
        "date_expression": parquet.where((F.year("start_date") == year) & (F.month("start_date") == month)),
    }
    expected_month = {row.station_id: (row.sessions, row.total_energy_kwh)
                      for row in station_workload(scans["date_expression"]).collect()}
    if not expected_month:
        raise ValueError("Spark partition probe returned no December 2020 data.")
    timings = {name: measure_series(context, name, scan, expected_month) for name, scan in scans.items()}
    if ("PartitionFilters: []" in timings["partition_columns"]["physical_plan"]
            or "PartitionFilters: []" not in timings["date_expression"]["physical_plan"]):
        raise ValueError("Spark physical plans did not distinguish the two partition-pruning queries.")
    results["partition_pruning"] = {
        "month": "2020-12", "matching_sessions": sum(count for count, _ in expected_month.values()),
        "matching_energy_kwh": sum(energy for _, energy in expected_month.values()),
        "source_partition_files": len(hdfs.files(PARQUET + "/year=*/month=*/part-*.parquet")),
        "matching_partition_files": len(hdfs.files(PARQUET + "/year=2020/month=12/part-*.parquet")),
        "queries": timings,
    }
    return results
