"""Offline workflow, resilience, and boundary checks for the versioned API."""

from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import asdict
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import socket
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.runtime import Settings, TimedBudget
from serving.catalog import DEFAULT_ROOT
from serving.snapshot import content_id
from test_backend import (API, DRIVE, ENGINEERING, INFRA, INTEL, JOURNEY, REPORTS, ApiTestCase,
                          disabled_network, forbidden_socket, read_json, study)
from test_serving import make_fixture
from test_transport import KEY, PLACE, STATION, response
from transport.http import ProviderError
from transport.nlr import NlrClient
from transport.ors import OrsClient
from transport.scenario import synthetic_journey
from transport.vehicle import EXAMPLE_VEHICLES


class BoundaryTests(ApiTestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name) / "snapshot"
        make_fixture(cls.root)

    def setUp(self):
        self.enter_context(disabled_network())
        self.settings = Settings(snapshot_root=self.root, reports_root=self.root,
                                 cors_origins=("http://localhost:5173",))
        self.client = self.enter_context(TestClient(create_app(self.settings, providers={})))

    def test_offline_documentation_links_and_schema(self):
        docs = self.client.get("/docs")
        self.assertEqual(docs.status_code, 200)
        self.assertIn('"validatorUrl": null', docs.text)
        self.assertNotIn("https://", docs.text)
        assets = re.findall(r'(?:href|src)="([^"]+)"', docs.text)
        self.assertEqual(len(assets), 3)
        for path in assets:
            self.assertTrue(path.startswith("/docs/"))
            asset = self.client.get(path)
            self.assertEqual(asset.status_code, 200)
            self.assertGreater(len(asset.content), 1000)
        self.assertEqual(self.client.get("/redoc").url.path, "/docs")
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertEqual(sum(len(methods) for methods in paths.values()), 37)
        self.assertTrue(all(key.startswith(API + "/") for key in paths))

    def test_ambiguous_or_malformed_json_rejected_before_transport(self):
        for raw in (b'{"text":"first","text":"second"}', b'{"text":"x","limit":NaN}',
                    b'{"text":"x","limit":Infinity}', b'{"text":"\xff"}', b'[' * 1600 + b']' * 1600):
            with self.subTest(body_size=len(raw)):
                result = self.client.post(DRIVE + "/geocode", content=raw, headers={"Content-Type": "application/json"})
                self.assertEqual(result.status_code, 422)
                self.assertEqual(result.json()["error"]["code"], "invalid_json")

    def test_vehicle_numeric_overflow_returns_validation_error(self):
        vehicle = {**asdict(EXAMPLE_VEHICLES["compact"]), "max_charging_kw": 10**400}
        result = self.client.post(DRIVE + "/vehicle-calculations", json={"vehicle": vehicle, "distance_m": 1})
        self.assertEqual(result.status_code, 422)
        self.assertEqual(result.json()["error"]["code"], "validation_error")

    def test_exact_body_limit_and_chunked_overflow(self):
        data = b'{"vehicle":"compact","distance_m":1}'.ljust(self.settings.body_bytes)
        headers = {"Content-Type": "application/json"}
        path = DRIVE + "/vehicle-calculations"
        self.assertEqual(self.client.post(path, content=data, headers=headers).status_code, 200)
        result = self.client.post(path, content=iter([data, b" "]), headers=headers)
        self.assertEqual(result.status_code, 413)
        self.assertEqual(result.json()["error"]["code"], "request_too_large")

    def test_download_and_document_paths_cannot_select_files(self):
        for name in ("..%2F.env", "%2e%2e%5C.env", "C%3A%5Cprivate", "swagger-editor.js", "index.html"):
            for result in (self.client.get("/docs/" + name),
                           self.client.post(INFRA + "/reports/" + name, json=study())):
                self.assertIn(result.status_code, (404, 422))
                self.assertIn("error", result.json())
                self.assertNotIn("Content-Disposition", result.headers)

    def test_literal_text_filters_and_identifier_allowlists(self):
        path = INTEL + "/geography/sites"
        result = self.client.get(path, params={"filter": "site_id=fixture-site' OR '1'='1"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["rows"], [])
        for params in ({"sort": "site_id DESC --"}, {"filter": "site_id) OR 1=1"},
                       {"filter": "station_phone=hidden"}, {"path": "../private.parquet"}):
            self.assertEqual(self.client.get(path, params=params).status_code, 422)
        self.assertEqual(len(self.client.get(path).json()["rows"]), 2)

    def test_cors_rejects_similar_domains_and_unauthorized_headers(self):
        for origin, header in (("http://localhost:5173.evil.invalid", "content-type"),
                               ("http://localhost:5173", "authorization"), ("null", "content-type")):
            result = self.client.options(DRIVE + "/routes", headers={
                "Origin": origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": header})
            self.assertEqual(result.status_code, 400)
            self.assertEqual(result.json()["error"]["code"], "cors_preflight_denied")
            self.assertNotIn("Access-Control-Allow-Credentials", result.headers)

    def test_invalid_and_incompatible_snapshot_metadata(self):
        broken = read_json(self.root / "manifest.json")
        del broken["datasets"]["overview"]["coverage"]
        broken["content_id"] = broken["generation"] = content_id(broken["datasets"])
        for text, code in (('{"version":999}', "outdated_snapshot"),
                           ('{"version":true}', "outdated_snapshot"),
                           ("[" * 1500 + "]" * 1500, "corrupt_manifest"),
                           (json.dumps(broken), "corrupt_manifest")):
            with TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "manifest.json").write_text(text, encoding="utf-8")
                with TestClient(create_app(Settings(snapshot_root=root), providers={})) as client:
                    result = client.get(API + "/ready")
                    self.assertEqual(result.status_code, 503)
                    self.assertEqual(result.json()["error"]["code"], code)
                    self.assertFalse(result.json()["capabilities"]["historical_analytics"])
                    self.assertEqual(client.get(API + "/health").status_code, 200)

    def test_configured_credentials_hidden_on_disabled_startup_and_errors(self):
        with patch.dict(os.environ, {"NLR_API_KEY": KEY, "ORS_API_KEY": KEY}), \
                patch("backend.runtime.NlrClient") as nlr, patch("backend.runtime.OrsClient") as ors, \
                TestClient(create_app(self.settings)) as client:
            ready = client.get(API + "/ready")
            self.assertEqual(ready.json()["providers"]["nlr"], {"configured": True, "enabled": False})
            response = client.post(DRIVE + "/routes", json={"locations": [KEY, KEY], "api_key": KEY})
            self.assertNotIn(KEY, ready.text + response.text)
            self.assertEqual(response.status_code, 422)
            nlr.assert_not_called()
            ors.assert_not_called()


class DriveWorkflowTests(ApiTestCase):
    def setUp(self):
        self.enter_context(disabled_network())

    def client(self, nlr, ors):
        return self.enter_context(TestClient(create_app(Settings(providers_enabled=True),
                                                        providers={"nlr": nlr, "ors": ors})))

    def test_two_stops_reconcile_to_road_legs_battery_and_request_count(self):
        start, end, nlr, ors = synthetic_journey(JOURNEY)
        client = self.client(nlr, ors)
        payload = {"origin": start, "destination": end, "vehicle": "compact",
                   "options": {"corridor_sections": 1, "alternatives": 0, "max_validations": 1}}
        result = client.post(DRIVE + "/itineraries", json=payload).json()
        self.assertEqual(result["requests"], {"AFDC/NLR": 1, "HeiGIT/ORS": 3, "total": 4})
        data = result["data"]
        self.assertFalse(data["plan"]["direct_trip"]["no_stop_feasible"])
        route, = data["plan"]["itineraries"]
        self.assertEqual([s["station_id"] for s in route["stops"]], [101, 102])
        self.assertEqual([leg["road"]["distance_m"] for leg in route["legs"]], [122000, 112000, 121000])
        self.assertEqual(route["distance_m"], 355000)
        self.assertAlmostEqual(route["driving_energy_kwh"], 60.35)
        self.assertAlmostEqual(route["battery_energy_added_kwh"], 25.35)
        self.assertTrue(all(leg["arrival_soc_percent"] >= 10 for leg in route["legs"]))
        self.assertEqual([s["station_id"] for s in data["charging_stations"]], [101, 102])
        self.assertTrue(all(s["historical"]["data_kind"] == "historical_observations"
                            for s in data["charging_stations"]))
        replay = client.post(DRIVE + "/itineraries", json=payload).json()
        self.assertEqual(replay["requests"]["total"], 0)
        self.assertEqual(nlr.request_count + ors.request_count, 4)

    def test_text_search_shares_attempts_and_registry_enrichment(self):
        ors = OrsClient(KEY, opener=Mock(return_value=response(PLACE)))
        nlr = NlrClient(KEY, opener=Mock(return_value=response({"fuel_stations": [STATION], "total_results": 1})))
        outcome = self.client(nlr, ors).post(DRIVE + "/stations/nearby",
                                             json={"location": "Test City", "vehicle": "compact"}).json()
        self.assertEqual(outcome["requests"], {"AFDC/NLR": 1, "HeiGIT/ORS": 1, "total": 2})
        self.assertEqual(outcome["data_kind"], "external_station_registry")
        self.assertEqual(outcome["data"]["stations"][0]["registry_status_code"], "E")

    def test_timeout_retry_budget_and_failure_redaction(self):
        opener = Mock(side_effect=TimeoutError(KEY))
        ors = OrsClient(KEY, opener=opener, attempts=3, wait=lambda _: None)
        client = self.client(Mock(), ors)
        result = client.post(DRIVE + "/geocode", json={"text": "Test City"})
        self.assertEqual(result.status_code, 504)
        self.assertEqual(result.json()["error"]["details"]["requests"]["total"], 3)
        self.assertNotIn(KEY, result.text)
        opener.side_effect = lambda *args, **kwargs: response({"features": [{"label": KEY}]})
        result = client.post(DRIVE + "/geocode", json={"text": "Test City"})
        self.assertEqual(result.status_code, 502)
        self.assertEqual(result.json()["error"]["code"], "malformed_response")
        self.assertNotIn(KEY, result.text)

    def test_expired_and_exhausted_budgets_stop_before_opener(self):
        opener = Mock(side_effect=TimeoutError(KEY))
        nlr = NlrClient(KEY, opener=opener, attempts=5, wait=lambda _: None)
        with self.assertRaises(ProviderError) as expired:
            nlr.details(123, budget=TimedBudget(0))
        self.assertEqual(expired.exception.code, "deadline_exceeded")
        opener.assert_not_called()
        budget = TimedBudget(30)
        with self.assertRaises(ProviderError) as exhausted:
            nlr.details(123, budget=budget)
        self.assertEqual(exhausted.exception.code, "request_budget_exhausted")
        self.assertEqual(budget.counts()["total"], 4)
        self.assertEqual(opener.call_count, 4)


@unittest.skipUnless((DEFAULT_ROOT / "manifest.json").is_file() and (REPORTS / "phase9c_analysis.json").is_file(),
                     "Requires published local analytical evidence")
class ArchiveWorkflowTests(ApiTestCase):
    def setUp(self):
        self.enter_context(disabled_network())
        self.enter_context(patch.dict(os.environ, {"CHARGEIQ_ENABLE_PROVIDERS": "0"}))
        self.client = self.enter_context(TestClient(create_app(Settings(), providers={})))

    def test_daily_pages_and_station_months_reconcile_to_archive(self):
        overview, = self.client.get(INTEL + "/overview").json()["rows"]
        rows = []
        offset = 0
        while offset is not None:
            page = self.client.get(INTEL + "/demand/daily", params={"limit": 500, "offset": offset}).json()
            rows.extend(page["rows"])
            offset = page["next_offset"]
        self.assertEqual(len({r["start_date"] for r in rows}), 3444)
        self.assertEqual(sum(r["sessions"] for r in rows), overview["sessions"])
        self.assertEqual(sum(Decimal(r["total_energy_kwh"]) for r in rows), Decimal("2216493.714656"))
        station, = self.client.get(INTEL + "/stations?limit=1").json()["rows"]
        monthly = self.client.get(INTEL + "/stations/monthly", params={
            "limit": 200, "filter": "station_id=" + station["station_id"]}).json()
        self.assertIsNone(monthly["next_offset"])
        self.assertEqual(sum(r["sessions"] for r in monthly["rows"]), station["sessions"])
        self.assertEqual(sum(Decimal(r["total_energy_kwh"]) for r in monthly["rows"]),
                         Decimal(station["total_energy_kwh"]))

    def test_heldout_predictions_and_actuals_join_by_target_date(self):
        with (REPORTS / "forecast_test_predictions.csv").open(encoding="utf-8-sig", newline="") as handle:
            reference = [row for row in csv.DictReader(handle)
                         if row["target_date"] == "2020-01-01" and row["recommended"] == "True"]
        options = {"date_from": "2020-01-01", "date_to": "2020-01-01"}
        observed, = self.client.get(INTEL + "/demand/daily", params=options).json()["rows"]
        forecast = self.client.get(INTEL + "/forecasts/holdout", params={**options, "filter": "recommended=true"}).json()
        self.assertEqual(forecast["data_kind"], "historical_model_outputs")
        self.assertEqual(len(forecast["rows"]), 2)
        for row in forecast["rows"]:
            target = row["prediction_target"]
            prior, = [r for r in reference if r["prediction_target"] == target]
            self.assertEqual(row["model"], prior["model"])
            self.assertAlmostEqual(row["predicted_value"], float(prior["predicted_value"]))
            field = "sessions" if target == "sessions" else "total_energy_kwh"
            self.assertEqual(Decimal(row["actual_value"]), Decimal(observed[field]))

    def test_concurrent_occupancy_and_engineering_consistency(self):
        endpoints = [INTEL + "/occupancy/hourly?filter=scope%3Dnetwork&date_from=2019-10-01&limit=1",
                     ENGINEERING + "/reconciliation", ENGINEERING + "/provenance", INTEL + "/overview"]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(self.client.get, endpoints * 3))
        self.assertTrue(all(r.status_code == 200 for r in results))
        self.assertEqual(len({r.json()["content_id"] for r in results}), 1)
        for result in results[::4]:
            row, = result.json()["rows"]
            self.assertEqual(row["occupied_port_seconds"], 1020)
            self.assertAlmostEqual(row["average_observed_occupied_ports"], 1020 / 3600)
        self.assertEqual(results[1].json()["network_peak_occupied_ports"], 45)

    def test_custom_study_reproduces_same_ranking_and_scenarios_in_download(self):
        options = study()
        options["ranking"].update(top_k=3, perturbation=.1)
        options["scenarios"][1]["added_ports"] = 8
        options["capacity"]["utilization_target"] = .55
        ranking = self.client.post(INFRA + "/rankings?limit=3", json=options["ranking"]).json()
        simulation = self.client.post(INFRA + "/simulations", json=options).json()
        report = self.client.post(INFRA + "/reports/json", json=options).json()
        self.assertEqual(ranking["page"]["rows"], report["candidate_assessment"]["candidates"][:3])
        self.assertEqual(simulation["scenarios"], report["scenarios"])
        self.assertEqual(simulation["content_id"], ranking["page"]["content_id"])
        self.assertTrue(all(simulation["content_id"] in row["purpose"] for row in report["provenance"]))
        self.assertEqual(report["scenarios"][1]["estimate"]["modeled_ports"], 63)

    def test_disconnected_startup_and_snapshot_only_capabilities(self):
        connect = socket.socket.connect

        def loopback_only(sock, address):
            # Windows asyncio creates its wake-up socket pair over loopback.
            if address[0] not in ("127.0.0.1", "::1"):
                forbidden_socket()
            return connect(sock, address)

        with TemporaryDirectory() as root, patch.object(socket.socket, "connect", loopback_only), \
                patch("subprocess.Popen", side_effect=forbidden_socket), \
                TestClient(create_app(Settings(reports_root=Path(root)), providers={})) as client:
            ready = client.get(API + "/ready").json()
            self.assertEqual(ready["status"], "ready")
            self.assertEqual(len(ready["snapshot"]["datasets"]), 20)
            self.assertFalse(ready["capabilities"]["spark_optimization"])
            self.assertEqual(client.get(ENGINEERING + "/reconciliation").status_code, 503)
            self.assertEqual(client.get(ENGINEERING + "/spark/optimization").status_code, 503)
            for path in ("/overview", "/occupancy/hourly", "/forecasts/cutoff", "/infrastructure/rankings"):
                self.assertEqual(client.get(INTEL + path).status_code, 200)
            for extension in ("pdf", "csv", "json"):
                self.assertEqual(client.post(INFRA + "/reports/" + extension, json=study()).status_code, 200)
