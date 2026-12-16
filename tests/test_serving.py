"""Offline DuckDB snapshot, query and service regression tests."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from io import StringIO
import json
from pathlib import Path
from shutil import copytree
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import duckdb
from decision_support.model import Baseline
from decision_support.reports import Study
from serving.__main__ import main
from decision_support.ranking import COMPONENTS
from serving.catalog import ARCHIVE, DOCUMENTS, TABLES
from serving.engine import AnalyticalService
from serving.export import canonical_parquet
from serving.snapshot import ServingError, Snapshot, canonical, content_id, digest, expected, metadata, publish
from transport.history import HistoricalAnchor, HistoricalSite, HistoricalSummary

EARLIER = datetime.now(timezone.utc) - timedelta(days=2)


def frame(conn, table, rows, path):
    schema = ", ".join(f'"{name}" {kind}' for name, kind in table.schema)
    conn.execute("DROP TABLE IF EXISTS fixture_table")
    conn.execute(f"CREATE TABLE fixture_table ({schema})")
    if rows:
        placeholders = ", ".join("?" for _ in table.schema)
        conn.executemany(f"INSERT INTO fixture_table VALUES ({placeholders})", [
            [row[name] for name, _ in table.schema] for row in rows])
    conn.execute("COPY fixture_table TO ? (FORMAT PARQUET)", [path.as_posix()])


def inputs():
    baseline = Baseline(2019, "2019-01-01", "2019-12-31", 365, False, 365, 1460, 5, 365,
                        365, 2628000, 2304000, 300, 1)
    candidates = [{
        "cell_id": key, "latitude": 12.5, "longitude": -4.5, "grid_m": 400, "nearby_sites": 1,
        "nearby_sessions": 20, "nearby_energy_kwh": "150.5", "nearby_occupied_port_seconds": 15000,
        "nearest_site_m": 300, "search_radius_m": 800, "nearby_device_observed_days": 45,
        "matched_energy_growth": "0.2", **dict.fromkeys(COMPONENTS, score)
    } for key, score in (("fixture-cell-b", .5), ("fixture-cell-a", .7))]
    summary = HistoricalSummary("2019-01-01", "2019-12-31", 1, 1, 365, 1460, 4, 365, 365, 7200,
                                365, 6500, 300, 7200, 2304000, .09, 1)
    anchor = HistoricalAnchor("Synthetic Depot", "12 Example Road", "Test City", "CA", "US", -4.5, 12.5, ("J1772",))
    site = HistoricalSite("fixture-site", (anchor,), summary, ())
    base = {"version": 1, "archive_start": ARCHIVE[0], "archive_end": ARCHIVE[1], "timezone": "America/Los_Angeles"}
    return {
        "decision_inputs": {**base, "sources": {"fixture": "synthetic"},
                            "baselines": [asdict(baseline)], "candidates": candidates,
                            "default_weights": dict.fromkeys(COMPONENTS, 1)},
        "transport_history": {**base, "sites": [asdict(site)]},
    }


def make_fixture(root):
    stage = root / "stage"
    stage.mkdir(parents=True)
    days = [{"start_date": date(2019, 10, day), "sessions": sessions,
             "total_energy_kwh": Decimal(energy), "average_energy_kwh": Decimal(energy) / sessions}
            for day, sessions, energy in ((3, 2, "13.125"), (1, 1, "12.25"), (2, 2, "10.0"))]
    sites = [dict.fromkeys(TABLES["sites"].names), dict.fromkeys(TABLES["sites"].names)]
    sites[0].update(site_id="fixture-site", latitude=12.5, longitude=-4.5)
    sites[1].update(site_id="outside", latitude=45.0, longitude=30.5)
    rows = {"daily_demand": days, "sites": sites}
    records = {}
    with duckdb.connect(":memory:") as conn:
        for name, dataset in TABLES.items():
            path = stage / expected(name)["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            frame(conn, dataset, rows.get(name, ()), path)
            records[name] = metadata(stage, name, len(rows.get(name, ())), {"basis": "fixture"})
    for name, data in inputs().items():
        path = stage / expected(name)["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(canonical(data))
        records[name] = metadata(stage, name, len(data[DOCUMENTS[name][3]]), {"basis": "fixture"})
    return publish(root, stage, records, now=EARLIER)


class ServingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = TemporaryDirectory()
        cls.fixture = Path(cls.template.name) / "template"
        cls.original = make_fixture(cls.fixture)

    @classmethod
    def tearDownClass(cls):
        cls.template.cleanup()

    def setUp(self):
        workspace = TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name) / "serving"
        copytree(self.fixture, self.root)

    def assert_error(self, code, call, *args, **kwargs):
        with self.assertRaises(ServingError) as caught:
            call(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def new_stage(self):
        stage = self.root / "next"
        copytree(self.root / "snapshots" / self.original["generation"], stage)
        return stage

    def test_date_and_decimal_filters_are_exact(self):
        with AnalyticalService(self.root) as service:
            page = service.query("daily_demand", date_from="2019-10-01", date_to="2019-10-02",
                                 filters={"total_energy_kwh": Decimal("12.250000000000")})
        row, = page.rows
        self.assertEqual(row["start_date"], date(2019, 10, 1))
        self.assertEqual(row["total_energy_kwh"], Decimal("12.250000000000"))
        self.assertIsNone(page.next_offset)
        self.assertEqual(page.data_kind, "archived_observations")

    def test_bounding_box_filters_exact_sites(self):
        with AnalyticalService(self.root) as service:
            page = service.query("sites", bounds=(-6, 10, -3, 15))
            self.assertEqual([row["site_id"] for row in page.rows], ["fixture-site"])
            self.assertEqual(service.query("sites", filters={"observed_devices": None}).rows[0]["site_id"],
                             "fixture-site")

    def test_pagination_and_ties_are_stable(self):
        with AnalyticalService(self.root) as service:
            values = []
            next_offset = 0
            while next_offset is not None:
                page = service.query("daily_demand", sort="sessions", descending=True, limit=1, offset=next_offset)
                values.extend(row["start_date"].day for row in page.rows)
                next_offset = page.next_offset
        self.assertEqual(values, [2, 3, 1])

    def test_validation_rejects_bad_values_and_unregistered_operations(self):
        with AnalyticalService(self.root) as service:
            for dataset, options, code in (
                ("daily_demand", {"date_from": "2019-02-30"}, "invalid_query"),
                ("daily_demand", {"date_from": "2019-10-03", "date_to": "2019-10-01"}, "invalid_query"),
                ("daily_demand", {"filters": {"sessions": True}}, "invalid_query"),
                ("daily_demand", {"filters": {"total_energy_kwh": Decimal("NaN")}}, "invalid_query"),
                ("daily_demand", {"limit": 501}, "invalid_query"),
                ("daily_demand", {"offset": 100001}, "invalid_query"),
                ("daily_demand", {"filters": {"driver_id": "no"}}, "invalid_query"),
                ("forecast_metrics", {"filters": {"evaluation": "future"}}, "invalid_query"),
                ("sites", {"bounds": (179, 0, -179, 3)}, "invalid_query"),
                ("stations", {"sort": "connector_types"}, "invalid_query"),
                ("sites", {"sort": 'site_id"; DROP TABLE a; --'}, "invalid_query"),
                ('sites; DROP TABLE sites', {}, "unknown_dataset"),
            ):
                with self.subTest(dataset=dataset, options=options):
                    self.assert_error(code, service.query, dataset, **options)
            page = service.query("sites", filters={"site_id": "' OR 1=1 --"})
            self.assertEqual(page.rows, ())

    def test_duckdb_cannot_read_an_outside_file(self):
        with AnalyticalService(self.root) as service:
            source, _ = service.snapshot.file_path("daily_demand")
            outside = self.root / "outside.parquet"
            outside.write_bytes(source.read_bytes())
            with self.assertRaises(duckdb.PermissionException):
                service._connection().execute("SELECT * FROM read_parquet(?)", [outside.as_posix()])
            self.assertEqual(len(service.query("daily_demand").rows), 3)

    def test_queries_and_decision_services_have_no_network_or_spark_dependency(self):
        def block(*args, **kwargs):
            raise AssertionError("Offline service attempted a network connection")
        study = Study.load(ROOT / "decision_support/example_study.json")
        with patch("socket.create_connection", side_effect=block), patch("socket.socket.connect", side_effect=block), (
                AnalyticalService(self.root)) as service:
            self.assertEqual(service.query("daily_demand", limit=1).rows[0]["sessions"], 1)
            leading = service.rankings(study=study, limit=1)
            self.assertEqual(leading["page"].rows[0]["cell_id"], "fixture-cell-a")
            self.assertEqual(leading["page"].next_offset, 1)
            self.assertEqual(leading["page"].data_kind, "exploratory_historical_assessment")
            simulations = service.simulate(study)
            self.assertEqual(simulations[0]["data_kind"], "hypothetical_scenario")
            self.assertEqual(simulations[0]["observed_baseline"]["sessions"], 365)

    def test_existing_transportation_service_uses_loaded_catalog_without_http(self):
        record = {"id": 1, "fuel_type_code": "ELEC", "latitude": 12.5, "longitude": -4.5,
                  "station_name": "Synthetic Depot", "street_address": "12 Example Road", "city": "Test City",
                  "state": "CA", "country": "US", "ev_connector_types": ["J1772"]}
        with AnalyticalService(self.root) as service:
            provider = Mock()
            transport = service.transportation(provider, provider)
            item = service.station_history(record)
            self.assertEqual(item["registry_kind"], "external_registry_supplied_by_caller")
            self.assertEqual(item["historical"].match.site_id, "fixture-site")
            self.assertEqual(item["historical"].data_kind, "historical_observations")
            self.assertEqual(transport.catalog.sites[0].site_id, "fixture-site")
            self.assertEqual(provider.mock_calls, [])

    def test_manifest_contains_schema_sources_coverage_and_checksums(self):
        with AnalyticalService(self.root) as service:
            status = service.status(verify=True)
        self.assertEqual(status["status"], "ready")
        self.assertEqual(len(status["datasets"]), 20)
        expected_record = status["datasets"]["daily_demand"]
        self.assertEqual(expected_record["schema"]["start_date"], "DATE")
        self.assertTrue(expected_record["source"].startswith("hdfs:///"))
        self.assertEqual(expected_record["coverage"]["basis"], "fixture")
        self.assertEqual(len(expected_record["sha256"]), 64)

    def test_missing_snapshot_and_partial_dataset_errors(self):
        self.assert_error("missing_snapshot", Snapshot, self.root / "unknown")
        with AnalyticalService(self.root) as service:
            path, _ = service.snapshot.file_path("daily_demand")
            path.unlink()
            self.assert_error("missing_dataset", service.query, "daily_demand")
            self.assertEqual(service.status()["status"], "degraded")
            self.assertEqual(service.query("sites").rows[0]["site_id"], "fixture-site")

    def test_checksum_detects_same_length_edit_after_successful_query(self):
        with AnalyticalService(self.root) as service:
            service.query("daily_demand")
            path, _ = service.snapshot.file_path("daily_demand")
            raw = bytearray(path.read_bytes())
            raw[80] ^= 1
            path.write_bytes(raw)
            self.assert_error("corrupt_dataset", service.query, "daily_demand")

    def test_parquet_schema_and_row_count_are_checked_after_checksum(self):
        for failure in ("schema", "row_count"):
            with self.subTest(failure=failure):
                stage = self.new_stage()
                dataset = "daily_demand"
                path = stage / expected(dataset)["path"]
                with duckdb.connect(":memory:") as conn:
                    path.unlink()
                    conn.execute("COPY (SELECT 1 AS unknown) TO ? (FORMAT PARQUET)", [path.as_posix()])
                records = {**self.original["datasets"], dataset: metadata(stage, dataset, 1, {"basis": "fixture"})}
                if failure == "row_count":
                    source = self.root / "snapshots" / self.original["generation"] / expected(dataset)["path"]
                    path.write_bytes(source.read_bytes())
                    records[dataset] = metadata(stage, dataset, 10, {"basis": "fixture"})
                publish(self.root, stage, records)
                with AnalyticalService(self.root) as service:
                    self.assert_error("schema_mismatch", service.query, dataset)

    def test_stale_versions_age_policy_and_manifest_path_tampering(self):
        self.assert_error("outdated_snapshot", Snapshot, self.root, max_age_hours=24)
        path = self.root / "manifest.json"
        wrong_version = {**self.original, "version": 0}
        path.write_bytes(canonical(wrong_version))
        self.assert_error("outdated_snapshot", Snapshot, self.root)
        broken = json.loads(canonical(self.original))
        broken["datasets"]["daily_demand"]["path"] = "../protected.parquet"
        key = content_id(broken["datasets"])
        path.write_bytes(canonical({**broken, "content_id": key, "generation": key}))
        self.assert_error("schema_mismatch", Snapshot, self.root)

    def test_identical_export_reuses_content_then_recovers_missing_generation_file(self):
        first = self.original
        same = publish(self.root, self.new_stage(), first["datasets"])
        self.assertEqual(same["generation"], first["generation"])
        self.assertEqual(same["content_id"], first["content_id"])
        self.assertNotEqual(same["exported_at"], first["exported_at"])
        stage = self.root / "repair"
        copytree(self.fixture / "snapshots" / first["generation"], stage)
        path, _ = Snapshot(self.root).file_path("daily_demand")
        path.unlink()
        repaired = publish(self.root, stage, first["datasets"])
        self.assertNotEqual(repaired["generation"], first["generation"])
        self.assertEqual(repaired["content_id"], first["content_id"])
        with AnalyticalService(self.root) as service:
            self.assertEqual(len(service.query("daily_demand").rows), 3)

    def test_canonical_parquet_is_byte_identical_for_reordered_source_rows(self):
        path, _ = Snapshot(self.root).file_path("daily_demand")
        reverse = self.root / "reverse.parquet"
        first = self.root / "first.parquet"
        second = self.root / "second.parquet"
        with duckdb.connect(":memory:", config={"threads": "1"}) as writer:
            writer.read_parquet(path.as_posix()).order("start_date DESC").write_parquet(reverse.as_posix())
            canonical_parquet(writer, path, first, TABLES["daily_demand"].key)
            canonical_parquet(writer, reverse, second, TABLES["daily_demand"].key)
        self.assertEqual(digest(first), digest(second))

    def test_old_reader_stays_pinned_when_a_new_generation_is_published(self):
        stage = self.new_stage()
        old = AnalyticalService(self.root)
        self.addCleanup(old.close)
        path = stage / expected("daily_demand")["path"]
        row = {"start_date": date(2019, 12, 1), "sessions": 99, "total_energy_kwh": Decimal("1"),
               "average_energy_kwh": Decimal(".01")}
        with duckdb.connect(":memory:") as conn:
            path.unlink()
            frame(conn, TABLES["daily_demand"], [row], path)
        records = {**self.original["datasets"], "daily_demand": metadata(stage, "daily_demand", 1, {"basis": "fixture"})}
        publish(self.root, stage, records)
        self.assertEqual(len(old.query("daily_demand").rows), 3)
        with AnalyticalService(self.root) as new:
            self.assertEqual(new.query("daily_demand").rows[0]["sessions"], 99)

    def test_cli_exports_json_and_structured_error(self):
        out, error = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(error):
            status = main(["--root", str(self.root), "query", "daily_demand", "--filter", "sessions=1"])
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(out.getvalue())["rows"][0]["total_energy_kwh"], "12.250000000000")
        error = StringIO()
        with redirect_stderr(error):
            status = main(["--root", str(self.root), "query", "daily_demand", "--sort", "arbitrary_sql"])
        self.assertEqual(status, 1)
        self.assertEqual(json.loads(error.getvalue())["error"]["code"], "invalid_query")


if __name__ == "__main__":
    unittest.main()
