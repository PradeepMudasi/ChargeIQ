"""Synthetic tests for forecast chronology, inference and output contracts."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from pyspark.sql import functions as F

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / part) for part in ("forecasting", "spark")]

from availability import available_labels, daily_availability, origin_history, session_revisions
from baselines import baseline_predictions, nonnegative
from data_preparation import calendar_daily, chronological_sets, expanding_folds
from evaluation import metrics, score
from features import FEATURES, build_features
from model_training import GRIDS, fit_model, predict, save_and_verify
from run_forecasting import PUBLISHED, phase8_path
from run_analytics import spark_session

BASE = date(2019, 12, 1)
SOURCE_SCHEMA = "start_date DATE, sessions BIGINT, total_energy_kwh DECIMAL(34,12)"


def completed_same_day(frame):
    return frame.select("start_date", F.col("start_date").alias("completion_date"),
                        F.col("start_date").alias("recorded_end_date"),
                        F.date_add("start_date", 1).alias("available_from"),
                        F.col("sessions").alias("session_count"), F.col("total_energy_kwh").alias("energy_kwh"))


def features_for(frame, end=None, revisions=None):
    if revisions is None:
        revisions = completed_same_day(frame)
    calendar = calendar_daily(frame, end).join(
        daily_availability(revisions).select("start_date", "label_available_from"), "start_date", "left")
    return build_features(calendar, origin_history(calendar, revisions, 28))


class ForecastLocalTests(unittest.TestCase):
    def test_metrics_and_seasonal_improvement(self):
        result = metrics([1, 2, 3], [1, 4, 2])
        self.assertEqual(result["rows"], 3)
        self.assertEqual(result["mae"], 1)
        self.assertAlmostEqual(result["rmse"], (5 / 3) ** 0.5)
        self.assertAlmostEqual(result["r2"], -1.5)
        self.assertAlmostEqual(result["wape_pct"], 50)
        self.assertAlmostEqual(result["bias"], 1 / 3)
        self.assertEqual(score([{"actual_value": 10, "predicted_value": 11, "seasonal_naive": 12}])
                         ["mae_improvement_vs_seasonal_pct"], 50)

    def test_zero_denominators_and_invalid_forecasts(self):
        result = score([{"actual_value": 0, "predicted_value": 0, "seasonal_naive": 0}])
        for metric in ("r2", "wape_pct", "mae_improvement_vs_seasonal_pct"):
            self.assertIsNone(result[metric])
        self.assertEqual(result["mae"], 0)
        with self.assertRaises(ValueError):
            metrics([1], [float("nan")])

    def test_safe_hdfs_paths(self):
        self.assertEqual(phase8_path(PUBLISHED, "test_predictions"), PUBLISHED + "/test_predictions")
        self.assertTrue(phase8_path("/chargeiq/forecasts/.phase8-" + "a" * 32 + "/results",
                                    "models", "sessions", "linear_regression").endswith("/sessions/linear_regression"))
        for args in ((PUBLISHED, "../raw"), ("/chargeiq/analytics/spark", "features"),
                     (PUBLISHED, "models", "../raw", "linear_regression"),
                     (PUBLISHED, "models", "sessions", "../test_predictions"),
                     (PUBLISHED + "/..", "metrics")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                phase8_path(*args)


class ForecastSparkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spark = spark_session("ChargeIQ Phase 8 synthetic tests")
        cls.spark.sparkContext.setLogLevel("ERROR")
        cls.spark.conf.set("spark.sql.shuffle.partitions", "2")
        cls.source = [(BASE + timedelta(days=index), 2 * (index + 1), Decimal(index + 1)) for index in range(72)]
        cls.frame = cls.spark.createDataFrame(cls.source, SOURCE_SCHEMA)
        cls.features = features_for(cls.frame, BASE + timedelta(days=72)).cache()
        cls.features.count()

    @classmethod
    def tearDownClass(cls):
        cls.spark.stop()

    def row(self, features, offset):
        return features.where(features.target_date == BASE + timedelta(days=offset)).first()

    def test_chronological_splits_and_expanding_training(self):
        dates = [date(2017, 12, 31), date(2018, 1, 1), date(2018, 12, 31), date(2019, 1, 1),
                 date(2019, 12, 31), date(2020, 1, 1), date(2020, 12, 31), date(2021, 1, 1)]
        frame = self.spark.createDataFrame([(day, True, day.year < 2021) for day in dates],
                                           "target_date DATE, eligible BOOLEAN, observed BOOLEAN")
        sets = chronological_sets(frame)
        self.assertEqual([sets[key].count() for key in ("training", "validation", "test")], [1, 4, 2])
        for year, training, scoring in expanding_folds(sets):
            self.assertEqual(max(row.target_date for row in training.collect()).year, year - 1)
            self.assertEqual({row.target_date.year for row in scoring.collect()}, {year})

    def test_lag_correctness_and_origin(self):
        row = self.row(self.features, 30)
        self.assertEqual(row.forecast_origin, row.target_date - timedelta(days=1))
        self.assertEqual(row.history_start_date, row.target_date - timedelta(days=28))
        self.assertEqual([row[f"energy_kwh_lag_{lag}"] for lag in (1, 2, 3, 7, 14, 28)],
                         [30, 29, 28, 24, 17, 3])
        self.assertEqual(row.sessions_lag_7, 48)
        self.assertFalse(self.row(self.features, 27).eligible)
        self.assertTrue(self.row(self.features, 28).eligible)

    def test_rolling_windows_exclude_target(self):
        row = self.row(self.features, 30)
        self.assertEqual([row[f"energy_kwh_mean_{days}"] for days in (7, 14, 28)], [27, 23.5, 16.5])
        self.assertAlmostEqual(row.energy_kwh_stddev_7, 2)

    def test_changing_current_and_future_actuals_preserves_features(self):
        changed = [row if index < 30 else (row[0], 1000, Decimal(999)) for index, row in enumerate(self.source)]
        features = features_for(self.spark.createDataFrame(changed, SOURCE_SCHEMA))
        old, new = self.row(self.features, 30), self.row(features, 30)
        for name in FEATURES:
            # Distributed floating-point reductions can change order without changing the source values.
            self.assertAlmostEqual(old[name], new[name], places=12, msg=name)
        self.assertNotEqual(old.total_energy_kwh, new.total_energy_kwh)

    def test_missing_calendar_dates_and_cutoff_null(self):
        frame = self.spark.createDataFrame(self.source[:30] + self.source[31:], SOURCE_SCHEMA)
        features = features_for(frame)
        missing = self.row(features, 30)
        self.assertIsNone(missing.sessions)
        self.assertFalse(missing.observed)
        self.assertFalse(self.row(features, 31).eligible)
        self.assertTrue(self.row(features, 59).eligible)
        target = self.row(self.features, 72)
        self.assertTrue(target.eligible)
        self.assertFalse(target.observed)
        self.assertIsNone(target.total_energy_kwh)
        self.assertEqual(target.energy_kwh_lag_1, 72)

    def test_baseline_correctness_and_nonnegative_policy(self):
        frame = self.features.where(self.features.target_date == BASE + timedelta(days=30))
        row = baseline_predictions(frame, "sessions").first()
        self.assertEqual((row.persistence, row.seasonal_naive, row.moving_average_7), (60, 48, 54))
        values = self.spark.createDataFrame([(-1.25,), (0.0,), (1.75,), (None,)], "value DOUBLE")
        self.assertEqual([row[0] for row in values.select(nonnegative(values.value)).collect()], [0, 0, 1.75, None])

    def test_pipeline_persistence_and_reload(self):
        training = self.features.where("eligible AND observed AND target_date <= DATE '2020-01-20'")
        scoring = self.features.where("eligible AND target_date > DATE '2020-01-20'")
        model, _ = fit_model(training, "sessions", "linear_regression", GRIDS["linear_regression"][0],
                             date(2020, 1, 21))
        values, _ = predict(model, scoring)
        with TemporaryDirectory() as folder:
            result = save_and_verify(model, (Path(folder) / "model").as_uri(), scoring, values)
        self.assertEqual(result["verified_rows"], len(values))
        self.assertTrue(all(value >= 0 for value in values.values()))

    def test_midnight_completion_late_transaction_and_unresolved_end(self):
        day = date(2020, 12, 31)
        records = [
            (day, "2021-01-01 07:59:59", None, "2020-12-31 23:59:59", Decimal(10)),
            (day, "2021-01-01 08:00:00", None, "2021-01-01 00:00:00", Decimal(7)),
            (day, "2021-01-01 07:00:00", "2021-01-01 09:00:00", "2020-12-31 23:00:00", Decimal(11)),
            (day, None, "2021-01-01 08:30:00", "2021-01-01 00:30:00", Decimal(13)),
        ]
        sessions = self.spark.createDataFrame(
            records, "start_date DATE, end STRING, tx STRING, wall STRING, energy_kwh DECIMAL(34,12)",
        ).select("start_date", "energy_kwh", F.col("end").cast("timestamp").alias("end_utc"),
                 F.col("tx").cast("timestamp").alias("transaction_utc"),
                 F.col("wall").cast("timestamp_ntz").alias("end_local"),
                 F.lit("2020-12-31 20:00:00").cast("timestamp").alias("start_utc"),
                 F.lit("2020-12-31 12:00:00").cast("timestamp_ntz").alias("start_local"))
        profile = session_revisions(sessions)
        onset = [row for row in profile.collect() if row.energy_kwh == 7]
        self.assertEqual(onset[0].available_from, date(2021, 1, 2))
        previous = self.spark.createDataFrame([(day - timedelta(days=lag), 1, Decimal(1)) for lag in range(1, 29)],
                                              SOURCE_SCHEMA)
        daily = previous.unionByName(self.spark.createDataFrame([(day, 4, Decimal(41))], SOURCE_SCHEMA))
        features = features_for(daily, date(2021, 1, 2), completed_same_day(previous).unionByName(profile))
        first = features.where("target_date = DATE '2021-01-01'").first()
        second = features.where("target_date = DATE '2021-01-02'").first()
        prior = features.where("target_date = DATE '2020-12-31'").first()
        self.assertEqual((first.energy_kwh_lag_1, first.sessions_lag_1), (10, 1))
        self.assertAlmostEqual(first.energy_kwh_mean_7, 16 / 7)
        self.assertEqual((second.energy_kwh_lag_2, second.sessions_lag_2), (28, 3))
        self.assertEqual((prior.total_energy_kwh, prior.sessions), (41, 4))
        self.assertIsNone(prior.label_available_from)
        self.assertEqual(available_labels(features.where("target_date = DATE '2020-12-31'"),
                                          date(2021, 1, 2)).count(), 0)
        known = daily_availability(profile.where("available_from IS NOT NULL")).select(
            F.col("start_date").alias("target_date"), "label_available_from")
        self.assertEqual(available_labels(known, date(2021, 1, 1)).count(), 0)
        self.assertEqual(available_labels(known, date(2021, 1, 2)).count(), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
