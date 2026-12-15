"""Run chronological Phase 8 training, evaluation, validation and HDFS publication."""

import csv
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import perf_counter
from uuid import uuid4

from pyspark import StorageLevel
from pyspark.sql import functions as F

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "spark"))
from phase7_io import BENCHMARK_ROOT, OUT, PARQUET, RAW, SPARK_OUTPUT, Hdfs, fingerprint, spark_settings, write_json
from preprocessing import raw_integrity
from run_analytics import spark_session

from availability import audit_availability, available_labels, daily_availability, origin_history, session_revisions
from baselines import BASELINES, baseline_predictions
from data_preparation import LAST, TARGETS, calendar_daily, chronological_sets, expanding_folds, observed_daily
from evaluation import cases, exploratory, monthly_errors, prediction_rows, score
from features import FEATURES, LAGS, WINDOWS, build_features
from forecast_generation import historical_cutoff
from model_training import GRIDS, fit_model, predict, save_and_verify

FORECASTS = "/chargeiq/forecasts"
PUBLISHED = FORECASTS + "/phase8"
DATASETS = ("features", "validation_predictions", "test_predictions", "metrics", "historical_cutoff")
METHODS = (*BASELINES, *GRIDS)
SELECTION_ORIGIN = date(2020, 1, 1)
PREDICTION_SCHEMA = (
    "target_date DATE, forecast_origin DATE, prediction_target STRING, model STRING, "
    "actual_value DECIMAL(34,12), predicted_value DOUBLE, persistence DOUBLE, seasonal_naive DOUBLE, "
    "moving_average_7 DOUBLE, forecast_error DOUBLE, potential_partial_boundary BOOLEAN, recommended BOOLEAN"
)
METRIC_SCHEMA = (
    "prediction_target STRING, model STRING, evaluation STRING, rows LONG, mae DOUBLE, rmse DOUBLE, "
    "r2 DOUBLE, wape_pct DOUBLE, bias DOUBLE, mae_improvement_vs_seasonal_pct DOUBLE, recommended BOOLEAN"
)
CUTOFF_SCHEMA = "target_date DATE, forecast_origin DATE, prediction_target STRING, model STRING, predicted_value DOUBLE"


def phase8_path(root, name, target=None, model=None):
    if root != PUBLISHED and not re.fullmatch(r"/chargeiq/forecasts/\.phase8-[a-f0-9]{32}/results", root):
        raise ValueError("Unsafe Phase 8 root.")
    if name in DATASETS and target is None and model is None:
        return f"{root}/{name}"
    if name in ("models", "cutoff_models") and target in TARGETS and model in GRIDS:
        return f"{root}/{name}/{target}/{model}"
    raise ValueError("Unsafe Phase 8 dataset or model path.")


def protected_input(spark, hdfs):
    catalog = fingerprint(hdfs.checksums)
    for name, pattern, expected in (
        ("spark_analytics", SPARK_OUTPUT + "/*/*/part-*.parquet", 23),
        ("benchmark_inputs", BENCHMARK_ROOT + "/phase7_inputs/*/part-*.csv", 12),
    ):
        checksums = sorted(hdfs.checksums(pattern))
        if len(checksums) != expected:
            raise ValueError(f"Unexpected number of protected files in {name}.")
        catalog[name] = {"files": len(checksums), "sha256": sha256("\n".join(checksums).encode()).hexdigest()}
    return {"catalog": catalog, "raw": raw_integrity(spark, hdfs.fs, hdfs.path(RAW))}


def forecast_cases(frame, target):
    started = perf_counter()
    baseline = baseline_predictions(frame, target).collect()
    return cases(frame, target, baseline), perf_counter() - started


def baseline_rows(observed, target, model):
    return prediction_rows(observed, {day: row[model] for day, row in observed.items()}, target, model)


def select_on_validation(sets):
    candidates, choices, scored, details = {}, {}, {}, []
    timing, grid_results = [], []
    for target in TARGETS:
        print(f"Selecting {target} configurations on 2018 and 2019 folds.", flush=True)
        accumulated = {(model, index): [] for model, grid in GRIDS.items() for index in range(len(grid))}
        by_model = {model: [] for model in BASELINES}
        for year, history, validation in expanding_folds(sets):
            origin = date(year, 1, 1)
            validation = available_labels(validation, SELECTION_ORIGIN)
            observed, baseline_seconds = forecast_cases(validation, target)
            timing.append({"evaluation": str(year), "prediction_target": target,
                           "baseline_and_actual_read_seconds": baseline_seconds})
            for model in BASELINES:
                rows = baseline_rows(observed, target, model)
                details.append({"target": target, "model": model, "year": year, **score(rows)})
                by_model[model].extend(rows)
            for model, grid in GRIDS.items():
                for index, configuration in enumerate(grid):
                    fitted, training_time = fit_model(history, target, model, configuration, origin)
                    values, prediction_time = predict(fitted, validation)
                    rows = prediction_rows(observed, values, target, model)
                    accumulated[model, index].extend(rows)
                    details.append({"target": target, "model": model, "configuration_index": index, "year": year,
                                    "training_seconds": training_time, "prediction_seconds": prediction_time,
                                    **score(rows)})
        for model, grid in GRIDS.items():
            grid_scores = [score(accumulated[model, index]) for index in range(len(grid))]
            winner = min(range(len(grid)), key=lambda index: grid_scores[index]["mae"])
            candidates[target, model] = grid[winner]
            grid_results.extend({"prediction_target": target, "model": model, "configuration_index": index,
                                 "selected": index == winner, **stats} for index, stats in enumerate(grid_scores))
            by_model[model] = accumulated[model, winner]
        choices[target] = min(METHODS, key=lambda model: score(by_model[model])["mae"])
        scored[target] = by_model
        print(f"Selected {choices[target]} for {target}.", flush=True)
    return candidates, choices, scored, details, grid_results, timing


def holdout(sets, configurations, root):
    history = sets["training"].unionByName(sets["validation"])
    test = sets["test"]
    forecasts, artifacts, timing = {}, {}, []
    for target in TARGETS:
        observed, baseline_seconds = forecast_cases(test, target)
        timing.append({"evaluation": "test", "prediction_target": target,
                       "baseline_and_actual_read_seconds": baseline_seconds})
        forecasts[target] = {model: baseline_rows(observed, target, model) for model in BASELINES}
        artifacts[target] = {}
        for model in GRIDS:
            print(f"Refitting {target} {model} through 2019 and verifying persisted predictions.", flush=True)
            fitted, training_seconds = fit_model(history, target, model, configurations[target, model], SELECTION_ORIGIN)
            values, prediction_seconds = predict(fitted, test)
            forecasts[target][model] = prediction_rows(observed, values, target, model)
            path = phase8_path(root, "models", target, model)
            artifacts[target][model] = {
                "path": phase8_path(PUBLISHED, "models", target, model),
                "training_seconds": training_seconds, "prediction_seconds": prediction_seconds,
                "reload": save_and_verify(fitted, path, test, values),
            }
    return forecasts, artifacts, timing


def comparison(validation, test, choices):
    metrics, predictions = [], {"validation": [], "test": []}
    for evaluation, results in (("validation", validation), ("test", test)):
        for target, methods in results.items():
            for model in METHODS:
                rows = methods[model]
                recommended = choices[target] == model
                metrics.append({"prediction_target": target, "model": model, "evaluation": evaluation,
                                **score(rows), "recommended": recommended})
                for row in rows:
                    predictions[evaluation].append({**row, "recommended": recommended,
                                                     "actual_value": Decimal(row["actual_value"])})
    return metrics, predictions


def write_dataset(frame, root, name, expected_rows):
    path = phase8_path(root, name)
    frame.coalesce(1).write.parquet(path)
    reread = frame.sparkSession.read.parquet(path)
    if reread.schema.simpleString() != frame.schema.simpleString() or reread.count() != expected_rows:
        raise ValueError(f"Phase 8 read-back schema or count failed for {name}.")
    return {"path": phase8_path(PUBLISHED, name), "rows": expected_rows, "schema": reread.schema.simpleString()}


def run(spark, report):
    hdfs = Hdfs(spark)
    hdfs.private("/chargeiq")
    hdfs.private(FORECASTS)
    stage = f"{FORECASTS}/.phase8-{uuid4().hex}"
    root = stage + "/results"
    backup = stage + "/previous"
    lock = hdfs.path(FORECASTS + "/.phase8-lock")
    hdfs.fs.create(lock, False).close()
    before = None
    featured = None
    revisions = None
    history = None
    published = False
    predictions = None
    try:
        before = protected_input(spark, hdfs)
        report["input_integrity"] = {"before": before}
        hdfs.mkdir(stage)
        daily, report["data"] = observed_daily(spark, hdfs)
        print("Reconciled all daily groups against Phase 7 Spark, Hive and MapReduce.", flush=True)
        start = perf_counter()
        cutoff_day = LAST + timedelta(days=1)
        revisions = session_revisions(spark.read.parquet(PARQUET)).persist(StorageLevel.MEMORY_AND_DISK)
        labels = daily_availability(revisions)
        reconciled = daily.join(labels, "start_date", "full")
        if reconciled.where(~F.col("sessions").eqNullSafe(F.col("reconciled_sessions"))
                            | ~F.col("total_energy_kwh").eqNullSafe(F.col("reconciled_energy_kwh"))).count():
            raise ValueError("Availability input failed exact per-start-day reconciliation with Phase 7.")
        calendar = calendar_daily(daily, cutoff_day).join(
            labels.select("start_date", "label_available_from"), "start_date", "left")
        history = origin_history(calendar, revisions, max(WINDOWS)).persist(StorageLevel.MEMORY_AND_DISK)
        featured = build_features(calendar, history).persist(StorageLevel.MEMORY_AND_DISK)
        feature_count = featured.count()
        sets = chronological_sets(featured)
        counts = {name: frame.count() for name, frame in sets.items()}
        report["features"] = {"columns": FEATURES, "lags": LAGS, "rolling_windows": WINDOWS,
                              "calendar_rows_including_cutoff": feature_count, "split_rows": counts,
                              "excluded_initial_observations": report["data"]["days"] - sum(counts.values()),
                              "generation_and_count_seconds": perf_counter() - start}
        report["availability_audit"] = audit_availability(revisions, history, featured, LAGS, WINDOWS,
                                                          (2018, 2019, 2020, 2021))
        print("Audited completion, transaction and label availability at all four fit origins.", flush=True)
        report["validation_folds"] = [
            {"year": year, "training_rows": available_labels(train, date(year, 1, 1)).count(),
             "validation_rows": available_labels(validation, SELECTION_ORIGIN).count(),
             "validation_candidate_rows": validation.count(), "training_through": f"{year - 1}-12-31"}
            for year, train, validation in expanding_folds(sets)
        ]
        configurations, choices, validation, folds, grid, timing = select_on_validation(sets)
        report.update(validation_fold_metrics=folds, validation_grid_metrics=grid)
        report["recommended"] = choices
        report["selected_configurations"] = {target: {model: configurations[target, model] for model in GRIDS}
                                              for target in TARGETS}
        test, report["locked_model_artifacts"], test_timing = holdout(sets, configurations, root)
        report["baseline_timings"] = timing + test_timing
        report["metrics"], predictions = comparison(validation, test, choices)
        report["monthly_test_metrics"] = monthly_errors(predictions["test"])
        report["test_without_possible_partial_last_date"] = [
            {"prediction_target": target, "model": model, **score([row for row in rows if row["target_date"] != LAST])}
            for target, methods in test.items() for model, rows in methods.items()
        ]
        report["exploratory"] = exploratory(daily)
        cutoff_frame = featured.where((F.col("target_date") == cutoff_day) & F.col("eligible") & ~F.col("observed"))
        cutoff = historical_cutoff(featured.where("eligible AND observed"), cutoff_frame, choices, configurations,
                                   lambda target, model: phase8_path(root, "cutoff_models", target, model))
        for row in cutoff:
            if "model_path" in row:
                row["model_path"] = phase8_path(PUBLISHED, "cutoff_models", row["prediction_target"], row["model"])
        report["historical_cutoff"] = cutoff
        report["outputs"] = {}
        for name, frame, count in (
            ("features", featured, feature_count),
            ("validation_predictions", spark.createDataFrame(predictions["validation"], PREDICTION_SCHEMA),
             len(predictions["validation"])),
            ("test_predictions", spark.createDataFrame(predictions["test"], PREDICTION_SCHEMA), len(predictions["test"])),
            ("metrics", spark.createDataFrame(report["metrics"], METRIC_SCHEMA), len(report["metrics"])),
            ("historical_cutoff", spark.createDataFrame(cutoff, CUTOFF_SCHEMA), len(cutoff)),
        ):
            report["outputs"][name] = write_dataset(frame, root, name, count)
        after = protected_input(spark, hdfs)
        report["input_integrity"].update(after=after, unchanged=before == after)
        if before != after:
            raise ValueError("Protected previous-phase HDFS files changed.")
        hdfs.publish(root, PUBLISHED, backup)
        published = True
        report["status"] = "verified_and_published"
        return predictions["test"]
    finally:
        try:
            for frame in (featured, history, revisions):
                if frame is not None:
                    frame.unpersist()
            if before is not None and "after" not in report["input_integrity"]:
                after = protected_input(spark, hdfs)
                report["input_integrity"].update(after=after, unchanged=before == after)
        finally:
            if published or not hdfs.fs.exists(hdfs.path(backup)):
                hdfs.fs.delete(hdfs.path(stage), True)
            hdfs.fs.delete(lock, False)


def write_csv(name, rows, fields):
    destination = OUT / name
    temporary = destination.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(destination)


def write_reports(report, test_rows):
    OUT.mkdir(exist_ok=True)
    write_json(OUT / "forecasting_report.json", report)
    lines = ["ChargeIQ Phase 8 daily forecasting", f"Status {report['status']}",
             f"Elapsed seconds {report['elapsed_seconds']:.3f}", ""]
    for key in ("data", "features", "configuration", "validation_folds", "recommended", "historical_cutoff",
                "published_availability_verification", "error"):
        if key in report:
            lines.append(f"{key.replace('_', ' ').capitalize()} = {report[key]}")
    if "availability_audit" in report:
        audit = report["availability_audit"]
        lines.extend(("", "Completion and availability audit", str(audit["session_summary"]),
                      *(str(row) for row in audit["boundary_audits"])))
        lines.extend(("", "Exposure in the original full-day features",
                      *(str(row) for row in audit["original_feature_exposure"]
                        if row["period"] in ("validation", "test", "historical_cutoff"))))
    if "retrospective_reference" in report:
        original = {(row["prediction_target"], row["model"]): row["mae"]
                    for row in report["retrospective_reference"]["metrics"] if row["evaluation"] == "test"}
        lines.extend(("", "Original and corrected 2020 MAE on identical target dates"))
        for row in report.get("metrics", []):
            key = row["prediction_target"], row["model"]
            if row["evaluation"] == "test" and key in original:
                lines.append(f"{key[0]} {key[1]}  original={original[key]:.6f}  corrected={row['mae']:.6f}")
    for row in report.get("metrics", []):
        lines.append("  ".join(f"{key}={value:.6f}" if isinstance(value, float) else f"{key}={value}"
                               for key, value in row.items()))
    lines.extend(("", "Locked model timing and reload verification"))
    for target, models in report.get("locked_model_artifacts", {}).items():
        lines.extend(f"{target} {model} = {details}" for model, details in models.items())
    if "exploratory" in report:
        lines.extend(("", "2020 changes in daily mean demand relative to 2019",
                      *(str(row) for row in report["exploratory"]["year_over_year"] if row["year"] == 2020),
                      *(str(row) for row in report["exploratory"]["monthly_distribution_shift_2020"])))
    lines.extend(("", f"Protected input integrity {report.get('input_integrity', {}).get('unchanged', 'unverified')}",
                  "Reproduce with forecasting/run_forecasting.ps1. See docs/forecasting_pipeline.md."))
    (OUT / "forecasting_report.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if test_rows is not None:
        write_csv("forecast_model_comparison.csv", report["metrics"], list(report["metrics"][0]))
        fields = [field.split()[0] for field in PREDICTION_SCHEMA.split(", ")]
        write_csv("forecast_test_predictions.csv", test_rows, fields)


def main():
    started = perf_counter()
    spark = spark_session("ChargeIQ Phase 8 forecasting")
    spark.sparkContext.setLogLevel("ERROR")
    report = {"status": "failed", "configuration": spark_settings(spark), "model_grids": GRIDS,
              "selection_metric": "pooled 2018–2019 expanding-window MAE on labels ready before the 2020 origin",
              "evaluation": "rolling one-day-ahead with model parameters fixed during 2020",
              "coverage_policy": "Retain flagged first and last observations and report test sensitivity to the last date.",
              "availability_policy": {
                  "features": "Both outcomes become visible at verified completion or a later recorded transaction.",
                  "cutoff": "Strictly before the Pacific midnight starting the target date.",
                  "missing_end": "Withhold sessions without verified completion from snapshots and affected labels from fitting.",
                  "observational_limit": "No ingestion timestamps. Verified completion and later transaction are availability proxies.",
              }}
    prior = OUT / "forecasting_report.json"
    if prior.exists():
        existing = json.loads(prior.read_text(encoding="utf-8"))
        if "retrospective_reference" in existing:
            report["retrospective_reference"] = existing["retrospective_reference"]
        elif existing.get("status") == "verified_and_published" and "availability_policy" not in existing:
            report["retrospective_reference"] = {key: existing[key] for key in ("metrics", "recommended", "historical_cutoff")}
        if "retrospective_reference" in report:
            reference = report["retrospective_reference"]
            cutoff_fields = ("target_date", "forecast_origin", "prediction_target", "model", "predicted_value")
            reference["historical_cutoff"] = [{field: row[field] for field in cutoff_fields}
                                               for row in reference["historical_cutoff"]]
    test_rows = None
    try:
        test_rows = run(spark, report)
    except Exception as error:
        report["error"] = str(error)
        raise
    finally:
        spark.stop()
        report["elapsed_seconds"] = perf_counter() - started
        write_reports(report, test_rows)


if __name__ == "__main__":
    main()
