"""Prepare reproducible benchmark inputs or execute a Spark benchmark trial."""

import argparse
from pathlib import Path
import re
import sys

from pyspark import StorageLevel
from pyspark.sql import Window, functions as F

from station_streaming import add_totals, format_energy, parse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "spark"))
from optimization import station_workload
from phase7_io import BENCHMARK_ROOT, PARQUET, Hdfs, benchmark_path, spark_settings, write_json
from run_analytics import spark_session

SIZES = (50000, 100000, 259411)
FILE_COUNT = 4
SCHEMA = "station_id STRING, energy_kwh DECIMAL(24,12)"
INPUTS = BENCHMARK_ROOT + "/phase7_inputs"


def deterministic_order(frame):
    return frame.withColumn("sequence", F.row_number().over(Window.orderBy("session_id")))


def projected_subset(ordered, size):
    return ordered.where(F.col("sequence") <= size).select("station_id", "energy_kwh")


def fixed_decimal(column):
    return F.regexp_replace(F.format_number(column, 12), ",", "")


def read_csv(spark, path):
    return spark.read.schema(SCHEMA).option("mode", "FAILFAST").csv(path)


def prepare(spark, stage, report_path):
    hdfs = Hdfs(spark)
    hdfs.private(BENCHMARK_ROOT)
    source = spark.read.parquet(PARQUET).select("session_id", "station_id", "energy_kwh")
    invalid = (F.col("session_id").isNull() | F.col("station_id").isNull() | F.col("energy_kwh").isNull()
               | ~F.col("station_id").rlike("^[0-9a-f]{64}$") | (F.col("energy_kwh") < 0))
    counts = source.agg(F.count("*").alias("sessions"), F.countDistinct("session_id").alias("unique_ids"),
                        F.count(F.when(invalid, 1)).alias("invalid")).first()
    if counts.sessions != SIZES[-1] or counts.unique_ids != counts.sessions or counts.invalid:
        raise ValueError("Parquet source failed benchmark eligibility or unique-order checks.")
    ordered = deterministic_order(source).persist(StorageLevel.MEMORY_AND_DISK)
    try:
        ordered.count()
        manifest = {"spark_preparation_configuration": spark_settings(spark), "datasets": {}}
        for size in SIZES:
            print(f"Preparing and validating {size:,} benchmark rows.", flush=True)
            subset = projected_subset(ordered, size)
            path = benchmark_path(stage, "inputs", str(size))
            (subset.repartition(FILE_COUNT).select("station_id", fixed_decimal("energy_kwh").alias("energy_kwh"))
             .sortWithinPartitions("station_id", "energy_kwh").write.mode("errorifexists").csv(path))
            readback = read_csv(spark, path)
            wanted = sorted(tuple(row) for row in station_workload(subset).collect())
            actual = sorted(tuple(row) for row in station_workload(readback).collect())
            malformed = (spark.read.text(path + "/part-*.csv").where(
                ~F.col("value").rlike(r"^[0-9a-f]{64},[0-9]{1,12}\.[0-9]{12}$")).limit(1).count())
            # Compare every projected value with multiplicity, including identical station/energy pairs.
            if (actual != wanted or sum(row[1] for row in actual) != size or malformed
                    or subset.exceptAll(readback).limit(1).count()):
                raise ValueError(f"Benchmark CSV failed full record or grouped validation for {size} rows.")
            files = hdfs.files(path + "/part-*.csv")
            if len(files) != FILE_COUNT:
                raise ValueError("Benchmark input file count differs from the requested layout.")
            manifest["datasets"][str(size)] = {
                "sessions": size, "input_bytes": sum(file.getLen() for file in files),
                "input_files": len(files), "output_groups": len(actual),
                "total_energy_kwh": sum(row[2] for row in actual), "expected_groups": actual,
            }
        write_json(report_path, manifest)
    finally:
        ordered.unpersist(blocking=True)


def trial(spark, engine, size, stage, label):
    if size not in SIZES or not re.fullmatch(r"(?:rdd|dataframe)_[0-9]+_[0-9]+", label):
        raise ValueError("Invalid Spark benchmark trial.")
    source = f"{INPUTS}/{size}"
    output = benchmark_path(stage, "trials", label)
    if engine == "rdd":
        context = spark.sparkContext
        context.addPyFile(str(Path(__file__).with_name("station_streaming.py")))
        records = context.textFile(source + "/part-*.csv")
        results = records.map(parse).reduceByKey(add_totals, numPartitions=1)
        results.map(lambda row: f"{row[0]}\t{row[1][0]}\t{format_energy(row[1][1])}").saveAsTextFile(output)
    else:
        grouped = station_workload(read_csv(spark, source))
        (grouped.select("station_id", "sessions", fixed_decimal("total_energy_kwh").alias("total_energy_kwh"))
         .coalesce(1).write.mode("errorifexists").option("sep", "\t").csv(output))
    print(f"CHARGEIQ_SPARK_SETTINGS {spark_settings(spark)}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "rdd", "dataframe"))
    parser.add_argument("--stage", required=True)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--size", type=int)
    parser.add_argument("--label")
    args = parser.parse_args()
    spark = spark_session("ChargeIQ benchmark " + args.mode)
    spark.sparkContext.setLogLevel("ERROR")
    try:
        if args.mode == "prepare" and args.manifest:
            prepare(spark, args.stage, args.manifest)
        elif args.mode != "prepare" and args.size and args.label:
            trial(spark, args.mode, args.size, args.stage, args.label)
        else:
            parser.error("Provide a manifest for preparation or a size and label for a trial.")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
