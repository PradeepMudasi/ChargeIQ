"""Parse processed CSV and aggregate sessions with Spark's pair RDD API."""

import csv
from collections import Counter
from datetime import date
from operator import add

from mapper import COLUMNS, INDEX, InvalidRecord, duration_payload, energy_units, group_key
from reducer import final_values

ENERGY_GROUPS = ("station_energy", "daily_demand", "hourly_patterns")


def parse(line):
    """Read a single Phase 4 record. Essential fields fail without exposing a source row."""
    try:
        row = next(csv.reader([line], strict=True))
        if len(row) != len(COLUMNS) or "\ufffd" in line:
            raise ValueError("Incorrect processed CSV record shape.")
        station = group_key(row[INDEX["station_id"]], "station_id")
        day = date.fromisoformat(group_key(row[INDEX["start_date"]], "start_date"))
        hour = int(group_key(row[INDEX["hour_of_day"]], "hour_of_day"))
        energy = energy_units(row[INDEX["energy_kwh"]])
        durations = duration_payload(row, Counter())
        return (station, day, hour, energy, durations)
    except (csv.Error, InvalidRecord, ValueError):
        raise ValueError("Invalid required field or quoting in processed CSV.") from None


def add_fields(left, right):
    return tuple(map(add, left, right))


def energy_pairs(session):
    return [((name, key), (1, session[3])) for name, key in zip(ENERGY_GROUPS, session[:3])]


def aggregate(records, partitions):
    energy = records.flatMap(energy_pairs).reduceByKey(add_fields, partitions)
    durations = records.map(lambda row: (row[0], row[4])).aggregateByKey(
        (0,) * 7, add_fields, add_fields, partitions,
    )
    return energy, durations


def read_records(context, path):
    return context.textFile(path).map(lambda line: parse(line) if line else None).filter(lambda row: row is not None)


def collect_rollups(energy, durations):
    from decimal import Decimal

    outputs = {name: [] for name in (*ENERGY_GROUPS, "station_duration")}
    for (name, key), payload in energy.take(10001):
        count, total, mean = final_values(2, payload)
        outputs[name].append((key, count, Decimal(total), Decimal(mean)))
    if sum(map(len, outputs.values())) > 10000:
        raise ValueError("RDD energy results exceeded the aggregate collection limit.")
    for station, payload in durations.take(1001):
        values = final_values(7, payload)
        outputs["station_duration"].append((station, *values[:7], *(Decimal(v) if v else None for v in values[7:])))
    if len(outputs["station_duration"]) > 1000:
        raise ValueError("RDD duration results exceeded the aggregate collection limit.")
    return outputs
