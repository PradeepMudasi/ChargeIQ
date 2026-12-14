"""Independently compare MapReduce TSVs to the Phase 4 CSV streamed from HDFS."""

import argparse
from collections import defaultdict
from contextlib import contextmanager
import csv
from datetime import datetime
from decimal import Decimal, ROUND_HALF_EVEN, getcontext
import json
from pathlib import Path
import subprocess

getcontext().prec = 50
ROUNDING = Decimal("0.000000000001")
ENERGY_JOBS = ("station_energy", "daily_demand", "hourly_patterns")
DURATION_JOB = "station_duration"
INPUT = "hdfs:///chargeiq/processed/sessions_csv/part-*.csv"
SCHEMA = Path(__file__).with_name("sessions_csv_schema.json")
DURATION_FIELDS = ("connection_duration_seconds", "charging_duration_seconds", "idle_duration_seconds")


def require(condition, message):
    if not condition:
        raise ValueError(message)


@contextmanager
def read_hdfs(java, classpath, path):
    command = [java, "-cp", classpath, "org.apache.hadoop.fs.FsShell", "-cat", path]
    with subprocess.Popen(command, stdout=subprocess.PIPE, encoding="utf-8") as process:
        try:
            yield process.stdout
            require(process.wait() == 0, "HDFS read-back command failed.")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def independent_reference(rows, columns):
    energy_groups = {name: defaultdict(lambda: [0, Decimal(0)]) for name in ENERGY_JOBS}
    durations = defaultdict(lambda: [0, 0, 0, 0, 0, 0, 0])
    rows_read = charging_exceeds = elapsed_discrepancies = 0
    for row in csv.DictReader(rows, fieldnames=columns, strict=True):
        require(None not in row and None not in row.values(), "Phase 4 row does not match its documented width.")
        station = row["station_id"]
        local_start = datetime.fromisoformat(row["start_local"])
        date_key = local_start.date().isoformat()
        hour_key = f"{local_start.hour:02d}"
        require(row["start_date"] == date_key and int(row["hour_of_day"]) == local_start.hour,
                "Phase 4 date or hour does not agree with the Pacific wall time.")
        energy = Decimal(row["energy_kwh"])
        require(energy.is_finite() and energy >= 0, "Invalid Phase 4 energy encountered.")
        for name, key in zip(ENERGY_JOBS, (station, date_key, hour_key)):
            energy_groups[name][key][0] += 1
            energy_groups[name][key][1] += energy
        metrics = [int(row[field]) if row[field] else None for field in DURATION_FIELDS]
        connection, charging, idle = metrics
        require(all(value is None or value >= 0 for value in metrics), "Negative Phase 4 duration.")
        expected_idle = connection - charging if connection is not None and charging is not None and connection >= charging else None
        require(idle == expected_idle, "Phase 4 idle duration fails its metric-specific rule.")
        exceeds = connection is not None and charging is not None and charging > connection
        require(exceeds == (row["charging_exceeds_connection"] == "true"), "Phase 4 charging duration flag disagrees.")
        charging_exceeds += exceeds
        elapsed = int(row["timestamp_elapsed_seconds"]) if row["timestamp_elapsed_seconds"] else None
        mismatch = connection is not None and elapsed is not None and abs(elapsed - connection) > 60
        require(mismatch == (row["elapsed_duration_mismatch"] == "true"), "Phase 4 elapsed duration flag disagrees.")
        elapsed_discrepancies += mismatch
        totals = durations[station]
        totals[0] += 1
        for index, value in enumerate(metrics):
            if value is not None:
                totals[1 + index * 2] += 1
                totals[2 + index * 2] += value
        rows_read += 1
    return {**energy_groups, DURATION_JOB: durations}, {
        "input_sessions": rows_read, "charging_exceeds_connection": charging_exceeds,
        "elapsed_duration_mismatch": elapsed_discrepancies,
    }


def mean(total, count):
    return (Decimal(total) / count).quantize(ROUNDING, rounding=ROUND_HALF_EVEN) if count else ""


def formatted_expected(name, totals):
    if name in ENERGY_JOBS:
        count, energy = totals
        return str(count), format(energy.quantize(ROUNDING), "f"), format(mean(energy, count), "f")
    averages = [mean(totals[i + 1], totals[i]) for i in (1, 3, 5)]
    return (*map(str, totals), *(format(value, "f") if value != "" else "" for value in averages))


def verify_groups(name, lines, expected):
    seen = set()
    for raw in lines:
        key, *values = raw.rstrip("\r\n").split("\t")
        require(key in expected and key not in seen, f"{name} has an unexpected or repeated group key.")
        require(tuple(values) == formatted_expected(name, expected[key]),
                f"{name} has a grouped total, metric denominator, or average mismatch.")
        seen.add(key)
    require(seen == set(expected), f"{name} is missing group keys.")
    return len(seen)


def verify_counters(job, groups, totals, source):
    name = job["name"]
    counters = job["counters"]
    framework = counters["Map-Reduce Framework"]
    system = counters["Job Counters"]
    mapper = counters["ChargeIQ"]
    require(job["process_exit_code"] == 0 and job["yarn_state"] == "FINISHED" and
            job["yarn_final_state"] == "SUCCEEDED", f"{name} lacks successful YARN completion.")
    sessions = source["input_sessions"]
    require(all(framework[key] == sessions for key in ("Map input records", "Map output records")) and
            mapper["RowsRead"] == mapper["RowsEmitted"] == sessions, f"{name} skipped input records.")
    require(all(mapper.get(key, 0) == 0 for key in (
        "MalformedCsv", "InvalidEnergy", "InvalidGroupingKey", "InvalidConnectionDuration",
        "InvalidChargingDuration", "InvalidIdleDuration", "InconsistentIdleDuration",
    )), f"{name} reported malformed or inconsistent input.")
    require(framework["Reduce input groups"] == framework["Reduce output records"] == groups,
            f"{name} reducer counts do not reconcile.")
    require(framework["Combine input records"] > 0 and framework["Combine output records"] > 0,
            f"{name} has no confirmed combiner activity.")
    if name == DURATION_JOB:
        for label, metric, denominator in zip(("Connection", "Charging", "Idle"), DURATION_FIELDS, totals[1::2]):
            require(mapper.get(f"Missing{label}Duration", 0) == sessions - denominator,
                    f"{metric} denominator does not reconcile with mapper counters.")
        require(mapper.get("ChargingExceedsConnection", 0) == source["charging_exceeds_connection"] and
                mapper.get("ElapsedDurationMismatch", 0) == source["elapsed_duration_mismatch"],
                "Duration quality counters disagree with the independent calculation.")
    job["mapper_tasks_launched"] = system["Launched map tasks"]
    job["reducer_tasks_launched"] = system["Launched reduce tasks"]
    job["actual_output_records"] = groups
    job["sessions_reconciled"] = sessions
    job["all_grouped_values_match_independent_reference"] = True


def validate(args):
    columns = json.loads(SCHEMA.read_text(encoding="utf-8"))
    phase4 = json.loads(args.phase4.read_text(encoding="utf-8-sig"))
    require(phase4["csv_header"] is False and phase4["csv_column_order"] == columns,
            "The Phase 4 header and column order do not match the Streaming schema.")
    forbidden = {"user_id", "driver_postal_code", "mac_address", "system_serial", "event_id", "evse_id"}
    require(not (forbidden & set(columns)), "The source analytical schema includes a private identifier.")
    report = json.loads(args.metadata.read_text(encoding="utf-8-sig"))
    require(report["input"]["logical_bytes"] == phase4["hdfs_outputs"]["csv"]["logical_bytes"] and
            report["input"]["data_files"] == phase4["hdfs_outputs"]["csv"]["data_files"],
            "HDFS input byte or part-file counts differ from Phase 4.")
    with read_hdfs(args.java, args.classpath, INPUT) as lines:
        reference, source = independent_reference(lines, columns)
    require(source["input_sessions"] == phase4["records"]["processed"], "Phase 4 session count mismatch.")
    phase4_energy = Decimal(phase4["energy"]["processed"]["energy_kwh"])
    phase4_flags = phase4["retained_flags"]
    require(source["charging_exceeds_connection"] == phase4_flags["charging_exceeds_connection"] and
            source["elapsed_duration_mismatch"] == phase4_flags["elapsed_duration_mismatch"],
            "Duration quality counts do not match Phase 4.")
    require(set(reference["hourly_patterns"]) <= {f"{hour:02d}" for hour in range(24)},
            "Hourly demand produced a key outside 0–23.")

    for job in report["jobs"]:
        name = job["name"]
        expected = reference[name]
        with read_hdfs(args.java, args.classpath, job.pop("staged_path") + "/part-*") as lines:
            groups = verify_groups(name, lines, expected)
        totals = [sum(column) for column in zip(*expected.values())]
        require(totals[0] == source["input_sessions"], f"{name} session reconciliation failed.")
        verify_counters(job, groups, totals, source)
        if name in ENERGY_JOBS:
            require(totals[1] == phase4_energy, f"{name} total energy differs from Phase 4.")
            job["energy_kwh"] = format(totals[1].quantize(ROUNDING), "f")
        else:
            job["duration_totals"] = {
                metric: {"valid_count": totals[index], "total_seconds": totals[index + 1]}
                for metric, index in zip(DURATION_FIELDS, (1, 3, 5))
            }
    report["validation"] = {
        **source, "phase4_energy_kwh": format(phase4_energy, "f"),
        "energy_total_tolerance_kwh": "0",
        "average_rounding": "12 decimal places, round half even",
        "independent_group_comparison": "All keys, counts, sums, metric denominators and rounded means compared to a separate Decimal calculation from the HDFS CSV.",
        "hour_keys": sorted(map(int, reference["hourly_patterns"])),
        "privacy_verified": "Only hashed station keys, dates, hours and numeric aggregates were present; session identifiers were never emitted.",
    }
    report["status"] = "verified"
    return report


def write_reports(directory, report):
    def lines(values, depth=0):
        for key, value in values.items():
            label = "  " * depth + key.replace("_", " ")
            if isinstance(value, dict):
                yield label
                yield from lines(value, depth + 1)
            else:
                yield f"{label}: {value}"

    (directory / "mapreduce_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    header = {key: value for key, value in report.items() if key != "jobs"}
    readable = ["ChargeIQ Hadoop MapReduce report", "", *lines(header)]
    for job in report["jobs"]:
        readable.extend(("", *lines({job["name"]: {key: value for key, value in job.items() if key != "name"}})))
    (directory / "mapreduce_report.txt").write_text("\n".join(readable) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--java", required=True)
    parser.add_argument("--classpath", required=True)
    parser.add_argument("--phase4", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    args = parser.parse_args()
    write_reports(args.output_directory, validate(args))
    print("Verified every Hadoop group against an independent HDFS CSV reference.", flush=True)


if __name__ == "__main__":
    main()