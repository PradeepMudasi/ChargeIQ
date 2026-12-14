"""Focused synthetic checks. Run this file with spark-submit from the repository."""

import csv
from datetime import datetime
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from pyspark.sql import functions as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "spark"))
from preprocessing import (  # noqa: E402
    FIELDS, HEADER, REJECTED_COLUMNS, deduplicate, energy_columns, energy_stats, engineer,
    prepare, read_source, rejected_condition, session_candidates, spark_session,
)


def serial(year, month, day, hour, minute):
    timestamp = datetime(year, month, day, hour, minute)
    return f"{(timestamp - datetime(1899, 12, 30)).total_seconds() / 86400:.5f}"


def record(**overrides):
    values = dict.fromkeys(FIELDS, "")
    values.update(
        mac_address=" SYNTHETIC-DEVICE ", port_number="1", start_date="11/1/2020 1:30",
        start_time_zone="PST", end_date="11/1/2020 1:40", end_time_zone="PST",
        transaction_date="11/1/2020 1:40", total_duration="0:10:00", charging_time="0:05:00",
        energy="6", port_type=" Level, test ", plug_type='Fixture "A"', fee="2.5",
        currency="usd", ghg_savings="2", gasoline_savings="1", latitude="37", longitude="-122",
        user_id="SYNTHETIC-DRIVER", driver_postal_code="SYNTHETIC-POSTAL", event_id="fixture-event",
    )
    values.update(overrides)
    return [values[name] for name in FIELDS]


class PreprocessingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spark = spark_session("ChargeIQ preprocessing tests")
        cls.spark.sparkContext.setLogLevel("ERROR")
        cls.spark.conf.set("spark.sql.shuffle.partitions", "4")
        with TemporaryDirectory() as temp:
            path = Path(temp) / "synthetic.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(HEADER.split(","))
                standard = record()
                daylight = record(port_number="2", start_time_zone="PDT",
                                  total_duration="1:10:00", charging_time="1:20:00")
                numeric = record(
                    port_number="3", event_id="serial-fixture", start_date="6/1/2020 8:00",
                    start_time_zone="UTC", end_date=serial(2020, 6, 1, 1, 10), end_time_zone="PDT",
                    transaction_date=serial(2020, 6, 1, 1, 10),
                )
                gap = record(
                    port_number="4", event_id="gap-fixture", start_date="3/8/2020 1:50",
                    end_date="3/8/2020 3:10", end_time_zone="PDT", transaction_date="3/8/2020 2:15",
                    total_duration="bad",
                )
                unverified = record(
                    port_number="5", event_id="unverified-fixture", start_date="3/8/2020 2:15",
                    end_date=serial(2020, 6, 1, 1, 10), end_time_zone="PDT",
                    transaction_date=serial(2020, 6, 1, 1, 10), charging_time="-1:00:00",
                )
                extended = record(
                    port_number="6", event_id="", start_date="7/1/2020 12:00", start_time_zone="PDT",
                    end_date="7/2/2020 13:02", end_time_zone="PDT", transaction_date="",
                    total_duration="25:00:00", charging_time="0:00:00", energy="0",
                )
                writer.writerows([standard, standard, daylight, numeric, gap, unverified, extended])
                writer.writerows([record(port_number="7", energy=value)
                                  for value in ("NaN", "-1", "infinity", "", "oops")])
                writer.writerow(record(port_number="8", start_date="2/30/2020 1:00"))
                writer.writerow(record(port_number="0"))
                writer.writerow(["bad", "width"])
            raw = read_source(cls.spark, path.as_uri())
            source = energy_columns(prepare(raw)).cache()
            cls.input_stats = energy_stats(source)
            cls.energy_counts = {row["_energy_status"]: row["count"]
                                 for row in source.groupBy("_energy_status").count().collect()}
            candidates = session_candidates(deduplicate(source)).cache()
            cls.unique_stats = energy_stats(candidates)
            rejects = candidates.where(rejected_condition())
            cls.reject_stats = energy_stats(rejects)
            cls.rejects = rejects.select(*REJECTED_COLUMNS).collect()
            output = engineer(candidates.where(~rejected_condition()))
            cls.output_stats = energy_stats(output)
            utc_observed = output.select(
                "*", F.hour("start_utc").alias("start_utc_hour"), F.minute("end_utc").alias("end_utc_minute")
            )
            cls.output = {row.port_number: row for row in utc_observed.collect()}
            cls.schema = output.columns
            candidates.unpersist()
            source.unpersist()

    @classmethod
    def tearDownClass(cls):
        cls.spark.stop()

    def test_exact_duplicate_and_retained_event_reuse(self):
        self.assertEqual(self.input_stats["rows"] - self.unique_stats["rows"], 1)
        self.assertTrue(self.output[1].event_id_reused)
        self.assertTrue(self.output[2].event_id_reused)
        self.assertNotEqual(self.output[1].session_id, self.output[2].session_id)
        self.assertEqual(len({row.session_id for row in self.output.values()}), 6)

    def test_time_zones_excel_serial_and_transitions(self):
        self.assertEqual(self.output[1].start_utc_hour, 9)
        self.assertEqual(self.output[2].start_utc_hour, 8)
        self.assertEqual(self.output[2].timestamp_elapsed_seconds, 4200)
        self.assertEqual(self.output[3].start_utc_hour, 8)
        self.assertEqual(self.output[3].start_local.hour, 1)
        self.assertTrue(self.output[3].end_serial_converted)
        self.assertTrue(self.output[3].transaction_serial_converted)
        self.assertEqual(self.output[3].end_utc_minute, 10)

    def test_ambiguous_gap_missing_and_uncorroborated_values(self):
        self.assertTrue(self.output[1].transaction_dst_ambiguous)
        self.assertIsNone(self.output[1].transaction_utc)
        self.assertTrue(self.output[4].transaction_dst_gap)
        self.assertTrue(self.output[5].start_zone_unverified)
        self.assertIsNone(self.output[5].start_utc)
        self.assertTrue(self.output[5].end_unverified)
        self.assertIsNone(self.output[5].end_local)
        self.assertTrue(self.output[5].transaction_unverified)
        self.assertTrue(self.output[6].transaction_missing)

    def test_duration_anomalies_and_power(self):
        self.assertEqual(self.output[1].idle_duration_seconds, 300)
        self.assertEqual(self.output[1].average_charging_power_kw, 72)
        self.assertTrue(self.output[2].charging_exceeds_connection)
        self.assertIsNone(self.output[2].idle_duration_seconds)
        self.assertIsNone(self.output[2].average_charging_power_kw)
        self.assertTrue(self.output[4].connection_duration_invalid)
        self.assertTrue(self.output[5].charging_duration_invalid)
        self.assertEqual(self.output[6].connection_duration_seconds, 90000)
        self.assertTrue(self.output[6].elapsed_duration_mismatch)
        self.assertIsNone(self.output[6].average_charging_power_kw)

    def test_energy_validation(self):
        self.assertEqual(self.energy_counts, {"valid": 9, "non_finite": 2, "negative": 1,
                                              "missing": 2, "invalid": 1})
        self.assertEqual(self.output[6].energy_kwh, 0)

    def test_calendar_station_and_equipment_features(self):
        row = self.output[1]
        self.assertEqual((row.year, row.month, row.day_of_month, row.day_of_week, row.hour_of_day),
                         (2020, 11, 1, 7, 1))
        self.assertTrue(row.is_weekend)
        self.assertEqual(row.station_id, self.output[2].station_id)
        self.assertNotEqual(row.charging_port_id, self.output[2].charging_port_id)
        self.assertEqual((row.port_type, row.plug_type, row.currency), ("Level, test", 'Fixture "A"', "USD"))

    def test_privacy_and_malformed_record_sanitization(self):
        forbidden = {"user_id", "driver_postal_code", "mac_address", "event_id", "evse_id", "system_serial"}
        self.assertFalse(forbidden.intersection(self.schema))
        self.assertEqual(list(self.rejects[0].asDict()), REJECTED_COLUMNS)
        malformed = [row for row in self.rejects if row.malformed_csv]
        self.assertEqual(len(malformed), 1)
        self.assertEqual(sum(malformed[0]), 1)

    def test_count_and_energy_reconciliation(self):
        self.assertEqual(self.input_stats["rows"], 15)
        self.assertEqual(self.output_stats["rows"], 6)
        self.assertEqual(self.reject_stats["rows"], 8)
        self.assertEqual(self.unique_stats["rows"], self.output_stats["rows"] + self.reject_stats["rows"])
        self.assertEqual(self.unique_stats["energy_kwh"],
                         self.output_stats["energy_kwh"] + self.reject_stats["energy_kwh"])
        self.assertEqual(self.input_stats["energy_kwh"] - self.unique_stats["energy_kwh"], 6)


if __name__ == "__main__":
    unittest.main(verbosity=2)