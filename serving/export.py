"""One-time, read-only export of verified upstream publications into a local generation."""

import argparse
import csv
from dataclasses import asdict, fields
from datetime import date
from decimal import Decimal
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from decision_support.model import Baseline
from decision_support.ranking import COMPONENTS
from transport.history import HistoricalCatalog

from serving.catalog import ARCHIVE, CANDIDATE_KEYS, DEFAULT_ROOT, DOCUMENTS, DOCUMENT_SCHEMAS, ROOT, TABLES
from serving.snapshot import canonical, digest, expected, metadata, parse_json, publish

SPARK_TYPES = {"VARCHAR": "STRING", "VARCHAR[]": "ARRAY<STRING>", "BIGINT": "BIGINT", "DOUBLE": "DOUBLE",
               "DATE": "DATE", "DECIMAL(34,12)": "DECIMAL(34,12)", "BOOLEAN": "BOOLEAN"}
QUALITY_KEYS = ("input", "exact_duplicates_removed", "after_deduplication", "processed", "rejected",
                "retained_with_quality_issues", "retained_with_issues_other_than_event_id_reuse")


def report(name):
    return parse_json(ROOT / "outputs" / name, 32 * 1024 * 1024)


def project(row, names):
    return {key: row[key] for key in names}


def parse_field(value, kind):
    if value is None or value == "":
        return None
    if kind == "BOOLEAN":
        if value in (True, "True"):
            return True
        if value in (False, "False"):
            return False
        raise ValueError("Invalid boolean in validated source")
    return {"BIGINT": int, "DOUBLE": float, "DECIMAL(34,12)": Decimal,
            "DATE": date.fromisoformat, "VARCHAR": str}[kind](value)


def local_rows():
    verified_hive = report("hive_report.json")["additional_results"]
    benchmarks = report("benchmark_report.json")["statistics"]
    counts = report("preprocessing_report.json")["records"]
    quality = report("data_quality_report.json")["dataset"]
    with (ROOT / "outputs" / "benchmark_results.csv").open(encoding="utf-8-sig", newline="") as handle:
        trials = list(csv.DictReader(handle))
    return {
        "sustainability": [verified_hive["environmental_estimates"]],
        "revenue": verified_hive["revenue_by_currency_status"],
        "benchmark_trials": trials,
        "benchmark_summary": [{"engine": engine, "dataset_size": size, **values}
                              for engine, sizes in benchmarks.items() for size, values in sizes.items()],
        "data_quality": [{"metric": key, "value": counts[key]} for key in QUALITY_KEYS]
                        + [{"metric": "wrong_width_records", "value": quality["wrong_width_records"]}],
    }


def document(dataset):
    source = ROOT / DOCUMENTS[dataset][2]
    if dataset == "transport_history":
        history = HistoricalCatalog.load(source)
        manifest_fields = project(parse_json(source, 4 * 1024 * 1024), DOCUMENT_SCHEMAS[dataset])
        manifest_fields["sites"] = [asdict(site) for site in history.sites]
        return manifest_fields
    stored = project(parse_json(source, 4 * 1024 * 1024), DOCUMENT_SCHEMAS[dataset])
    stored["candidates"] = [project(row, CANDIDATE_KEYS) for row in stored["candidates"]]
    stored["baselines"] = [project(row, (field.name for field in fields(Baseline))) for row in stored["baselines"]]
    stored["default_weights"] = project(stored["default_weights"], COMPONENTS)
    return stored


def coverage(dataset, summary=None):
    if summary is not None and summary["start"] is not None:
        return {"start": str(summary["start"]), "end": str(summary["end"]), "basis": "dataset_calendar_labels"}
    if dataset == "forecast_metrics":
        return {"start": "2018-01-01", "end": "2020-12-31", "basis": "validation_and_holdout_targets"}
    if dataset.startswith("benchmark"):
        return {"start": None, "end": None, "basis": "benchmark_trials_without_calendar_dates"}
    return {"start": ARCHIVE[0], "end": ARCHIVE[1], "basis": "source_archive"}


def canonical_parquet(writer, source, target, keys):
    # Spark part metadata includes per-run writer identifiers.
    order = ", ".join(f'"{name}" NULLS LAST' for name in keys)
    (writer.read_parquet(source.as_posix(), hive_partitioning=False).order(order)
     .write_parquet(target.as_posix(), compression="zstd", row_group_size=65536))


def materialize(spark, root):
    import duckdb
    from pyspark.sql import functions as F

    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    local = local_rows()
    records = {}
    options = {"threads": "1", "autoload_known_extensions": "false", "autoinstall_known_extensions": "false"}
    with TemporaryDirectory(prefix=".phase10a-", dir=root) as temporary, duckdb.connect(
            ":memory:", config=options) as writer:
        scratch = Path(temporary)
        stage = scratch / "generation"
        stage.mkdir()
        for dataset, spec in TABLES.items():
            if dataset in local:
                schema = ", ".join(f"{name} {SPARK_TYPES[kind]}" for name, kind in spec.schema)
                values = [tuple(parse_field(row[name], kind) for name, kind in spec.schema) for row in local[dataset]]
                frame = spark.createDataFrame(values, schema)
            else:
                source = spark.read.parquet(spec.source)
                frame = source.select(*(F.col(name).cast(SPARK_TYPES[kind]).alias(name) for name, kind in spec.schema))
            staged = scratch / dataset
            (frame.coalesce(1).write.mode("errorifexists")
             .option("compression", "snappy").parquet(staged.as_uri()))
            target = stage / expected(dataset)["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            part, = staged.glob("part-*.parquet")
            canonical_parquet(writer, part, target, spec.key)
            measures = ["count(*)"]
            if spec.date_column:
                measures.extend((f'min("{spec.date_column}")', f'max("{spec.date_column}")'))
            rows, *dates = writer.execute(f"SELECT {', '.join(measures)} FROM read_parquet(?)",
                                          [target.as_posix()]).fetchone()
            records[dataset] = metadata(stage, dataset, rows,
                                        coverage(dataset, dict(zip(("start", "end"), dates)) if dates else None))
            if dataset in local:
                paths = (entry.split("#")[0] for entry in spec.source.split(";"))
                records[dataset]["source_checksums"] = {name: digest(ROOT / name) for name in paths}
        for dataset, (_, _, source, row_key) in DOCUMENTS.items():
            data = document(dataset)
            target = stage / expected(dataset)["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(canonical(data))
            records[dataset] = metadata(stage, dataset, len(data[row_key]), coverage(dataset))
            records[dataset]["source_checksums"] = {source: digest(ROOT / source)}
        return publish(root, stage, records)


def main():
    from pyspark.sql import SparkSession

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    spark = (SparkSession.builder.appName("ChargeIQ Phase 10A serving export")
             .config("spark.sql.session.timeZone", "UTC")
             .config("spark.sql.ansi.enabled", "true").config("spark.sql.shuffle.partitions", "4").getOrCreate())
    spark.sparkContext.setLogLevel("ERROR")
    try:
        manifest = materialize(spark, args.root)
        print(f"Published {len(manifest['datasets'])} datasets, "
              f"{sum(r['bytes'] for r in manifest['datasets'].values())} payload bytes")
        print(f"Content ID {manifest['content_id']}")
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
