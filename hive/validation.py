"""Read back Hive results and validate them against Phase 4 and MapReduce."""

from collections import defaultdict
import csv
from datetime import date, timedelta
from decimal import Decimal, getcontext
import json
import re

from run_warehouse import (
    CSV, MAPREDUCE, MR_OUTPUTS, OUTPUTS, PARTITION, PROBE_MONTH, PROBE_YEAR, PROCESSED,
    marked, output_path, require, sections, type_probe_sql, utc_worker_options,
)

getcontext().prec = 50
AVG_TOLERANCE = Decimal("0.000000000001")
NULL = r"\N"
ENERGY_SCHEMA = "sessions:i total_energy_kwh:d average_energy_kwh:d"
DURATION_SCHEMA = (
    "valid_connection_count:i connection_total_seconds:i valid_charging_count:i charging_total_seconds:i "
    "valid_idle_count:i idle_total_seconds:i average_connection_seconds:d average_charging_seconds:d average_idle_seconds:d"
)
SCHEMAS = {
    "overall": ENERGY_SCHEMA + " distinct_station_ids:i distinct_station_names_from_raw_profile:i distinct_ports:i first_start_date:t last_start_date:t",
    "station_energy": "station_id:h " + ENERGY_SCHEMA,
    "daily_demand": "start_date:t " + ENERGY_SCHEMA,
    "hourly_patterns": "start_hour:i " + ENERGY_SCHEMA,
    "station_duration": "station_id:h sessions:i " + DURATION_SCHEMA,
    "monthly_trends": "year:i month:i " + ENERGY_SCHEMA + " active_stations:i",
    "yearly_trends": "year:i " + ENERGY_SCHEMA + " active_stations:i",
    "weekpart_comparison": "day_type:s " + ENERGY_SCHEMA + " observed_days:i sessions_per_observed_day:d kwh_per_observed_day:d",
    "technology": "port_type:s plug_type:s sessions:i total_energy_kwh:d",
    "environmental_impact": (
        "sessions:i reported_ghg_rows:i missing_ghg_rows:i reported_ghg_savings_kg:d "
        "reported_gasoline_rows:i missing_gasoline_rows:i reported_gasoline_savings_gallons:d"
    ),
    "revenue": "currency_status:s currency:s sessions:i fee_rows:i missing_fee_rows:i comparable_fee_rows:i comparable_fee_total:d",
    "station_rankings": "station_id:h sessions:i total_energy_kwh:d energy_rank:i session_rank:i",
    "station_summary": "station_id:h " + ENERGY_SCHEMA + " " + DURATION_SCHEMA,
    "daily_moving_average": (
        "calendar_date:t sessions:i total_energy_kwh:d calendar_days_in_window:i observed_days_in_window:i "
        "unobserved_days_in_window:i average_sessions_per_observed_day:d average_kwh_per_observed_day:d"
    ),
}
TYPE_NAMES = {"i": "integer", "d": "decimal", "t": "date", "s": "string", "h": "hashed station key"}


def cast_tsv(value, kind, mapreduce):
    if value == NULL or (mapreduce and value == ""):
        return None
    if kind == "i":
        require(bool(re.fullmatch(r"-?\d+", value)), "Expected an integer in analytical TSV.")
        return int(value)
    if kind == "d":
        require(bool(re.fullmatch(r"-?\d+(?:\.\d+)?", value)), "Expected a fixed-point decimal in analytical TSV.")
        return Decimal(value)
    if kind == "t":
        day = date.fromisoformat(value)
        require(day.isoformat() == value, "Analytical date is not ISO YYYY-MM-DD.")
        return day
    if kind == "h":
        require(bool(re.fullmatch(r"[a-f0-9]{64}", value)), "Unexpected station key in analytical TSV.")
    return value


def parse_tsv(name, lines, mapreduce=False):
    schema = [field.split(":") for field in SCHEMAS[name].split()]
    rows = []
    for line in lines:
        values = line.rstrip("\r\n").split("\t")
        require(len(values) == len(schema), f"Unexpected TSV field count for {name}.")
        rows.append({column: cast_tsv(value, kind, mapreduce) for (column, kind), value in zip(schema, values)})
    require(bool(rows), f"No analytical output rows for {name}.")
    return rows


def keyed(rows, *keys, allow_null=False):
    groups = {}
    for row in rows:
        group = tuple(row[key] for key in keys)
        require((allow_null or None not in group) and group not in groups, "Duplicate or null analytical grouping key.")
        groups[group] = row
    return groups


def compare_value(actual, expected, tolerance=Decimal(0)):
    if actual is None or expected is None:
        return actual is None and expected is None
    return abs(actual - expected) <= tolerance if isinstance(expected, Decimal) else actual == expected


def compare_row(actual, expected):
    require(actual.keys() == expected.keys(), "Output and reference metric names differ.")
    for name, value in expected.items():
        tolerance = AVG_TOLERANCE if name.startswith("average_") or name.endswith("_per_observed_day") else Decimal(0)
        require(compare_value(actual[name], value, tolerance), f"Analytical metric mismatch for {name}.")


def compare_groups(name, actual, expected):
    keys = {
        "station_energy": ("station_id",), "station_duration": ("station_id",),
        "daily_demand": ("start_date",), "hourly_patterns": ("start_hour",),
    }[name]
    hive, mr = keyed(actual, *keys), keyed(expected, *keys)
    require(hive.keys() == mr.keys(), f"Hive and MapReduce group keys differ for {name}.")
    for key, row in hive.items():
        compare_row(row, mr[key])
    return len(hive)


def mean(total, count):
    return Decimal(total) / count if count else None


def check_ranking(energy, ranks):
    energy_rank = {value: index for index, value in enumerate(
        sorted({row["total_energy_kwh"] for row in energy}, reverse=True), 1)}
    session_rank = {value: index for index, value in enumerate(
        sorted({row["sessions"] for row in energy}, reverse=True), 1)}
    source = keyed(energy, "station_id")
    ordered = keyed(ranks, "station_id")
    require(source.keys() == ordered.keys(), "Station ranking lost or duplicated stations.")
    for key, row in ordered.items():
        original = source[key]
        compare_row(row, {"station_id": original["station_id"], "sessions": original["sessions"],
                          "total_energy_kwh": original["total_energy_kwh"],
                          "energy_rank": energy_rank[original["total_energy_kwh"]],
                          "session_rank": session_rank[original["sessions"]]})


def check_moving(daily, moving):
    observed = {row["start_date"]: row for row in daily}
    dates = {row["calendar_date"]: row for row in moving}
    first, last = min(observed), max(observed)
    require(len(dates) == len(moving) == (last - first).days + 1, "Moving-average calendar has missing or duplicate days.")
    absent = 0
    for offset in range((last - first).days + 1):
        day = first + timedelta(days=offset)
        window = [observed[d] for step in range(max(0, offset - 6), offset + 1)
                  if (d := first + timedelta(days=step)) in observed]
        calendar_days = min(7, offset + 1)
        today = observed.get(day)
        absent += today is None
        compare_row(dates[day], {
            "calendar_date": day, "sessions": today["sessions"] if today else None,
            "total_energy_kwh": today["total_energy_kwh"] if today else None,
            "calendar_days_in_window": calendar_days, "observed_days_in_window": len(window),
            "unobserved_days_in_window": calendar_days - len(window),
            "average_sessions_per_observed_day": mean(sum(row["sessions"] for row in window), len(window)),
            "average_kwh_per_observed_day": mean(sum(row["total_energy_kwh"] for row in window), len(window)),
        })
    return absent


def validate_partitions(meta, hdfs_listing, phase4_months):
    registered = [line for line in meta["partitions"] if re.fullmatch(PARTITION, line)]
    expected = {f"year={year}/month={int(month)}" for year, month in (p.split("-") for p in phase4_months)}
    hdfs = set(re.findall(rf"/({PARTITION})\s*$", hdfs_listing, re.M))
    require(len(registered) == len(expected) == 114 and set(registered) == expected == hdfs,
            "Registered Hive partitions differ from HDFS or Phase 4.")
    dependencies = {}
    for name in ("dependencies_all", "dependencies_filtered"):
        payloads = [json.loads(line) for line in meta[name] if line.startswith('{"input_tables"')]
        require(len(payloads) == 1, f"No single dependency plan for {name}.")
        dependencies[name] = {
            item["partitionName"].rsplit("@", 1)[-1] for item in payloads[0].get("input_partitions", [])
        }
    probe = f"year={PROBE_YEAR}/month={PROBE_MONTH}"
    require(dependencies["dependencies_all"] == expected and dependencies["dependencies_filtered"] == {probe},
            "Hive dependency plans do not prove the expected partition pruning.")
    for name in ("explain_all", "explain_filtered"):
        require(any("TableScan" in line for line in meta[name]), "Hive EXPLAIN did not contain a table scan.")
    return {"registered_partition_count": len(registered), "hdfs_partition_count": len(hdfs),
            "unfiltered_input_partitions": len(dependencies["dependencies_all"]),
            "filtered_input_partitions": len(dependencies["dependencies_filtered"]),
            "restricted_partition": probe, "verified_by": "SHOW PARTITIONS and Hive EXPLAIN DEPENDENCY",
            "physical_plans": {name: "\n".join(meta[name]) for name in ("explain_all", "explain_filtered")}}


def probe_reference(runtime, phase4):
    stats = {"rows": 0, "utc": 0, "local": 0, "energy_rows": 0, "kwh": Decimal(0),
             "local_mismatches": 0, "first_utc": None, "last_utc": None}
    month_stations, year_stations = defaultdict(set), defaultdict(set)
    with runtime.stream_hdfs(CSV + "/part-*.csv") as lines:
        for row in csv.DictReader(lines, fieldnames=phase4["csv_column_order"], strict=True):
            year, month = int(row["year"]), int(row["month"])
            month_stations[year, month].add(row["station_id"])
            year_stations[year].add(row["station_id"])
            if (year, month) != (PROBE_YEAR, PROBE_MONTH):
                continue
            stats["rows"] += 1
            if row["energy_kwh"]:
                stats["energy_rows"] += 1
                stats["kwh"] += Decimal(row["energy_kwh"])
            local = row["start_local"]
            if local:
                stats["local"] += 1
            stats["local_mismatches"] += not local or (
                local[:10] != row["start_date"] or int(local[11:13]) != int(row["hour_of_day"])
            )
            if row["start_utc"]:
                utc = row["start_utc"].replace("T", " ").removesuffix("Z")
                stats["utc"] += 1
                stats["first_utc"] = min(stats["first_utc"] or utc, utc)
                stats["last_utc"] = max(stats["last_utc"] or utc, utc)
    return stats, month_stations, year_stations


def parse_probe(data, stats):
    rows = [row.split("\t") for row in data if re.match(r"^\d+\t\d+\t\d+\t\d+\t", row)]
    require(len(rows) == 1 and len(rows[0]) == 8, "Hive Parquet type probe did not return one expected row.")
    row = rows[0]
    return dict(zip(stats, [*map(int, row[:4]), Decimal(row[4]), int(row[5]), *row[6:]]))


def check_probe(data, stats):
    observed = parse_probe(data, stats)
    require(observed == stats and observed["rows"] > 0 and observed["local_mismatches"] == 0,
            "Hive did not reproduce Spark CSV date, decimal or timestamp values in the type probe.")
    return {**observed, "matched_phase4_csv": True,
            "local_timestamp_mapping": "Parquet TIMESTAMP(MICROS,false) to Hive TIMESTAMP as Pacific wall time",
            "utc_timestamp_mapping": "Parquet INT96 to Hive TIMESTAMP with UTC client time zone"}


def check_trends(daily, trend, stations, columns):
    totals = defaultdict(lambda: [0, Decimal(0)])
    for row in daily:
        day = row["start_date"]
        key = (day.year, day.month) if len(columns) == 2 else (day.year,)
        totals[key][0] += row["sessions"]
        totals[key][1] += row["total_energy_kwh"]
    actual = keyed(trend, *columns)
    require(actual.keys() == totals.keys(), "Calendar trend groups differ from daily groups.")
    for key, (sessions, kwh) in totals.items():
        compare_row(actual[key], {**dict(zip(columns, key)), "sessions": sessions, "total_energy_kwh": kwh,
                                  "average_energy_kwh": mean(kwh, sessions),
                                  "active_stations": len(stations[key if len(key) == 2 else key[0]])})


def check_weekpart(daily, summary):
    expected = {}
    for group, weekend in (("weekend", True), ("weekday", False)):
        rows = [day for day in daily if (day["start_date"].weekday() >= 5) == weekend]
        sessions = sum(day["sessions"] for day in rows)
        energy = sum(day["total_energy_kwh"] for day in rows)
        expected[group,] = {"day_type": group, "sessions": sessions, "total_energy_kwh": energy,
                            "average_energy_kwh": mean(energy, sessions), "observed_days": len(rows),
                            "sessions_per_observed_day": mean(sessions, len(rows)),
                            "kwh_per_observed_day": mean(energy, len(rows))}
    actual = keyed(summary, "day_type")
    require(actual.keys() == expected.keys(), "Unexpected weekday/weekend groups.")
    for key, row in actual.items():
        compare_row(row, expected[key])


def check_supporting(rows, overall, daily):
    tech = rows["technology"]
    keyed(tech, "port_type", "plug_type", allow_null=True)
    require(sum(row["sessions"] for row in tech) == overall["sessions"]
            and sum(row["total_energy_kwh"] for row in tech) == overall["total_energy_kwh"],
            "Charging technology counts or delivered energy do not reconcile.")
    env, = rows["environmental_impact"]
    require(env["sessions"] == overall["sessions"], "Environmental coverage does not reconcile.")
    for metric in ("ghg", "gasoline"):
        require(env[f"reported_{metric}_rows"] + env[f"missing_{metric}_rows"] == env["sessions"],
                "Environmental reported and missing counts do not reconcile.")
    revenue = rows["revenue"]
    keyed(revenue, "currency_status", "currency", allow_null=True)
    require(sum(row["sessions"] for row in revenue) == overall["sessions"], "Revenue sessions do not reconcile.")
    for row in revenue:
        require(row["fee_rows"] + row["missing_fee_rows"] == row["sessions"]
                and row["comparable_fee_rows"] <= row["fee_rows"], "Revenue fee coverage does not reconcile.")
        if row["currency_status"] == "recorded_currency":
            require(row["currency"] and re.fullmatch("[A-Z]{3}", row["currency"]),
                    "A comparable revenue currency is missing or invalid.")
        else:
            require(row["currency_status"] in {"missing_currency", "invalid_currency"} and row["currency"] is None
                    and row["comparable_fee_rows"] == 0 and row["comparable_fee_total"] is None,
                    "Hive included fees with missing or invalid currency in a comparable total.")
    check_weekpart(daily, rows["weekpart_comparison"])
    return env, revenue


def validate_metadata(runtime, meta, phase4):
    partitions = validate_partitions(meta, runtime.fs("-ls", "-d", PROCESSED + "/year=*/month=*"),
                                     phase4["readback"]["calendar_partitions"])
    stats, month_stations, year_stations = probe_reference(runtime, phase4)
    mismatch = parse_probe(meta["type_probe"], stats)
    corrected = mismatch != stats and all(mismatch[key] == stats[key] for key in stats
                                            if key not in {"first_utc", "last_utc"})
    if corrected:
        settings = "".join(f"SET {key}={value};\n" for key, value in utc_worker_options().items())
        probe = runtime.hive("utc_worker_probe", settings + marked("type_probe", type_probe_sql()))
        meta["type_probe_default_worker_zone"] = meta["type_probe"]
        meta["type_probe"] = sections(probe)["type_probe"]
    compatibility = {**check_probe(meta["type_probe"], stats),
                     "utc_worker_timezone_verified": "UTC",
                     "initial_worker_timezone_mismatch_corrected": corrected}
    return partitions, compatibility, month_stations, year_stations


def validate_run(runtime, staging, metadata_validation, phase4, mapreduce, station_names):
    partitions, compatibility, month_stations, year_stations = metadata_validation
    datasets = {}
    rows = {}
    for name in OUTPUTS:
        result = runtime.fs("-cat", output_path(staging, name) + "/*")
        rows[name] = parse_tsv(name, result.splitlines(keepends=True))
        datasets[name] = {"rows": len(rows[name]), "format": "headerless TSV", "null_marker": NULL,
                          "schema": {field: TYPE_NAMES[kind] for field, kind in
                                     (entry.split(":") for entry in SCHEMAS[name].split())}}
    counts = {}
    for name in MR_OUTPUTS:
        reference = runtime.fs("-cat", f"{MAPREDUCE}/{name}/part-*")
        counts[name] = compare_groups(name, rows[name], parse_tsv(name, reference.splitlines(keepends=True), True))
    mr_records = {job["name"]: job["actual_output_records"] for job in mapreduce["jobs"]}
    require(counts == mr_records, "Matched MapReduce group counts differ from its Phase 5 report.")
    overall, = rows["overall"]
    phase_counts = phase4["timestamps_and_asset_counts"]
    compare_row(overall, {
        "sessions": phase4["records"]["processed"], "total_energy_kwh": Decimal(phase4["energy"]["processed"]["energy_kwh"]),
        "average_energy_kwh": mean(phase4["energy"]["processed"]["energy_kwh"], phase4["records"]["processed"]),
        "distinct_station_ids": phase_counts["station_keys"], "distinct_station_names_from_raw_profile": station_names,
        "distinct_ports": phase_counts["port_keys"], "first_start_date": date.fromisoformat(phase4["readback"]["first_start_date"]),
        "last_start_date": date.fromisoformat(phase4["readback"]["last_start_date"]),
    })
    for name in MR_OUTPUTS:
        require(sum(group["sessions"] for group in rows[name]) == overall["sessions"],
                f"Hive session totals do not reconcile for {name}.")
        if name != "station_duration":
            require(sum(group["total_energy_kwh"] for group in rows[name]) == overall["total_energy_kwh"],
                    f"Hive energy totals do not reconcile for {name}.")
    require(sorted(group["start_hour"] for group in rows["hourly_patterns"]) == list(range(24)),
            "Hourly groups do not cover 0 through 23.")
    durations = {name: sum(row[f"valid_{name}_count"] for row in rows["station_duration"])
                 for name in ("connection", "charging", "idle")}
    duration_reference = next(job["duration_totals"] for job in mapreduce["jobs"] if job["name"] == "station_duration")
    require(all(count == duration_reference[f"{name}_duration_seconds"]["valid_count"]
                for name, count in durations.items()), "Hive duration denominators do not reconcile.")

    by_energy, by_duration = keyed(rows["station_energy"], "station_id"), keyed(rows["station_duration"], "station_id")
    joined = keyed(rows["station_summary"], "station_id")
    require(by_energy.keys() == by_duration.keys() == joined.keys(), "Station summary join changed group cardinality.")
    for key, row in joined.items():
        compare_row(row, {**by_duration[key], **by_energy[key]})
    check_ranking(rows["station_energy"], rows["station_rankings"])
    daily = rows["daily_demand"]
    absent = check_moving(daily, rows["daily_moving_average"])
    check_trends(daily, rows["monthly_trends"], month_stations, ("year", "month"))
    check_trends(daily, rows["yearly_trends"], year_stations, ("year",))
    env, revenue = check_supporting(rows, overall, daily)

    return {
        "datasets": datasets, "partition_optimization": partitions, "parquet_type_compatibility": compatibility,
        "overall_results": overall,
        "station_name_count_provenance": "Phase 2 distinct station names on raw data. Phase 4 removed only exact duplicates and rejected no rows; names were omitted from its analytical schema.",
        "mapreduce_cross_validation": {
            "matched_groups": counts, "every_group_and_metric_matched": True,
            "total_energy_tolerance_kwh": "0", "average_absolute_tolerance": str(AVG_TOLERANCE),
            "valid_duration_counts": durations,
        },
        "advanced_validation": {"ranking_verified": True, "joined_station_groups": len(joined),
                                "calendar_days_without_observations": absent},
        "additional_results": {"yearly_trends": sorted(rows["yearly_trends"], key=lambda r: r["year"]),
                               "weekday_weekend": rows["weekpart_comparison"], "charging_technology": rows["technology"],
                               "environmental_estimates": env, "revenue_by_currency_status": revenue},
    }