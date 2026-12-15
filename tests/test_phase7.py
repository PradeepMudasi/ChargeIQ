"""Synthetic checks for Phase 7. Run with spark-submit to include Spark integration."""

import csv
from datetime import date
from decimal import Decimal
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / part) for part in ("benchmarks", "spark", "hadoop/mapreduce")]

from dataframe_analytics import analytics as dataframe_analytics
from mapper import COLUMNS
from phase7_io import BENCHMARK_ROOT, SPARK_OUTPUT, benchmark_path, output_path, stage_path
from phase7_validation import aggregate_rows, compare, conform, reference
from rdd_analytics import aggregate, collect_rollups, parse, read_records
from run_analytics import spark_session
from run_benchmarks import schedule, statistics, timed_trial, validate_result
from spark_workload import deterministic_order, fixed_decimal, projected_subset
from sql_analytics import analytics as sql_analytics
from station_streaming import aggregate as streaming_aggregate, parse as streaming_parse

A, B = "a" * 64, "b" * 64
DAY = date(2020, 1, 3)
SOURCE_SCHEMA = (
    "station_id STRING, charging_port_id STRING, start_date DATE, year INT, month INT, hour_of_day INT, "
    "is_weekend BOOLEAN, energy_kwh DECIMAL(24,12), connection_duration_seconds BIGINT, "
    "charging_duration_seconds BIGINT, idle_duration_seconds BIGINT, port_type STRING, plug_type STRING"
)
SOURCE = [
    (A, "port-a", DAY, 2020, 1, 9, False, Decimal("0.000000000001"), 10, 0, 10, 'Level "A", test', "X"),
    (A, "port-a", DAY, 2020, 1, 9, False, Decimal("0.000000000002"), 0, 3, None, 'Level "A", test', "X"),
    (B, "port-b", date(2020, 1, 5), 2020, 1, 15, True, Decimal("1.000000000000"),
     None, 4, 0, None, "X"),
]


def processed_line(row):
    ordered = dict(zip((field.split()[0] for field in SOURCE_SCHEMA.split(", ")), row))
    ordered["energy_kwh"] = format(ordered["energy_kwh"], "f")
    # The processed CSV has 49 slots, including optional fields absent from this fixture.
    output = StringIO()
    csv.writer(output).writerow([ordered.get(column) for column in COLUMNS])
    return output.getvalue().rstrip("\r\n")


class Phase7LocalTests(unittest.TestCase):
    def test_rdd_parser_quoted_fields_and_duration_validity(self):
        self.assertEqual(parse(processed_line(SOURCE[0])), (A, DAY, 9, 1, (1, 1, 10, 1, 0, 1, 10)))
        self.assertEqual(parse(processed_line(SOURCE[1]))[-1], (1, 1, 0, 1, 3, 0, 0))
        self.assertEqual(parse(processed_line(SOURCE[2]))[-1], (1, 0, 0, 1, 4, 0, 0))
        with self.assertRaisesRegex(ValueError, "Invalid required field"):
            parse('"malformed,row')

    def test_cross_engine_compares_all_keys_and_exact_energy(self):
        lines = [f"{A}\t2\t0.000000000003\t0.000000000002", f"{B}\t1\t1.000000000000\t1"]
        expected = reference("station_energy", lines, mapreduce=True)
        actual = [dict(row) for row in expected]
        actual[0]["average_energy_kwh"] -= Decimal("0.000000000001")
        self.assertEqual(compare("station_energy", actual, expected, "fixture"), 2)
        with self.assertRaisesRegex(ValueError, "group keys"):
            compare("station_energy", actual[:1], expected, "fixture")
        actual[0]["total_energy_kwh"] += Decimal("0.000000000001")
        with self.assertRaisesRegex(ValueError, "total_energy_kwh"):
            compare("station_energy", actual, expected, "fixture")
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            compare("station_energy", expected + expected[:1], expected, "fixture")

    def test_benchmark_csv_and_streaming_fixed_point(self):
        self.assertEqual(streaming_parse(f"{A},999999999999.000000000001"), (A, (1, 999999999999000000000001)))
        self.assertEqual(list(streaming_aggregate([f"{A}\t1\t1", f"{A}\t1\t2"])), [(A, (2, 3))])
        with self.assertRaisesRegex(ValueError, "Invalid benchmark"):
            streaming_parse(f'{A},"0.000000000001"')
        with self.assertRaisesRegex(ValueError, "exact energy"):
            validate_result(f"{A}\t2\t0.000000000001", [(A, 2, "0.000000000003")])

    def test_benchmark_timer_includes_validation_and_excludes_warmups_from_statistics(self):
        times = iter((2, 5, 9))
        dataset = {"sessions": 2, "input_bytes": 160, "output_groups": 1,
                   "expected_groups": [(A, 2, "0.000000000003")]}
        row = timed_trial("rdd", 50000, 1, dataset, dict, lambda: f"{A}\t2\t0.000000000003",
                          clock=lambda: next(times))
        self.assertEqual((row["client_seconds"], row["wall_seconds"], row["records_per_second"]), (3, 7, 2 / 7))
        second = {**row, "wall_seconds": 9, "records_per_second": 2 / 9}
        warmup = {**row, "warmup": True, "wall_seconds": 25}
        failed = {**row, "status": "failed", "wall_seconds": 99}
        summary = statistics([row, second, warmup, failed])["rdd"]["50000"]
        self.assertEqual((summary["measured_trials"], summary["verified_warmups"], summary["failed_trials"]), (2, 1, 1))
        self.assertEqual((summary["min_seconds"], summary["median_seconds"], summary["max_seconds"]), (7, 8, 9))
        self.assertEqual(len(list(schedule(3))), 40)

    def test_allowlisted_output_paths(self):
        token = "1" * 32
        stage = stage_path(BENCHMARK_ROOT, token)
        self.assertEqual(benchmark_path(stage, "inputs", "50000"), stage + "/inputs/50000")
        self.assertEqual(output_path(SPARK_OUTPUT, "sql", "station_energy"), SPARK_OUTPUT + "/sql/station_energy")
        for root, engine, name in (
            ("/chargeiq/processed", "sql", "station_energy"), (SPARK_OUTPUT, "../hive", "station_energy"),
            (SPARK_OUTPUT, "sql", "../station_energy"), (SPARK_OUTPUT + "/../spark", "sql", "station_energy"),
        ):
            with self.subTest(root=root, engine=engine, name=name), self.assertRaises(ValueError):
                output_path(root, engine, name)
        with self.assertRaises(ValueError):
            benchmark_path(stage, "inputs", "../../processed")
        with self.assertRaises(ValueError):
            stage_path("/chargeiq/processed", token)


class Phase7SparkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spark = spark_session("ChargeIQ Phase 7 synthetic tests")
        cls.spark.sparkContext.setLogLevel("ERROR")
        cls.source = cls.spark.createDataFrame(SOURCE, SOURCE_SCHEMA)
        cls.frames = dataframe_analytics(cls.source)

    @classmethod
    def tearDownClass(cls):
        cls.spark.stop()

    def rows(self, name):
        return aggregate_rows(conform(name, self.frames[name]))

    def test_dataframe_totals_null_technology_and_metric_denominators(self):
        overall, = self.rows("overall")
        self.assertEqual((overall["sessions"], overall["total_energy_kwh"]), (3, Decimal("1.000000000003")))
        durations = {row["station_id"]: row for row in self.rows("station_duration")}
        self.assertEqual([durations[A][f"valid_{metric}_count"] for metric in ("connection", "charging", "idle")],
                         [2, 2, 1])
        self.assertEqual(durations[A]["average_charging_seconds"], Decimal("1.5"))
        self.assertEqual(durations[A]["average_idle_seconds"], Decimal("10"))
        self.assertIsNone(durations[B]["average_idle_seconds"])
        self.assertEqual(durations[B]["idle_total_seconds"], 0)
        self.assertEqual({row["port_type"] for row in self.rows("technology")}, {None, 'Level "A", test'})

    def test_sql_matches_dataframe_and_window_preserves_missing_dates(self):
        for name, sql in sql_analytics(self.source).items():
            with self.subTest(dataset=name):
                compare(name, aggregate_rows(conform(name, sql)), self.rows(name), "SQL vs DataFrame")
        gap = next(row for row in self.rows("daily_moving_average") if row["calendar_date"].day == 4)
        self.assertIsNone(gap["sessions"])
        self.assertEqual((gap["calendar_days_in_window"], gap["observed_days_in_window"],
                          gap["unobserved_days_in_window"], gap["average_sessions_per_observed_day"]), (2, 1, 1, 2))

    def test_rdd_aggregates_across_partitions(self):
        context = self.spark.sparkContext
        for file in (ROOT / "spark" / "rdd_analytics.py", *(ROOT / "hadoop" / "mapreduce" / name for name in
                       ("mapper.py", "reducer.py", "sessions_csv_schema.json"))):
            context.addPyFile(str(file))
        with TemporaryDirectory() as folder:
            source_path = Path(folder) / "sessions.csv"
            source_path.write_text("\n".join(map(processed_line, SOURCE)) + "\n", encoding="utf-8")
            records = read_records(context, source_path.as_uri()).repartition(2)
            results = collect_rollups(*aggregate(records, 2))
        for name, rows in results.items():
            expected = self.rows(name)
            actual = [dict(zip(expected[0].keys(), row)) for row in rows]
            compare(name, actual, expected, "RDD vs DataFrame")

    def test_nested_deterministic_subsets_and_decimal_format(self):
        source = self.spark.createDataFrame(
            [("c", A, Decimal("999999999999.000000000001")), ("a", B, Decimal("0.000000000001")),
             ("b", A, Decimal("0"))], "session_id STRING, station_id STRING, energy_kwh DECIMAL(24,12)")
        expected = [(B, Decimal("0.000000000001")), (A, Decimal("0"))]
        for partitions in (1, 3):
            ordered = deterministic_order(source.repartition(partitions))
            self.assertCountEqual([tuple(row) for row in projected_subset(ordered, 2).collect()], expected)
            self.assertEqual([tuple(row) for row in projected_subset(ordered, 1).collect()], expected[:1])
        formatted = [row[0] for row in source.orderBy("session_id").select(fixed_decimal("energy_kwh")).collect()]
        self.assertEqual(formatted, ["0.000000000001", "0.000000000000", "999999999999.000000000001"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
