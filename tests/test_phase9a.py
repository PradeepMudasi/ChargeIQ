"""Synthetic Phase 9A tests. Run with spark-submit from the repository root."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys
import unittest

from pyspark.sql import functions as F

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / directory) for directory in ("advanced", "spark")]
import anomalies
import geospatial
import historical_profiles as profiles
import occupancy
import station_metadata as stations
from advanced_validation import assert_private_schema
from run_advanced import PUBLISHED, clock_boundaries, output_path
from run_analytics import spark_session


def epoch(year, month, day, hour=0, minute=0):
    return int(datetime(year, month, day, hour, minute, tzinfo=timezone.utc).timestamp())


class AdvancedLocalTests(unittest.TestCase):
    def test_output_paths(self):
        self.assertEqual(output_path(PUBLISHED, "occupancy/hourly"), PUBLISHED + "/occupancy/hourly")
        stage = "/chargeiq/analytics/.phase9a-" + "a" * 32 + "/results"
        self.assertEqual(output_path(stage, "geospatial/sites"), stage + "/geospatial/sites")
        for root, name in ((PUBLISHED, "../raw"), (PUBLISHED + "/..", "occupancy/hourly"),
                           ("/chargeiq/processed", "geospatial/sites"), (stage, "geospatial/sites/../../raw")):
            with self.subTest(root=root, name=name), self.assertRaises(ValueError):
                output_path(root, name)

    def test_private_fields_are_rejected(self):
        assert_private_schema(["station_name", "address", "charging_port_id", "station_id"])
        for name in ("_evse_alias", "user_id", "driver_postal_code", "mac_address", "system_serial", "session_id",
                     "plug_in_event_id"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                assert_private_schema(["station_id", name])


class AdvancedSparkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spark = spark_session("ChargeIQ Phase 9A synthetic tests")
        cls.spark.sparkContext.setLogLevel("ERROR")
        cls.spark.conf.set("spark.sql.shuffle.partitions", "2")

    @classmethod
    def tearDownClass(cls):
        cls.spark.stop()

    def test_station_identity_matches_phase4(self):
        frame = self.spark.createDataFrame([(" ab:12:cd:34:ef:56 ",)], "hardware STRING")
        station = frame.select(stations.station_key(F.trim("hardware"))).first()[0]
        payload = {"value_0": "chargeiq-station-v1", "value_1": "AB:12:CD:34:EF:56"}
        self.assertEqual(station, sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest())
        self.assertNotIn("AB:12", station)

    def test_station_conflict_keeps_coherent_tuple(self):
        schema = ("station_id STRING, station_name STRING, address STRING, city STRING, state STRING, country STRING, "
                  "latitude DOUBLE, longitude DOUBLE")
        anchor = ("a", "Alpha", "1 Fixture St", "Example", "California", "United States", 37.443, -122.154)
        conflict = ("a", "Alternative", "2 Fixture St", "Example", "California", "United States", 37.451, -122.154)
        result = stations.metadata(self.spark.createDataFrame([anchor, anchor, conflict], schema)).first()
        self.assertEqual((result.station_name, result.address, result.name_variants, result.address_variants),
                         ("Alpha", "1 Fixture St", 2, 2))
        self.assertEqual((result.latitude, result.longitude), (37.443, -122.154))
        self.assertFalse(result.geo_eligible)
        self.assertEqual(result.location_quality, "location_conflict")

    def test_coordinate_validation_and_haversine(self):
        rows = self.spark.createDataFrame([(37.44, -122.14), (91.0, -122.14), (0.0, 0.0), (38.0, -122.14), (None, None)],
                                          "lat DOUBLE, lon DOUBLE")
        valid = rows.select(F.coalesce(stations.local_coordinate(F.col("lat"), F.col("lon")), F.lit(False)))
        self.assertEqual([row[0] for row in valid.collect()], [True, False, False, False, False])
        distances = self.spark.range(1).select(
            geospatial.distance_m(F.lit(0.0), F.lit(0.0), F.lit(1.0), F.lit(0.0)),
            geospatial.distance_m(F.lit(37.44), F.lit(-122.14), F.lit(37.44), F.lit(-122.14)),
            geospatial.distance_m(F.lit(None), F.lit(0.0), F.lit(1.0), F.lit(0.0)),
        ).first()
        self.assertAlmostEqual(distances[0], 111195.08, places=2)
        self.assertEqual(distances[1], 0)
        self.assertIsNone(distances[2])

    def test_site_grouping_does_not_chain(self):
        rows = [("a", 37.44, -122.14, "Address A", "Example", "CA", True),
                ("b", 37.44018, -122.14, "Address B", "Example", "CA", True),
                ("c", 37.44036, -122.14, "Address C", "Example", "CA", True)]
        frame = self.spark.createDataFrame(rows, "station_id STRING, latitude DOUBLE, longitude DOUBLE,"
                                          "address STRING, city STRING, state STRING, geo_eligible BOOLEAN")
        mapped = {r.station_id: r.site_id for r in geospatial.station_sites(frame).collect()}
        self.assertEqual(mapped["a"], mapped["b"])
        self.assertNotEqual(mapped["a"], mapped["c"])

    def test_overlap_and_half_open_simultaneous_events(self):
        rows = [("s", "p1", 0, 100), ("s", "p1", 50, 120), ("s", "p1", 120, 140),
                ("s", "p2", 10, 60), ("s", "p3", 60, 110)]
        frame = self.spark.createDataFrame(rows, "station_id STRING, charging_port_id STRING, start_epoch LONG, end_epoch LONG")
        merged = occupancy.merge_ports(frame)
        p1 = merged.where("charging_port_id='p1'").first()
        self.assertEqual((p1.start_epoch, p1.end_epoch, p1.overlapping_intervals, p1.source_port_seconds), (0, 140, 1, 190))
        occupied = occupancy.sweep(merged, "station_id").where("occupied_ports > 0")
        self.assertEqual([tuple(row) for row in occupied.orderBy("start_epoch").select(
            "start_epoch", "end_epoch", "occupied_ports").collect()], [(0, 10, 1), (10, 110, 2), (110, 140, 1)])

    def test_interval_exclusions_and_clipping(self):
        frame = self.spark.createDataFrame([(0, 10), (10, 10), (10, 0), (None, 10), (5, 120)], "lo LONG, hi LONG")
        source = frame.select(F.lit("a").alias("station_id"), F.lit("p").alias("charging_port_id"),
            F.lit(False).alias("elapsed_duration_mismatch"), F.timestamp_seconds("lo").alias("start_utc"),
            F.timestamp_seconds("hi").alias("end_utc"))
        found = {row.interval_status: row for row in occupancy.intervals(source, 10, 100).collect()}
        self.assertEqual(set(found), {"outside_coverage", "zero_length", "reversed", "unverified_endpoint", "included"})
        self.assertEqual((found["included"].start_epoch, found["included"].end_epoch), (10, 100))

    def test_midnight_port_minutes_and_daily_peak(self):
        intervals = self.spark.createDataFrame([("network", None, epoch(2021, 1, 1, 7, 50),
                                                epoch(2021, 1, 1, 8, 10), 2)],
            "scope STRING, station_id STRING, start_epoch LONG, end_epoch LONG, occupied_ports LONG")
        daily = occupancy.daily(occupancy.hourly(intervals)).orderBy("local_date").collect()
        self.assertEqual([(row.local_date, row.occupied_port_seconds, row.peak_occupied_ports) for row in daily],
                         [(date(2020, 12, 31), 1200, 2), (date(2021, 1, 1), 1200, 2)])

    def test_spring_and_fall_timezone_buckets(self):
        spring, fall = date(2020, 3, 8), date(2020, 11, 1)
        for day, size in ((spring, 23), (fall, 25)):
            start, end = clock_boundaries(self.spark, day, day)
            slots = profiles.clock_hours(self.spark, start, end).collect()
            self.assertEqual(len(slots), size)
            self.assertTrue(all(row.local_date == day for row in slots))
            if day == spring:
                self.assertNotIn(2, {row.local_hour for row in slots})
            else:
                self.assertEqual({row.utc_offset_minutes for row in slots if row.local_hour == 1}, {-420, -480})

    def test_profile_distinguishes_local_days_from_repeated_clock_hours(self):
        day = date(2020, 11, 1)
        frame = self.spark.createDataFrame([(day, 7, 1, "a", Decimal(4), 120, 60, 60)],
            "start_date DATE, day_of_week INT, hour_of_day INT, station_id STRING, energy_kwh DECIMAL(24,12), "
            "connection_duration_seconds LONG, charging_duration_seconds LONG, idle_duration_seconds LONG")
        start, end = clock_boundaries(self.spark, day, day)
        slots = profiles.clock_hours(self.spark, start, end)
        segments = self.spark.createDataFrame([("station", "a", epoch(2020, 11, 1, 8), epoch(2020, 11, 1, 10), 1)],
            "scope STRING, station_id STRING, start_epoch LONG, end_epoch LONG, occupied_ports LONG")
        hourly = occupancy.hourly(segments)
        row = profiles.profiles(frame, hourly, occupancy.daily(hourly), slots).where(
            "station_id='a' AND season='all' AND hour=1").first()
        self.assertEqual((row.arrival_sample_days, row.occupancy_sample_hours), (1, 2))
        self.assertEqual((row.average_arrivals_per_observed_day, row.average_observed_occupied_ports), (1, 1))
        self.assertEqual(row.activity_band, "insufficient_coverage")
        self.assertIsNone(row.activity_percentile)

    def test_durations_use_separate_valid_denominators(self):
        frame = self.spark.createDataFrame([(100, 60, 40), (10, 20, None), (None, 0, None)],
            "connection_duration_seconds LONG, charging_duration_seconds LONG, idle_duration_seconds LONG")
        row = frame.agg(*profiles.duration_metrics()).first()
        self.assertEqual((row.valid_connection_count, row.valid_charging_count, row.valid_idle_count), (2, 3, 1))
        self.assertEqual((row.connection_total_seconds, row.charging_total_seconds, row.idle_total_seconds), (110, 80, 40))
        self.assertEqual(row.average_idle_seconds, Decimal(40))

    def test_historical_only_anomalies(self):
        day = date(2020, 1, 6)
        values = [98, 100, 102] * 4 + [200, 0]
        def target(comparison):
            frame = self.spark.createDataFrame([(day + timedelta(weeks=index), count, Decimal(count))
                                                for index, count in enumerate(comparison)],
                "start_date DATE, sessions LONG, total_energy_kwh DECIMAL(24,12)")
            return (anomalies.detect(frame).where((F.col("metric") == "sessions") &
                    (F.col("start_date") == day + timedelta(weeks=12))).first())
        observed = target(values)
        self.assertEqual((observed.classification, observed.reference_median, observed.reference_mad), ("spike", 100, 2))
        self.assertEqual(observed.reference_last_date, day + timedelta(weeks=11))
        self.assertEqual(observed.robust_score, target(values[:-1] + [999]).robust_score)

    def test_exploratory_candidate_scores_gate_inadequate_coverage(self):
        frame = self.spark.createDataFrame([
            ("x", 45, 18.0, 2, 145.0, 104000, 800, 15.0, 18.0),
            ("z", 4, 6.0, 1, 600.0, 3600, 800, None, None),
        ], "cell_id STRING, nearby_device_observed_days INT, nearby_energy_kwh DOUBLE, nearby_sites INT,"
           "nearest_site_m DOUBLE, nearby_occupied_port_seconds LONG, search_radius_m INT,"
           "matched_kwh_2018 DOUBLE, matched_kwh_2019 DOUBLE")
        scores = {r.cell_id: r for r in geospatial.score_candidates(frame, geospatial.DEFAULT_WEIGHTS).collect()}
        self.assertEqual(scores["x"].evidence_status, "scored")
        self.assertTrue(0 < scores["x"].exploratory_score < 1)
        self.assertEqual(scores["z"].evidence_status, "insufficient_evidence")
        self.assertIsNone(scores["z"].exploratory_score)


if __name__ == "__main__":
    unittest.main(verbosity=2)
