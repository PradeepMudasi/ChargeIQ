"""Hadoop Streaming mapper for the verified ChargeIQ analytical CSV."""

import argparse
from collections import Counter
import csv
from datetime import date
import json
from pathlib import Path
import re
import sys

COLUMNS = json.loads(Path(__file__).with_name("sessions_csv_schema.json").read_text(encoding="utf-8"))
INDEX = {name: index for index, name in enumerate(COLUMNS)}
ENERGY_SCALE = 10**12
STATION_KEY = re.compile(r"[0-9a-f]{64}")
ENERGY = re.compile(r"([0-9]{1,12})(?:\.([0-9]{1,12}))?")
SECONDS = re.compile(r"[0-9]{1,19}")
JOBS = {
    "station_energy": (2, "station_id"),
    "daily_demand": (2, "start_date"),
    "hourly_patterns": (2, "hour_of_day"),
    "station_duration": (7, "station_id"),
}


class InvalidRecord(Exception):
    """A named Hadoop counter, without the values from the rejected record."""


def energy_units(value):
    match = ENERGY.fullmatch(value)
    if match is None:
        raise InvalidRecord("InvalidEnergy")
    whole, fraction = match.groups()
    return int(whole) * ENERGY_SCALE + int((fraction or "").ljust(12, "0"))


def group_key(value, column):
    if column == "station_id" and STATION_KEY.fullmatch(value):
        return value
    if column == "start_date":
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
    if column == "hour_of_day" and re.fullmatch(r"(?:[01]?[0-9]|2[0-3])", value):
        return f"{int(value):02d}"
    raise InvalidRecord("InvalidGroupingKey")


def duration_value(value, label, counters):
    if not value:
        counters[f"Missing{label}Duration"] += 1
        return None
    if not SECONDS.fullmatch(value) or int(value) > 2**63 - 1:
        counters[f"Invalid{label}Duration"] += 1
        return None
    return int(value)


def duration_payload(row, counters):
    connection = duration_value(row[INDEX["connection_duration_seconds"]], "Connection", counters)
    charging = duration_value(row[INDEX["charging_duration_seconds"]], "Charging", counters)
    idle = duration_value(row[INDEX["idle_duration_seconds"]], "Idle", counters)
    if connection is not None and charging is not None and charging > connection:
        counters["ChargingExceedsConnection"] += 1
    if row[INDEX["elapsed_duration_mismatch"]] == "true":
        counters["ElapsedDurationMismatch"] += 1
    if idle is not None and (connection is None or charging is None or idle != connection - charging):
        counters["InconsistentIdleDuration"] += 1
        idle = None
    values = (connection, charging, idle)
    return (1, *(part for value in values for part in (int(value is not None), value or 0)))


def mapper_records(lines, job, counters):
    width, key_column = JOBS[job]
    for line in lines:
        counters["RowsRead"] += 1
        try:
            if "\ufffd" in line:
                raise InvalidRecord("MalformedCsv")
            row = next(csv.reader([line], strict=True))
            if len(row) != len(COLUMNS):
                raise InvalidRecord("MalformedCsv")
            key = group_key(row[INDEX[key_column]], key_column)
            values = (1, energy_units(row[INDEX["energy_kwh"]])) if width == 2 else duration_payload(row, counters)
        except csv.Error:
            counters["MalformedCsv"] += 1
            continue
        except InvalidRecord as error:
            counters[str(error)] += 1
            continue
        counters["RowsEmitted"] += 1
        yield key, values


def write_records(records, output):
    for key, values in records:
        print(key, *values, sep="\t", file=output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=JOBS)
    job = parser.parse_args().job
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    counters = Counter()
    write_records(mapper_records(sys.stdin, job, counters), sys.stdout)
    for name, count in sorted(counters.items()):
        print(f"reporter:counter:ChargeIQ,{name},{count}", file=sys.stderr)


if __name__ == "__main__":
    main()