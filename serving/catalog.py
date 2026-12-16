"""Serving data allowlists shared by the exporter and query layer."""

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = ROOT / "outputs" / "serving"
VERSION = 1
ARCHIVE = ("2011-07-29", "2020-12-31")
OBSERVED = "archived_observations"
FORECAST = "historical_model_outputs"
ENGINEERING = "recorded_engineering_measurements"
ADV = "hdfs:///chargeiq/analytics/advanced/"
SPARK = "hdfs:///chargeiq/analytics/spark/dataframe/"
PHASE8 = "hdfs:///chargeiq/forecasts/phase8/"

TYPES = {
    "s": "VARCHAR", "i": "BIGINT", "f": "DOUBLE", "d": "DATE", "n": "DECIMAL(34,12)",
    "b": "BOOLEAN", "a": "VARCHAR[]",
}


def columns(definition):
    return tuple((name, TYPES[code]) for field in definition.split() for name, code in (field.split(":"),))


@dataclass(frozen=True)
class Dataset:
    group: str
    source: str
    schema: tuple[tuple[str, str], ...]
    key: tuple[str, ...]
    date_column: str | None = None
    kind: str = OBSERVED

    @property
    def names(self):
        return tuple(name for name, _ in self.schema)


def table(group, source, definition, key, dates=None, kind=OBSERVED):
    return Dataset(group, source, columns(definition), tuple(key.split()), dates, kind)


TABLES = {
    "overview": table("demand", SPARK + "overall",
        "sessions:i total_energy_kwh:n average_energy_kwh:n distinct_station_ids:i distinct_ports:i "
        "first_start_date:d last_start_date:d", "first_start_date"),
    "daily_demand": table("demand", SPARK + "daily_demand",
        "start_date:d sessions:i total_energy_kwh:n average_energy_kwh:n", "start_date", "start_date"),
    "hourly_arrivals": table("demand", SPARK + "hourly_patterns",
        "start_hour:i sessions:i total_energy_kwh:n average_energy_kwh:n", "start_hour"),
    "stations": table("geography", ADV + "station_directory/stations",
        "station_id:s station_name:s city:s state:s latitude:f longitude:f site_id:s geo_eligible:b "
        "location_quality:s observed_ports:i connector_types:a charging_technologies:a "
        "sessions:i total_energy_kwh:n first_observed_date:d last_observed_date:d", "station_id"),
    "sites": table("geography", ADV + "geospatial/sites",
        "site_id:s latitude:f longitude:f observed_devices:i observed_ports:i sessions:i total_energy_kwh:n "
        "occupied_port_seconds:i device_observed_days:i first_observed_date:d last_observed_date:d "
        "nearest_site_m:f located_energy_share:f", "site_id"),
    "occupancy_hourly": table("history", ADV + "occupancy/hourly",
        "scope:s station_id:s hour_epoch:i local_date:d local_hour:i utc_offset_minutes:i "
        "occupied_port_seconds:i peak_occupied_ports:i average_observed_occupied_ports:f",
        "scope station_id hour_epoch", "local_date"),
    "activity_profiles": table("history", ADV + "historical_profiles/activity",
        "scope:s station_id:s season:s weekday:i hour:i arrival_sample_days:i occupancy_sample_days:i "
        "occupancy_sample_hours:i arrivals:i arrival_energy_kwh:n average_arrivals_per_observed_day:f "
        "valid_connection_count:i average_connection_seconds:n valid_charging_count:i average_charging_seconds:n "
        "occupied_port_seconds:i peak_occupied_ports:i average_observed_occupied_ports:f "
        "sufficient_coverage:b activity_percentile:f activity_band:s", "scope station_id season weekday hour"),
    "network_evolution": table("history", ADV + "network_evolution/network_periods",
        "period_grain:s period_start:d sessions:i total_energy_kwh:n average_energy_kwh:n "
        "active_stations:i active_ports:i arrival_days:i first_observed_stations:i first_observed_ports:i "
        "archive_boundary_period:b sessions_yoy_pct:f energy_yoy_pct:f", "period_grain period_start", "period_start"),
    "station_monthly": table("history", ADV + "network_evolution/station_monthly",
        "station_id:s period_start:d sessions:i total_energy_kwh:n active_ports:i arrival_days:i "
        "sessions_yoy_pct:f energy_yoy_pct:f", "station_id period_start", "period_start"),
    "anomalies": table("history", ADV + "demand_anomalies/daily",
        "start_date:d metric:s observed:f weekday:i sample_count:i reference_first_date:d "
        "reference_last_date:d reference_median:f reference_mad:f robust_score:f classification:s",
        "start_date metric", "start_date"),
    "forecast_predictions": table("forecast", PHASE8 + "test_predictions",
        "target_date:d forecast_origin:d prediction_target:s model:s actual_value:n predicted_value:f "
        "forecast_error:f potential_partial_boundary:b recommended:b",
        "target_date prediction_target model", "target_date", FORECAST),
    "forecast_cutoff": table("forecast", PHASE8 + "historical_cutoff",
        "target_date:d forecast_origin:d prediction_target:s model:s predicted_value:f",
        "prediction_target", "target_date", FORECAST),
    "forecast_metrics": table("forecast", PHASE8 + "metrics",
        "prediction_target:s model:s evaluation:s rows:i mae:f rmse:f r2:f wape_pct:f bias:f "
        "mae_improvement_vs_seasonal_pct:f recommended:b", "prediction_target evaluation model", kind=FORECAST),
    "sustainability": table("finance", "outputs/hive_report.json#additional_results.environmental_estimates",
        "sessions:i reported_ghg_rows:i missing_ghg_rows:i reported_ghg_savings_kg:n "
        "reported_gasoline_rows:i missing_gasoline_rows:i reported_gasoline_savings_gallons:n", "sessions"),
    "revenue": table("finance", "outputs/hive_report.json#additional_results.revenue_by_currency_status",
        "currency_status:s currency:s sessions:i fee_rows:i missing_fee_rows:i comparable_fee_rows:i "
        "comparable_fee_total:n", "currency_status currency"),
    "benchmark_trials": table("engineering", "outputs/benchmark_results.csv",
        "engine:s dataset_size:i trial:i warmup:b status:s input_records:i input_bytes:i output_records:i "
        "client_seconds:f wall_seconds:f records_per_second:f map_tasks:i reduce_tasks:i",
        "dataset_size engine trial", kind=ENGINEERING),
    "benchmark_summary": table("engineering", "outputs/benchmark_report.json#statistics",
        "engine:s dataset_size:i measured_trials:i failed_trials:i verified_warmups:i median_seconds:f "
        "min_seconds:f max_seconds:f median_records_per_second:f", "dataset_size engine", kind=ENGINEERING),
    "data_quality": table("engineering", "outputs/preprocessing_report.json#records;outputs/data_quality_report.json#dataset",
        "metric:s value:i", "metric", kind=ENGINEERING),
}

# The nested field allowlists are applied on export as well as on reading.
DOCUMENTS = {
    "transport_history": ("transport", OBSERVED, "outputs/transport_history.json", "sites"),
    "decision_inputs": ("decision", OBSERVED, "outputs/phase9c_inputs.json", "candidates"),
}
DOCUMENT_SCHEMAS = {
    "transport_history": {"version": "integer", "archive_start": "date", "archive_end": "date",
                          "timezone": "string", "sites": "HistoricalSite[]"},
    "decision_inputs": {"version": "integer", "archive_start": "date", "archive_end": "date",
                        "timezone": "string", "sources": "object", "default_weights": "object",
                        "baselines": "Baseline[]", "candidates": "CandidateEvidence[]"},
}
CANDIDATE_KEYS = ("cell_id", "latitude", "longitude", "grid_m", "nearby_sites", "nearby_sessions",
                  "nearby_energy_kwh", "nearby_occupied_port_seconds", "nearest_site_m", "search_radius_m",
                  "nearby_device_observed_days", "matched_energy_growth", "demand", "occupancy", "distance",
                  "infrastructure_scarcity", "positive_trend", "coverage")
