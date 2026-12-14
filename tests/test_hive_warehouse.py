"""Synthetic tests for the ChargeIQ Hive validation and output safeguards."""

from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "hive"))
from run_warehouse import OUTPUTS, PUBLISHED, compile_queries, output_path, publish, table_metadata
from validation import (
    check_moving, check_probe, check_ranking, compare_groups, parse_tsv, validate_partitions,
)


class HiveWarehouseTests(unittest.TestCase):
    def test_tsv_types_nulls_and_width(self):
        rows = parse_tsv("technology", ["\\N\tJ1772\t9\t12.340000000001\n"])
        self.assertEqual(rows, [{"port_type": None, "plug_type": "J1772", "sessions": 9,
                                 "total_energy_kwh": Decimal("12.340000000001")}])
        for line in ("J1772\t1\t2", "A\tB\t3\tNaN"):
            with self.assertRaises(ValueError):
                parse_tsv("technology", [line])

    def test_reconciliation_compares_group_keys_and_exact_totals(self):
        hive = parse_tsv("hourly_patterns", ["0\t2\t1.234567890123\t0.617283945062\n"])
        mr = parse_tsv("hourly_patterns", ["00\t2\t1.234567890123\t0.617283945061\n"], True)
        self.assertEqual(compare_groups("hourly_patterns", hive, mr), 1)
        for change in ({"start_hour": 1}, {"sessions": 3}, {"total_energy_kwh": Decimal("1.234567890124")},
                       {"average_energy_kwh": Decimal("0.617283945059")}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                compare_groups("hourly_patterns", [{**hive[0], **change}], mr)

    def test_duration_denominators_and_null_average_formats(self):
        station = "a" * 64
        hive = parse_tsv("station_duration", [f"{station}\t2\t2\t900\t1\t500\t0\t0\t450\t500\t\\N\n"])
        mr = parse_tsv("station_duration", [f"{station}\t2\t2\t900\t1\t500\t0\t0\t450\t500\t\n"], True)
        self.assertEqual(compare_groups("station_duration", hive, mr), 1)
        with self.assertRaises(ValueError):
            compare_groups("station_duration", [{**hive[0], "valid_idle_count": 1}], mr)

    def test_external_schema_and_purge_guard(self):
        expected = {"start_local": "timestamp", "energy_kwh": "decimal(24,12)", "year": "int", "month": "int"}
        lines = ["start_local\t timestamp", "energy_kwh\tdecimal(24,12)", "# Partition Information",
                 "year\tint", "month\tint", "Table Type:\t EXTERNAL_TABLE",
                 "Location:\t hdfs://localhost:19000/chargeiq/processed/sessions_parquet",
                 "\texternal.table.purge\tfalse", "SerDe Library: ParquetHiveSerDe"]
        self.assertEqual(table_metadata(lines, expected)["partition_columns"], ["year", "month"])
        for change in (["user_id\tstring"], [line.replace("false", "true") for line in lines]):
            result = lines + change if len(change) == 1 else change
            with self.assertRaises(ValueError):
                table_metadata(result, expected)

    def test_parquet_timestamp_and_decimal_probe(self):
        reference = {"rows": 2, "utc": 1, "local": 2, "energy_rows": 2, "kwh": Decimal("4.123456789012"),
                     "local_mismatches": 0, "first_utc": "2020-12-01 12:00:00", "last_utc": "2020-12-01 12:00:00"}
        line = "2\t1\t2\t2\t4.123456789012\t0\t2020-12-01 12:00:00\t2020-12-01 12:00:00"
        self.assertTrue(check_probe([line], reference)["matched_phase4_csv"])
        with self.assertRaises(ValueError):
            check_probe([line.replace("12:00", "13:00")], reference)

    def test_partition_registration_and_pruning(self):
        months = [f"{year}-{month:02}" for year in range(2011, 2021)
                  for month in range(7 if year == 2011 else 1, 13)]
        parts = [f"year={key[:4]}/month={int(key[5:])}" for key in months]
        listing = "\n".join(f"drwx------ /chargeiq/processed/sessions_parquet/{part}" for part in parts)

        def plan(keys):
            return [json.dumps({"input_tables": [], "input_partitions": [
                {"partitionName": "chargeiq@charging_sessions@" + part} for part in keys
            ]})]

        meta = {"partitions": parts, "dependencies_all": plan(parts),
                "dependencies_filtered": plan([parts[-1]]),
                "explain_all": ["TableScan"], "explain_filtered": ["TableScan"]}
        self.assertEqual(validate_partitions(meta, listing, months)["filtered_input_partitions"], 1)
        with self.assertRaises(ValueError):
            validate_partitions({**meta, "dependencies_filtered": plan(parts[-2:])}, listing, months)

    def test_dense_ranking_ties(self):
        energy = [
            {"station_id": "a" * 64, "sessions": 3, "total_energy_kwh": Decimal("4")},
            {"station_id": "b" * 64, "sessions": 1, "total_energy_kwh": Decimal("4")},
            {"station_id": "c" * 64, "sessions": 3, "total_energy_kwh": Decimal("3")},
        ]
        ranks = [{**energy[0], "energy_rank": 1, "session_rank": 1},
                 {**energy[1], "energy_rank": 1, "session_rank": 2},
                 {**energy[2], "energy_rank": 2, "session_rank": 1}]
        check_ranking(energy, ranks)
        with self.assertRaises(ValueError):
            check_ranking(energy, [{**ranks[0], "session_rank": 2}, *ranks[1:]])

    def test_moving_average_keeps_unobserved_day_null(self):
        daily = [{"start_date": date(2020, 12, 1), "sessions": 2, "total_energy_kwh": Decimal("10")},
                 {"start_date": date(2020, 12, 3), "sessions": 4, "total_energy_kwh": Decimal("22")}]
        moving = parse_tsv("daily_moving_average", [
            "2020-12-01\t2\t10\t1\t1\t0\t2\t10",
            "2020-12-02\t\\N\t\\N\t2\t1\t1\t2\t10",
            "2020-12-03\t4\t22\t3\t2\t1\t3\t16",
        ])
        self.assertEqual(check_moving(daily, moving), 1)
        moving[1]["sessions"] = 0
        with self.assertRaises(ValueError):
            check_moving(daily, moving)

    def test_publication_replaces_only_allowlisted_paths_and_rolls_back(self):
        stage = "/chargeiq/analytics/.phase6-" + "b" * 32
        unrelated = PUBLISHED + "/prior_experiment"

        class MemoryHdfs:
            def __init__(self, fail_at=None):
                self.fail_at = fail_at
                self.directories = {unrelated: 99}
                for name in OUTPUTS:
                    self.directories[output_path(stage, name)] = 5
                    self.directories[output_path(PUBLISHED, name)] = 3

            def fs(self, operation, *args, allow_missing=False):
                if operation == "-mkdir":
                    return ""
                if operation == "-ls":
                    return "d" if args[-1] in self.directories else ""
                if operation == "-mv":
                    source, target = args
                    if source == self.fail_at:
                        self.fail_at = None
                        raise OSError("Synthetic publish failure.")
                    if target in self.directories:
                        raise AssertionError("Attempt to overwrite a directory by rename.")
                    self.directories[target] = self.directories.pop(source)
                    return ""
                if operation == "-du":
                    return "\n".join(
                        f"{self.directories[path]} {self.directories[path]} {path}" for path in args[1:]
                    )
                raise AssertionError(operation)

        sizes = {name: {"logical_bytes": 5, "hdfs_storage_bytes": 5} for name in OUTPUTS}
        success = MemoryHdfs()
        publish(success, stage, sizes)
        self.assertEqual(success.directories[unrelated], 99)
        self.assertTrue(all(success.directories[output_path(PUBLISHED, name)] == 5 for name in OUTPUTS))

        failed = MemoryHdfs(fail_at=output_path(stage, OUTPUTS[3]))
        original = failed.directories.copy()
        with self.assertRaises(OSError):
            publish(failed, stage, sizes)
        self.assertEqual(failed.directories, original)

    def test_output_sandbox_and_query_allowlist(self):
        stage = "/chargeiq/analytics/.phase6-" + "a" * 32
        self.assertEqual(output_path(PUBLISHED, "overall"), PUBLISHED + "/overall")
        self.assertIn(stage + "/station_summary", compile_queries(stage, 47))
        for root, name in ((stage, "../raw"), ("/chargeiq/processed", "overall"),
                           (PUBLISHED + "/../mapreduce", "overall"), (stage + "/..", "overall")):
            with self.subTest(root=root, name=name), self.assertRaises(ValueError):
                output_path(root, name)


if __name__ == "__main__":
    unittest.main(verbosity=2)