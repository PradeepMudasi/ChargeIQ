"""Execute, reconcile, and publish Phase 7 Spark analytics."""

from pathlib import Path
import sys
from time import perf_counter

import pyspark
from pyspark import StorageLevel
from pyspark.sql import SparkSession

import dataframe_analytics
from optimization import run as optimize, timed_action
from phase7_io import CSV, PARQUET, RAW, ROOT, SPARK_OUTPUT, OUT, Hdfs, fingerprint, new_stage, output_path
from phase7_io import spark_settings, write_json
from phase7_validation import (
    MAPREDUCE_GROUPS, aggregate_rows, compare, conform, output_schema, reference, required_reconciliation,
)
from preprocessing import raw_integrity
import sql_analytics

MAPREDUCE_CODE = ROOT / "hadoop" / "mapreduce"
sys.path.insert(0, str(MAPREDUCE_CODE))
import rdd_analytics


def spark_session(name):
    return (SparkSession.builder.appName(name)
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.ansi.enabled", "true")
            .config("spark.sql.csv.parser.columnPruning.enabled", "false")
            .config("spark.sql.shuffle.partitions", "8")
            .getOrCreate())


def rdd_rollups(spark):
    context = spark.sparkContext
    for path in (Path(rdd_analytics.__file__), *(MAPREDUCE_CODE / file for file in
                  ("mapper.py", "reducer.py", "sessions_csv_schema.json"))):
        context.addPyFile(str(path))
    source = rdd_analytics.read_records(context, CSV + "/part-*.csv").persist(StorageLevel.MEMORY_AND_DISK)
    try:
        (rollups, graph) = timed_action(context, "rdd-transformations", lambda: rdd_analytics.aggregate(source, 4))
        if graph["jobs"]:
            raise ValueError("Building the RDD graph unexpectedly executed Spark jobs.")
        energy, duration = rollups
        counts, inspection = timed_action(
            context, "rdd-partition-inspection", lambda: source.mapPartitions(
                lambda rows: iter((sum(1 for _ in rows),))).collect(),
        )
        rows, actions = timed_action(
            context, "rdd-aggregate-actions", lambda: rdd_analytics.collect_rollups(energy, duration),
        )
        evidence = {"graph_construction": graph, "partition_inspection": inspection, "aggregate_actions": actions,
                    "input_partitions": source.getNumPartitions(), "records_by_partition": counts,
                    "input_sessions": sum(counts), "energy_shuffle_partitions": energy.getNumPartitions(),
                    "duration_shuffle_partitions": duration.getNumPartitions(),
                    "energy_lineage": energy.toDebugString().decode(), "duration_lineage": duration.toDebugString().decode()}
        datasets = {name: spark.createDataFrame(values, output_schema(name)) for name, values in rows.items()}
        return datasets, evidence
    finally:
        source.unpersist(blocking=True)


def publish_engine(spark, stage, name, datasets):
    grouped = {}
    publication = {}
    for dataset, frame in datasets.items():
        path = output_path(stage + "/results", name, dataset)
        conform(dataset, frame).coalesce(1).write.mode("errorifexists").parquet(path)
        readback = spark.read.parquet(path)
        schema = output_schema(dataset)
        if readback.schema != schema:
            raise ValueError(f"{name} {dataset} Parquet schema differed on read-back.")
        grouped[dataset] = aggregate_rows(readback)
        publication[dataset] = {"rows": len(grouped[dataset]), "schema": schema.simpleString(),
                                "path": output_path(SPARK_OUTPUT, name, dataset)}
    return grouped, publication


def run(spark, report):
    hdfs = Hdfs(spark)
    parent = "/chargeiq/analytics"
    hdfs.private("/chargeiq")
    hdfs.private(parent)
    lock = hdfs.path(parent + "/.phase7-lock")
    hdfs.fs.create(lock, False).close()
    stage = new_stage(parent)
    backup = stage + "/previous"
    before = None
    published = False

    def input_integrity():
        return {"catalog": fingerprint(hdfs.checksums), "raw": raw_integrity(spark, hdfs.fs, hdfs.path(RAW))}

    try:
        before = input_integrity()
        report["input_integrity"] = {
            "checksum_method": "Spark Hadoop client FileSystem.getFileChecksum and raw content SHA-256",
            "raw_hdfs_checksum": next(hdfs.checksums(RAW)),
            "before": before,
        }
        hdfs.mkdir(stage)
        parquet = spark.read.parquet(PARQUET)
        report["configuration"] = {**spark_settings(spark), "python_version": sys.version.split()[0],
                                   "pyspark_version": pyspark.__version__}
        rdd, report["rdd_execution"] = rdd_rollups(spark)
        datasets = {"rdd": rdd, "dataframe": dataframe_analytics.analytics(parquet),
                    "sql": sql_analytics.analytics(parquet)}
        outputs = {}
        report["outputs"] = {}
        for engine, frames in datasets.items():
            print(f"Writing and reading back {len(frames)} {engine} analytical datasets.", flush=True)
            outputs[engine], report["outputs"][engine] = publish_engine(spark, stage, engine, frames)

        comparisons = {}
        for name, rows in outputs["dataframe"].items():
            hive = reference(name, hdfs.lines(f"/chargeiq/analytics/hive/{name}/[0-9]*"))
            comparisons[name] = {"dataframe_vs_hive": compare(name, rows, hive, "DataFrame vs Hive")}
            mr = (reference(name, hdfs.lines(f"/chargeiq/analytics/mapreduce/{name}/part-*"), True)
                  if name in MAPREDUCE_GROUPS else None)
            for engine, groups in outputs.items():
                if name not in groups:
                    continue
                if engine != "dataframe":
                    comparisons[name][f"{engine}_vs_dataframe"] = compare(
                        name, groups[name], rows, f"{engine} vs DataFrame")
                    comparisons[name][f"{engine}_vs_hive"] = compare(
                        name, groups[name], hive, f"{engine} vs Hive")
                if mr is not None:
                    comparisons[name][f"{engine}_vs_mapreduce"] = compare(
                        name, groups[name], mr, f"{engine} vs MapReduce")
        report["comparisons"] = comparisons
        report["reconciliation"] = {engine: required_reconciliation(groups) for engine, groups in outputs.items()}
        if report["rdd_execution"]["input_sessions"] != report["reconciliation"]["rdd"]["sessions"]:
            raise ValueError("RDD partition inspection count disagreed with its analytical rollups.")
        data = outputs["dataframe"]
        report["results"] = {
            "overall": data["overall"][0], "yearly_trends": sorted(data["yearly_trends"], key=lambda row: row["year"]),
            "weekday_weekend": sorted(data["weekpart_comparison"], key=lambda row: row["day_type"]),
            "technology": data["technology"], "hourly_patterns": sorted(data["hourly_patterns"],
                                                                        key=lambda row: row["start_hour"]),
            "calendar_days": len(data["daily_moving_average"]),
            "calendar_days_without_observations": sum(row["sessions"] is None for row in data["daily_moving_average"]),
            "duration_totals_seconds": {metric: sum(row[f"{metric}_total_seconds"] for row in data["station_duration"])
                                        for metric in ("connection", "charging", "idle")},
        }
        print("All overlapping Spark, Hive and MapReduce groups matched. Running optimization experiments.", flush=True)
        report["optimization"] = optimize(spark, hdfs, parquet, data["station_energy"])
        after = input_integrity()
        report["input_integrity"].update(after=after, unchanged=before == after)
        if before != after:
            raise ValueError("Protected HDFS data changed during Spark analytics.")
        hdfs.publish(stage + "/results", SPARK_OUTPUT, backup)
        published = True
        report["status"] = "verified_and_published"
    finally:
        try:
            if before is not None and "after" not in report["input_integrity"]:
                after = input_integrity()
                report["input_integrity"].update(after=after, unchanged=before == after)
        finally:
            if published or not hdfs.fs.exists(hdfs.path(backup)):
                hdfs.fs.delete(hdfs.path(stage), True)
            hdfs.fs.delete(lock, False)


def write_reports(report):
    OUT.mkdir(exist_ok=True)
    write_json(OUT / "spark_analytics_report.json", report)
    lines = ["ChargeIQ Phase 7 Spark analytics", "", f"Status {report['status']}",
             f"Elapsed seconds {report['elapsed_seconds']:.3f}"]
    for title in ("configuration", "results", "reconciliation", "comparisons", "input_integrity"):
        if title in report:
            lines.extend(("", title.replace("_", " ").capitalize()))
            for key, value in report[title].items():
                label = key.replace("_", " ")
                if isinstance(value, list):
                    lines.append(label)
                    lines.extend("  " + ", ".join(f"{field}={item}" for field, item in row.items()) for row in value)
                else:
                    lines.append(f"{label} = {value}")
    for engine, datasets in report.get("outputs", {}).items():
        lines.extend(("", f"{engine} publication"))
        lines.extend(f"{value['rows']:>5}  {value['path']}  {value['schema']}" for value in datasets.values())
    if "rdd_execution" in report:
        rdd = report["rdd_execution"]
        lines.extend(("", f"RDD partition records {rdd['records_by_partition']}",
                      f"RDD graph {rdd['graph_construction']}", f"RDD actions {rdd['aggregate_actions']}"))
    for name, fields in report.get("optimization", {}).items():
        lines.extend(("", name.replace("_", " ").capitalize()))
        series = fields.get("queries", fields)
        lines.extend(f"{label} median seconds {values['median_seconds']:.3f}"
                     for label, values in series.items() if isinstance(values, dict) and "median_seconds" in values)
        if "setup" in fields:
            lines.append(f"Cache setup seconds {fields['setup']['seconds']:.3f}")
    if "error" in report:
        lines.append(report["error"])
    lines.extend(("", "The JSON report includes actual Spark plans, job IDs, stage task counts, and checksums.",
                  "Reproduce with spark/run_analytics.ps1. See docs/spark_analytics.md."))
    (OUT / "spark_analytics_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    started = perf_counter()
    report = {
        "status": "failed",
        "limitations": [
            "One Windows host served Spark and HDFS. Reused-session experiments can benefit from warm JVM, OS and HDFS state.",
            "Arrival rollups assign the whole session's energy to its start bucket.",
            "Hive's raw-profile station-name count has no overlap with the processed Spark schema.",
        ],
    }
    spark = spark_session("ChargeIQ Spark analytics")
    spark.sparkContext.setLogLevel("ERROR")
    try:
        run(spark, report)
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        spark.stop()
        report["elapsed_seconds"] = perf_counter() - started
        write_reports(report)


if __name__ == "__main__":
    main()
