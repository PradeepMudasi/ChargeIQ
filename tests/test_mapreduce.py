"""Synthetic tests for the ChargeIQ Hadoop Streaming programs."""

from collections import Counter
import csv
from io import StringIO
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hadoop" / "mapreduce"))
from mapper import COLUMNS, mapper_records, write_records
from reducer import aggregate


STATION = "a" * 64


def fixture(**overrides):
    values = dict.fromkeys(COLUMNS, "")
    values.update(
        station_id=STATION, start_date="2020-11-01", hour_of_day="1",
        start_local="2020-11-01T01:30:00", energy_kwh="1.200000000001",
        connection_duration_seconds="600", charging_duration_seconds="300",
        idle_duration_seconds="300", elapsed_duration_mismatch="false",
        port_type="Fixture, test", plug_type='Adapter "A"',
    )
    values.update(overrides)
    stream = StringIO()
    csv.writer(stream).writerow([values[name] for name in COLUMNS])
    return stream.getvalue()


def encoded(records):
    output = StringIO()
    write_records(records, output)
    return output.getvalue().splitlines(keepends=True)


class StreamingTests(unittest.TestCase):
    def test_mapper_csv_order_quotes_and_nulls(self):
        counts = Counter()
        records = list(mapper_records([fixture()], "station_energy", counts))
        self.assertEqual(records, [(STATION, (1, 1200000000001))])
        self.assertEqual(counts, {"RowsRead": 1, "RowsEmitted": 1})

    def test_malformed_records_and_invalid_required_values(self):
        counts = Counter()
        inputs = ['"unclosed\n', "wrong,width\n", "\ufffd\n", fixture(energy_kwh=""),
                  fixture(energy_kwh="NaN"), fixture(station_id="wrong"), fixture()]
        rows = list(mapper_records(inputs, "station_energy", counts))
        self.assertEqual(len(rows), 1)
        self.assertEqual(counts, {"RowsRead": 7, "RowsEmitted": 1, "MalformedCsv": 3,
                                  "InvalidEnergy": 2, "InvalidGroupingKey": 1})

    def test_day_and_hour_keys(self):
        rows = [fixture(hour_of_day="0"), fixture(hour_of_day="23"),
                fixture(start_date="2020-02-29", hour_of_day="24"),
                fixture(start_date="2020-02-30", hour_of_day="9")]
        daily = list(mapper_records(rows, "daily_demand", Counter()))
        hourly = list(mapper_records(rows, "hourly_patterns", Counter()))
        self.assertEqual([key for key, _ in daily], ["2020-11-01", "2020-11-01", "2020-02-29"])
        self.assertEqual([key for key, _ in hourly], ["00", "23", "09"])

    def test_energy_reducer_preserves_twelve_decimal_places(self):
        result = list(aggregate([f"{STATION}\t1\t1000000000001\n", f"{STATION}\t1\t2000000000002\n"],
                                "station_energy"))
        self.assertEqual(result, [(STATION, (2, "3.000000000003", "1.500000000002"))])

    def test_combiner_is_associative_for_both_payloads(self):
        rows = [fixture(), fixture(energy_kwh="0.000000000003"),
                fixture(charging_duration_seconds="900", idle_duration_seconds="")]
        for job in ("daily_demand", "station_duration"):
            with self.subTest(job=job):
                records = list(mapper_records(rows, job, Counter()))
                direct = list(aggregate(sorted(encoded(records)), job))
                partials = [combined for part in (records[:1], records[1:])
                            for combined in aggregate(sorted(encoded(part)), job, combine=True)]
                self.assertEqual(list(aggregate(sorted(encoded(partials)), job)), direct)

    def test_duration_denominators_include_individually_valid_values(self):
        counts = Counter()
        rows = [fixture(), fixture(charging_duration_seconds="900", idle_duration_seconds=""),
                fixture(connection_duration_seconds="", charging_duration_seconds="0",
                        idle_duration_seconds="", elapsed_duration_mismatch="true")]
        records = mapper_records(rows, "station_duration", counts)
        result = list(aggregate(encoded(records), "station_duration"))
        self.assertEqual(result, [(STATION, (3, 2, 1200, 3, 1200, 1, 300,
                                             "600.000000000000", "400.000000000000", "300.000000000000"))])
        self.assertEqual(counts["ChargingExceedsConnection"], 1)
        self.assertEqual(counts["ElapsedDurationMismatch"], 1)
        self.assertEqual(counts["MissingConnectionDuration"], 1)
        self.assertEqual(counts["MissingIdleDuration"], 2)

    def test_invalid_durations_and_null_averages(self):
        counts = Counter()
        records = mapper_records([fixture(connection_duration_seconds="-1", charging_duration_seconds="bad",
                                          idle_duration_seconds="0")], "station_duration", counts)
        result = list(aggregate(encoded(records), "station_duration"))
        self.assertEqual(result, [(STATION, (1, 0, 0, 0, 0, 0, 0, "", "", ""))])
        self.assertEqual(counts["InvalidConnectionDuration"], 1)
        self.assertEqual(counts["InvalidChargingDuration"], 1)
        self.assertEqual(counts["InconsistentIdleDuration"], 1)

    def test_empty_and_single_input(self):
        self.assertEqual(list(mapper_records([], "hourly_patterns", Counter())), [])
        self.assertEqual(list(aggregate([], "hourly_patterns")), [])
        self.assertEqual(list(aggregate(["00\t1\t0\n"], "hourly_patterns")), [("00", (1, "0.000000000000",
                                                                                      "0.000000000000"))])

    def test_reducer_rejects_malformed_intermediate_data(self):
        for line in ("0\t1\n", "0\tnegative\t1\n", "0\t1\t-1\n"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                list(aggregate([line], "hourly_patterns"))


if __name__ == "__main__":
    unittest.main(verbosity=2)