"""Allowlisted engineering publications and snapshot provenance."""

from decimal import Decimal
from typing import Literal

from fastapi import Request
from pydantic import BaseModel, Field
from pydantic_core import to_jsonable_python

from serving.reconcile import reconcile
from serving.snapshot import ServingError, parse_json

from .analytics import engineering
from .schemas import SnapshotStatus


class Trial(BaseModel):
    seconds: float = Field(ge=0, allow_inf_nan=False)


class Workload(BaseModel):
    trials: list[Trial]
    median_seconds: float = Field(ge=0, allow_inf_nan=False)


class FormatWorkload(Workload):
    files: int = Field(ge=0)
    logical_bytes: int = Field(ge=0)


class Formats(BaseModel):
    csv: FormatWorkload
    parquet: FormatWorkload


class Caching(BaseModel):
    setup: Trial
    materialized_sessions: int = Field(ge=0)
    uncached: Workload
    cached: Workload


class PruningQueries(BaseModel):
    partition_columns: Workload
    date_expression: Workload


class Pruning(BaseModel):
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    matching_sessions: int = Field(ge=0)
    matching_energy_kwh: Decimal = Field(ge=0, allow_inf_nan=False)
    source_partition_files: int = Field(ge=0)
    matching_partition_files: int = Field(ge=0)
    queries: PruningQueries


class SparkOptimization(BaseModel):
    data_kind: Literal["recorded_engineering_measurements"] = "recorded_engineering_measurements"
    source: Literal["outputs/spark_analytics_report.json#optimization"] = "outputs/spark_analytics_report.json#optimization"
    format_comparison: Formats
    cache_comparison: Caching
    partition_pruning: Pruning


def spark_results(root):
    path = root / "spark_analytics_report.json"
    try:
        report = parse_json(path, 4 * 1024 * 1024)
        # Build only the three result sections. Pydantic projects the numeric fields,
        # omitting physical plans, job and stage IDs, and runtime configuration.
        return SparkOptimization(**{name: report["optimization"][name]
                                    for name in ("format_comparison", "cache_comparison", "partition_pruning")})
    except FileNotFoundError:
        raise ServingError("missing_dataset", "The published Spark optimization report is missing.",
                           "spark_optimization") from None
    except (OSError, KeyError, TypeError, ValueError):
        raise ServingError("corrupt_dataset", "The Spark optimization report failed validation.",
                           "spark_optimization") from None


class Reconciliation(BaseModel):
    status: Literal["reconciled"]
    content_id: str
    sessions: int
    total_energy_kwh: str
    daily_rows: int
    stations: int
    sites: int
    located_sessions: int
    located_energy_kwh: str
    network_occupied_port_seconds: int
    network_peak_occupied_ports: int
    forecast_metric_rows_compared: int
    holdout_forecast_rows: int
    holdout_days: int
    recommended_forecast_rows: int
    cutoff_rows_compared: int
    sustainability_rows_compared: int
    revenue_groups_compared: int
    benchmark_trials_compared: int
    benchmark_summary_groups_compared: int
    exact_duplicates_removed: int
    rejected_sessions: int


RECONCILIATION_SOURCES = (
    "hive_report.json", "mapreduce_report.json", "advanced_analytics_report.json", "forecasting_report.json",
    "forecast_model_comparison.csv", "benchmark_results.csv", "benchmark_report.json", "preprocessing_report.json",
)


def reconcile_publications(runtime):
    try:
        result = reconcile(runtime.analytics(), runtime.settings.reports_root)
    except FileNotFoundError:
        raise ServingError("missing_dataset", "A published reconciliation input is missing.",
                           "reconciliation") from None
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError):
        raise ServingError("corrupt_dataset", "A published reconciliation input failed validation.",
                           "reconciliation") from None
    return to_jsonable_python(result)


@engineering.get("/spark/optimization", response_model=SparkOptimization)
async def optimization(request: Request):
    runtime = request.app.state.runtime
    return await runtime.run(spark_results, runtime.settings.reports_root)


@engineering.get("/reconciliation", response_model=Reconciliation)
async def reconciliation(request: Request):
    runtime = request.app.state.runtime
    return await runtime.run(reconcile_publications, runtime)


@engineering.get("/provenance", response_model=SnapshotStatus)
async def provenance(request: Request):
    runtime = request.app.state.runtime
    return await runtime.run(lambda: runtime.analytics().status())

