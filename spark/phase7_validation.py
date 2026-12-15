"""Output contracts and grouped reconciliation against the Phase 5 and 6 TSVs."""

from decimal import Decimal, localcontext
from pathlib import Path
import sys

from pyspark.sql import functions as F, types as T

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hive"))
from validation import SCHEMAS, compare_value, keyed, parse_tsv

KEYS = {
    "overall": (), "station_energy": ("station_id",), "daily_demand": ("start_date",),
    "hourly_patterns": ("start_hour",), "station_duration": ("station_id",),
    "monthly_trends": ("year", "month"), "yearly_trends": ("year",),
    "weekpart_comparison": ("day_type",), "technology": ("port_type", "plug_type"),
    "station_rankings": ("station_id",), "station_summary": ("station_id",),
    "daily_moving_average": ("calendar_date",),
}
MAPREDUCE_GROUPS = ("station_energy", "daily_demand", "hourly_patterns", "station_duration")
EXPECTED_GROUPS = dict(zip(MAPREDUCE_GROUPS, (83, 3444, 24, 83)))
EXPECTED_SESSIONS = 259411
EXPECTED_ENERGY = Decimal("2216493.714656")
EXPECTED_DURATIONS = {"connection": 259411, "charging": 259411, "idle": 259366}
AVERAGE_TOLERANCE = Decimal("0.000000000001")
MAX_GROUPS = 10000


def output_schema(name):
    fields = []
    spark_types = {"i": T.LongType(), "t": T.DateType(), "s": T.StringType(), "h": T.StringType()}
    for entry in SCHEMAS[name].split():
        column, kind = entry.split(":")
        if column == "distinct_station_names_from_raw_profile":
            continue
        data_type = (T.DecimalType(34 if column == "total_energy_kwh" else 30, 12)
                     if kind == "d" else spark_types[kind])
        fields.append(T.StructField(column, data_type))
    return T.StructType(fields)


def conform(name, frame):
    schema = output_schema(name)
    if set(frame.columns) != set(schema.names) or len(frame.columns) != len(schema):
        raise ValueError(f"Unexpected analytical schema for {name}.")
    return frame.select(*(F.col(field.name).cast(field.dataType).alias(field.name) for field in schema))


def aggregate_rows(frame):
    rows = frame.take(MAX_GROUPS + 1)
    if len(rows) > MAX_GROUPS:
        raise ValueError("Aggregate result exceeded the driver collection limit.")
    return [row.asDict() for row in rows]


def reference(name, lines, mapreduce=False):
    rows = parse_tsv(name, lines, mapreduce)
    if name == "overall":
        for row in rows:
            row.pop("distinct_station_names_from_raw_profile")
    return rows


def compare(name, actual, expected, source):
    actual = keyed(actual, *KEYS[name], allow_null=name == "technology")
    expected = keyed(expected, *KEYS[name], allow_null=name == "technology")
    if actual.keys() != expected.keys():
        raise ValueError(f"{source} {name} group keys differ (actual={len(actual)}, expected={len(expected)}).")
    with localcontext() as context:
        context.prec = 50
        for key, wanted in expected.items():
            got = actual[key]
            if got.keys() != wanted.keys():
                raise ValueError(f"{source} {name} metric names differ.")
            for field, value in wanted.items():
                tolerance = (AVERAGE_TOLERANCE if field.startswith("average_") or
                             field.endswith("_per_observed_day") else Decimal(0))
                if not compare_value(got[field], value, tolerance):
                    raise ValueError(f"{source} {name}.{field} differs (actual={got[field]}, expected={value}).")
    return len(expected)


def required_reconciliation(outputs):
    counts = {name: len(outputs[name]) for name in MAPREDUCE_GROUPS}
    if counts != EXPECTED_GROUPS:
        raise ValueError(f"Canonical grouping counts differ: {counts}.")
    if sorted(row["start_hour"] for row in outputs["hourly_patterns"]) != list(range(24)):
        raise ValueError("Hourly groups must cover all Pacific start hours.")
    for name in MAPREDUCE_GROUPS:
        if sum(row["sessions"] for row in outputs[name]) != EXPECTED_SESSIONS:
            raise ValueError(f"Canonical session total differs in {name}.")
        if name != "station_duration" and sum(row["total_energy_kwh"] for row in outputs[name]) != EXPECTED_ENERGY:
            raise ValueError(f"Canonical energy total differs in {name}.")
    durations = {metric: sum(row[f"valid_{metric}_count"] for row in outputs["station_duration"])
                 for metric in EXPECTED_DURATIONS}
    if durations != EXPECTED_DURATIONS:
        raise ValueError(f"Canonical valid-duration counts differ: {durations}.")
    return {"sessions": EXPECTED_SESSIONS, "energy_kwh": EXPECTED_ENERGY, "groups": counts,
            "valid_duration_counts": durations, "total_energy_tolerance_kwh": "0",
            "average_absolute_tolerance": str(AVERAGE_TOLERANCE)}
