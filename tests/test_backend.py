"""HTTP contract tests using local serving data and socket-free provider fixtures."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import asdict, replace
from decimal import Decimal
import csv
from io import StringIO
import json
from pathlib import Path
import shutil
import socket
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from fastapi.testclient import TestClient

from backend.analytics import ENGINEERING_TABLES, INTELLIGENCE_TABLES
from backend.app import create_app
from backend.runtime import Settings
from backend.schemas import DriveResponse
from serving.catalog import DEFAULT_ROOT, ROOT
from test_serving import make_fixture
from test_transport import KEY, PLACE, POINTS, ROUTE, SEARCH, STATION, http_error
from test_transport import response as fixture_response
from transport.nlr import NlrClient
from transport.ors import OrsClient
from transport.scenario import synthetic_journey
from transport.transportation import JourneyResults
from transport.vehicle import EXAMPLE_VEHICLES, charging_estimate, trip_energy

API = "/api/v1"
INTEL = API + "/intelligence"
ENGINEERING = API + "/engineering"
DRIVE = API + "/drive"
INFRA = INTEL + "/infrastructure"
JOURNEY = ROOT / "tests" / "fixtures" / "phase9b2_journey.json"
REPORTS = ROOT / "outputs"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def study():
    return read_json(ROOT / "decision_support" / "example_study.json")


def forbidden_socket(*args, **kwargs):
    raise AssertionError("Network access occurred during an offline API test")


def disabled_network():
    # TestClient needs its event-loop socket pair. Outbound connections and DNS stay blocked.
    return patch.multiple(socket, create_connection=forbidden_socket, getaddrinfo=forbidden_socket)


class ApiTestCase(unittest.TestCase):
    def enter_context(self, context):
        if not hasattr(self, "contexts"):
            self.contexts = ExitStack()
            self.addCleanup(self.contexts.close)
        return self.contexts.enter_context(context)


class BackendContractTests(ApiTestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name) / "snapshot"
        make_fixture(cls.root)
        cls.settings = Settings(snapshot_root=cls.root, reports_root=Path(cls.temp.name))

    def setUp(self):
        self.enter_context(disabled_network())
        self.client = self.enter_context(TestClient(create_app(self.settings)))

    def test_openapi_and_swagger_cover_routes_and_typed_models(self):
        self.assertEqual(self.client.get("/docs").status_code, 200)
        data = self.client.get("/openapi.json").json()
        self.assertGreaterEqual(len(data["paths"]), 35)
        self.assertIn("DailyDemandRow", data["components"]["schemas"])
        self.assertIn("ScenarioResult", data["components"]["schemas"])
        self.assertIn("application/pdf", data["paths"][INFRA + "/reports/{report_format}"]["post"]
                      ["responses"]["200"]["content"])

    def test_health_ready_and_provenance(self):
        self.assertEqual(self.client.get(API + "/health").json(), {"status": "ok"})
        ready = self.client.get(API + "/ready")
        self.assertEqual(ready.status_code, 200)
        payload = ready.json()
        self.assertEqual(payload["status"], "ready")
        self.assertEqual(len(payload["snapshot"]["datasets"]), 20)
        self.assertTrue(all(row["status"] == "verified" for row in payload["snapshot"]["datasets"].values()))
        self.assertFalse(payload["capabilities"]["registry_discovery"])
        self.assertFalse(payload["capabilities"]["spark_optimization"])
        status = self.client.get(ENGINEERING + "/provenance").json()
        self.assertEqual(status["content_id"], payload["snapshot"]["content_id"])
        self.assertNotIn(str(self.root), ready.text)
        self.assertIn("sha256", status["datasets"]["overview"])

    def test_missing_manifest_and_corrupt_manifest_are_structured(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for expected in ("missing_snapshot", "corrupt_manifest"):
                with TestClient(create_app(replace(self.settings, snapshot_root=root))) as client:
                    self.assertEqual(client.get(API + "/health").status_code, 200)
                    response = client.get(API + "/ready")
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(response.json()["error"]["code"], expected)
                    self.assertEqual(client.get(INTEL + "/overview").json()["error"]["code"], expected)
                    self.assertEqual(client.post(DRIVE + "/vehicle-calculations",
                                                 json={"vehicle": "compact", "distance_m": 1}).status_code, 200)
                (root / "manifest.json").write_text("{", encoding="utf-8")

    def test_readiness_reports_corrupt_and_missing_datasets_individually(self):
        with TemporaryDirectory() as temp:
            snapshot = Path(temp) / "copy"
            shutil.copytree(self.root, snapshot)
            current = read_json(snapshot / "manifest.json")
            generation = snapshot / "snapshots" / current["generation"]
            (generation / current["datasets"]["overview"]["path"]).unlink()
            path = generation / current["datasets"]["sites"]["path"]
            original = path.read_bytes()
            path.write_bytes(bytes([original[0] ^ 1]) + original[1:])
            with TestClient(create_app(replace(self.settings, snapshot_root=snapshot))) as client:
                response = client.get(API + "/ready")
                self.assertEqual(response.status_code, 503)
                data = response.json()["snapshot"]["datasets"]
                self.assertEqual(data["overview"]["error"]["code"], "missing_dataset")
                self.assertEqual(data["sites"]["error"]["code"], "corrupt_dataset")
                self.assertEqual(data["daily_demand"]["status"], "verified")
                self.assertEqual(client.get(INTEL + "/demand/daily").status_code, 200)

    def test_all_snapshot_table_routes_and_pagination(self):
        for prefix, routes in ((INTEL, INTELLIGENCE_TABLES), (ENGINEERING, ENGINEERING_TABLES)):
            for endpoint, (dataset, _) in routes.items():
                with self.subTest(endpoint=endpoint):
                    response = self.client.get(prefix + endpoint, params={"limit": 1})
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["dataset"], dataset)
        url = INTEL + "/demand/daily"
        first = self.client.get(url, params={"limit": 1, "sort": "sessions", "descending": True}).json()
        self.assertEqual(first["rows"][0]["start_date"], "2019-10-02")
        self.assertEqual(first["next_offset"], 1)
        second = self.client.get(url, params={"limit": 1, "offset": 1, "sort": "sessions",
                                               "descending": True}).json()
        self.assertEqual(second["rows"][0]["start_date"], "2019-10-03")
        filtered = self.client.get(url, params={"date_from": "2019-10-01", "date_to": "2019-10-01",
                                                "filter": "sessions=1"}).json()
        self.assertEqual(Decimal(filtered["rows"][0]["total_energy_kwh"]), Decimal("12.25"))
        near = self.client.get(INTEL + "/geography/sites", params={"bounds": [-5, 12, -4, 13]}).json()
        self.assertEqual([row["site_id"] for row in near["rows"]], ["fixture-site"])

    def test_filters_validate_dates_bounds_fields_and_limits(self):
        urls_and_params = [
            ("/demand/daily", {"limit": 501}),
            ("/demand/daily", {"offset": 100001}),
            ("/demand/daily", {"offset": -1}),
            ("/demand/daily", {"date_from": "2019-11-01", "date_to": "2019-10-01"}),
            ("/demand/daily", {"date_from": "invalid"}),
            ("/demand/daily", {"date_from": "0"}),
            ("/demand/daily", {"sort": "sessions; SELECT 1"}),
            ("/demand/daily", {"sql": "SELECT 1"}),
            ("/demand/daily", {"filter": ["sessions=2", "sessions=1"]}),
            ("/demand/daily", {"filter": ["sessions=2"] * 9}),
            ("/demand/daily", {"filter": "sessions=2 OR 1=1"}),
            ("/demand/daily", {"filter": "total_energy_kwh=NaN"}),
            ("/occupancy/hourly", {"filter": "local_hour=24"}),
            ("/stations", {"filter": "geo_eligible=maybe"}),
            ("/stations", {"sort": "connector_types"}),
            ("/overview", {"date_to": "2020-01-01"}),
            ("/geography/sites", {"bounds": [4, 12, -4, 13]}),
            ("/geography/sites", {"bounds": [0, 0, 190, 13]}),
            ("/geography/sites", {"bounds": [0, 0, 1]}),
        ]
        for url, params in urls_and_params:
            with self.subTest(url=url, params=params):
                response = self.client.get(INTEL + url, params=params)
                self.assertEqual(response.status_code, 422, response.text)
                self.assertIn("error", response.json())

    def test_oversized_body_with_and_without_content_length_and_bad_media_type(self):
        url = DRIVE + "/vehicle-calculations"
        huge = b"x" * (self.settings.body_bytes + 1)
        for body in (huge, iter((huge[:38000], huge[38000:]))):
            request = self.client.build_request("POST", url, content=body,
                                                headers={"Content-Type": "application/json"})
            self.assertEqual(self.client.send(request).status_code, 413)
        self.assertEqual(self.client.post(url, content=b"{}", headers={"Content-Type": "text/plain"}).status_code, 415)
        self.assertEqual(self.client.post(url, content=b"{", headers={"Content-Type": "application/json"}).status_code,
                         422)
        self.assertEqual(self.client.get(API + "/health", params={"x": "a" * 8192}).status_code, 414)

    def test_cors_is_opt_in_and_restricts_origins(self):
        headers = {"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                   "Access-Control-Request-Headers": "content-type"}
        self.assertNotIn("Access-Control-Allow-Origin", self.client.get(API + "/health", headers=headers).headers)
        allowed = replace(self.settings, cors_origins=("http://localhost:5173",))
        with TestClient(create_app(allowed)) as client:
            url = DRIVE + "/vehicle-calculations"
            response = client.options(url, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], headers["Origin"])
            self.assertNotIn("Access-Control-Allow-Credentials", response.headers)
            response = client.options(url, headers={**headers, "Origin": "https://elsewhere.example"})
            self.assertEqual(response.status_code, 400)
            response = client.post(url, headers=headers, content=b"x" * (allowed.body_bytes + 1))
            self.assertEqual(response.headers["Access-Control-Allow-Origin"], headers["Origin"])

    def test_concurrent_readiness_and_queries(self):
        endpoints = [INTEL + "/demand/daily", API + "/ready", INTEL + "/geography/sites"]
        # With a bounded worker pool, each simultaneous batch stays within its capacity.
        with ThreadPoolExecutor(max_workers=3) as executor:
            responses = list(executor.map(self.client.get, endpoints * 4))
        self.assertTrue(all(response.status_code == 200 for response in responses))
        ids = [body.get("snapshot", body)["content_id"] for body in (r.json() for r in responses)]
        self.assertEqual(len(set(ids)), 1)

    def test_timeout_and_saturation_keep_running_work_bounded(self):
        release = Event()
        entered = Event()

        def block(*args, **kwargs):
            entered.set()
            release.wait(3)

        settings = replace(self.settings, work_seconds=.05, workers=1)
        with TestClient(create_app(settings)) as client, patch("backend.runtime.AnalyticalService", side_effect=block):
            try:
                response = client.get(INTEL + "/overview")
                self.assertTrue(entered.is_set())
                self.assertEqual(response.status_code, 504)
                self.assertEqual(response.json()["error"]["code"], "request_timeout")
                self.assertEqual(client.get(INTEL + "/overview").json()["error"]["code"], "server_busy")
                self.assertEqual(client.get(API + "/health").status_code, 200)
            finally:
                release.set()

    def test_vehicle_energy_and_validation(self):
        url = DRIVE + "/vehicle-calculations"
        values = {"vehicle": "compact", "distance_m": 125000, "battery_kwh": 15,
                  "station_kw": 150, "rate_usd_per_kwh": .25}
        result = self.client.post(url, json=values)
        self.assertEqual(result.status_code, 200, result.text)
        info = result.json()
        self.assertEqual(info["trip"], asdict(trip_energy(EXAMPLE_VEHICLES["compact"], 125000)))
        self.assertEqual(info["charging"], asdict(charging_estimate(EXAMPLE_VEHICLES["compact"], 15, 150, .25)))
        self.assertEqual(set(self.client.get(DRIVE + "/vehicles").json()), set(EXAMPLE_VEHICLES))
        for bad_values in ({"vehicle": "../file.json"}, {"distance_m": True}, {"battery_kwh": 51},
                           {"path": "private.json"}, {"vehicle": {**asdict(EXAMPLE_VEHICLES["compact"]),
                                                                 "secret_input": "do-not-echo"}},
                           {"vehicle": {**asdict(EXAMPLE_VEHICLES["compact"]), "max_charging_kw": True}}):
            response = self.client.post(url, json={**values, **bad_values})
            self.assertEqual(response.status_code, 422, response.text)
            self.assertNotIn("do-not-echo", response.text)
            self.assertNotIn("secret_input", response.text)

    def test_vehicle_calculation_accepts_target_soc_without_calling_providers(self):
        url = DRIVE + "/vehicle-calculations"
        payload = {"vehicle": "compact", "distance_m": 125000, "target_soc_percent": 90, "station_kw": 100}
        response = self.client.post(url, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertAlmostEqual(result["starting_usable_range_km"], 235.294117647)
        self.assertAlmostEqual(result["trip"]["starting_range_km"], 205.882352941)
        self.assertEqual(result["trip"]["no_stop_arrival_soc_percent"], 37.5)
        self.assertEqual(result["charging"]["battery_energy_added_kwh"], 5)
        self.assertEqual(result["charging"]["duration_s"], 200)
        self.assertIsNone(result["charging"]["cost_usd"])
        target_only = self.client.post(url, json={"vehicle": "compact", "target_soc_percent": 60})
        self.assertEqual(target_only.status_code, 200, target_only.text)
        self.assertEqual(target_only.json()["charging"]["battery_energy_added_kwh"], 0)
        for extra in ({"battery_kwh": 5}, {"target_soc_percent": 101}, {"target_soc_percent": True}):
            self.assertEqual(self.client.post(url, json={**payload, **extra}).status_code, 422)

    def test_caller_supplied_station_history_and_no_identifier_echo(self):
        station = {"id": 12, "fuel_type_code": "ELEC", "station_name": "Synthetic Depot",
                   "street_address": "12 Example Road", "city": "Test City", "state": "CA", "country": "US",
                   "latitude": 12.5, "longitude": -4.5, "ev_connector_types": ["J1772"]}
        response = self.client.post(DRIVE + "/station-history", json=station)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["registry_kind"], "external_registry_supplied_by_caller")
        self.assertEqual(data["historical"]["match"]["site_id"], "fixture-site")
        self.assertEqual(data["historical"]["data_kind"], "historical_observations")
        self.assertNotIn(station["street_address"], response.text)
        response = self.client.post(DRIVE + "/station-history", json={**station, "station_phone": "redaction-marker"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("redaction-marker", response.text)

    def test_default_mode_blocks_all_provider_operations_even_with_configured_clients(self):
        mocks = {"ors": Mock(), "nlr": Mock()}
        with TestClient(create_app(self.settings, providers=mocks)) as client:
            for path, payload in (("/geocode", {"text": "Test City"}), ("/stations/nearby", {"location": POINTS[0]}),
                                  ("/routes", {"locations": POINTS[:2]}),
                                  ("/itineraries", {"origin": POINTS[0], "destination": POINTS[1],
                                                    "vehicle": "compact"})):
                response = client.post(DRIVE + path, json=payload)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json()["error"]["code"], "providers_disabled")
            self.assertEqual(client.get(DRIVE + "/stations/123").status_code, 503)
            self.assertEqual(client.get(API + "/ready").json()["providers"]["nlr"],
                             {"configured": True, "enabled": False})
        self.assertFalse(mocks["ors"].mock_calls or mocks["nlr"].mock_calls)

    def test_provider_enabled_without_keys_is_unavailable(self):
        with TestClient(create_app(replace(self.settings, providers_enabled=True), providers={})) as client:
            self.assertEqual(client.get(API + "/ready").status_code, 200)
            self.assertEqual(client.get(DRIVE + "/stations/123").json()["error"]["code"], "provider_unconfigured")

    def test_unexpected_exception_logs_only_exception_type(self):
        with self.assertLogs("chargeiq.api", "ERROR") as logs, patch(
                "backend.runtime.AnalyticalService", side_effect=RuntimeError("sensitive exception")):
            response = self.client.get(INTEL + "/overview", params={"filter": "sessions=1"})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error"]["code"], "internal_error")
        self.assertNotIn("sensitive exception", str(logs.output) + response.text)
        self.assertNotIn("sessions=1", str(logs.output))


class ProviderTests(ApiTestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name) / "snapshot"
        make_fixture(cls.root)

    def setUp(self):
        self.enter_context(disabled_network())
        self.settings = Settings(snapshot_root=self.root, providers_enabled=True)
        self.nlr_open = Mock(side_effect=lambda request, **_: fixture_response(
            {"alt_fuel_station": {**STATION, "station_phone": "private-phone"}} if
            urlsplit(request.full_url).path.endswith("/123.json") else SEARCH))
        self.ors_open = Mock(side_effect=lambda request, **_: fixture_response(
            PLACE if urlsplit(request.full_url).path.endswith("/search") else ROUTE))
        self.nlr = NlrClient(KEY, opener=self.nlr_open, attempts=1)
        self.ors = OrsClient(KEY, opener=self.ors_open, attempts=1)
        self.client = self.enter_context(TestClient(create_app(self.settings, providers={
            "nlr": self.nlr, "ors": self.ors,
        })))

    def test_startup_readiness_and_geocode(self):
        self.assertEqual(self.client.get(API + "/ready").status_code, 200)
        self.nlr_open.assert_not_called()
        self.ors_open.assert_not_called()
        result = self.client.post(DRIVE + "/geocode", json={"text": "Test City", "country": "USA"}).json()
        self.assertEqual(result["data_kind"], "external_geocoding")
        self.assertEqual(result["data"]["places"][0]["coordinates"], list(POINTS[0]))
        self.assertEqual(result["requests"], {"AFDC/NLR": 0, "HeiGIT/ORS": 1, "total": 1})

    def test_station_discovery_details_and_cached_requests(self):
        uri = DRIVE + "/stations/nearby"
        options = {"location": POINTS[0], "vehicle": "compact", "filters": {"connector": "J1772"}}
        response = self.client.post(uri, json=options)
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["requests"]["total"], 1)
        self.assertEqual(data["data_kind"], "external_station_registry")
        station = data["data"]["stations"][0]
        self.assertEqual(station["compatibility"], "compatible")
        self.assertEqual(station["registry_status_code"], "E")
        self.assertNotIn("available_ports", station)
        second = self.client.post(uri, json=options).json()
        self.assertEqual(second["requests"]["total"], 0)
        self.assertTrue(second["data"]["source"]["cache_hit"])
        details = self.client.get(DRIVE + "/stations/123")
        self.assertEqual(details.status_code, 200)
        self.assertNotIn("private-phone", details.text)
        self.assertNotIn(KEY, details.text)
        self.assertEqual(self.nlr_open.call_count, 2)

    def test_routes_with_corridor_and_partial_upstream_failure(self):
        payload = {"locations": POINTS[:2], "vehicle": "compact", "corridor": True}
        response = self.client.post(DRIVE + "/routes", json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["data"]["route"]["distance_m"], 26000)
        self.assertEqual(response.json()["data"]["corridor"]["total_results"], 12)
        self.nlr_open.side_effect = http_error(503)
        response = self.client.post(DRIVE + "/routes", json={**payload, "corridor_miles": 3})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["status"], "partial")
        self.assertEqual(data["provider_errors"][0]["code"], "upstream_unavailable")
        self.assertIsNone(data["data"]["corridor"])
        self.assertNotIn(KEY, response.text)

    def test_mapped_provider_failures_and_request_budget(self):
        for upstream, status, code in ((404, 404, "not_found"), (429, 503, "rate_limited"), (408, 504, "timeout")):
            self.ors_open.side_effect = http_error(upstream, "10")
            response = self.client.post(DRIVE + "/geocode", json={"text": "Test City"})
            self.assertEqual(response.status_code, status, response.text)
            self.assertEqual(response.json()["error"]["code"], code)
            self.assertNotIn(KEY, response.text)
        self.ors_open.side_effect = lambda request, **_: fixture_response(PLACE)
        response = self.client.post(DRIVE + "/routes", json={"locations": ["Test City"] * 9})
        self.assertEqual(response.status_code, 503)
        error = response.json()["error"]
        self.assertEqual(error["code"], "request_budget_exhausted")
        self.assertEqual(error["details"]["requests"], {"AFDC/NLR": 0, "HeiGIT/ORS": 8, "total": 8})
        self.assertEqual(self.ors_open.call_count, 11)

    def test_synthetic_charging_itinerary_reuses_planner(self):
        start, end, nlr, ors = synthetic_journey(JOURNEY)
        with TestClient(create_app(self.settings, providers={"ors": ors, "nlr": nlr})) as client:
            response = client.post(DRIVE + "/itineraries", json={
                "origin": start, "destination": end, "vehicle": "compact"})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["status"], "feasible")
        self.assertTrue(data["data"]["plan"]["itineraries"][0]["stops"])
        self.assertTrue(data["data"]["charging_stations"])
        plan = data["data"]["plan"]
        self.assertEqual(plan["endpoints"], [list(start), list(end)])
        self.assertEqual(plan["reference_route"]["geometry"]["coordinates"][3], [2.2, 0])
        self.assertEqual(plan["itineraries"][0]["geometry"]["coordinates"], [[0, 0], [1, 0], [2, 0], [3.5, 0]])
        self.assertEqual({row["station_id"] for row in data["data"]["charging_candidates"]}, {101, 102, 103})
        self.assertEqual(plan["registry_sources"][0]["provider"], "AFDC/NLR")
        self.assertEqual(data["requests"]["total"], nlr.request_count + ors.request_count)

        # Older saved responses omit the geometry, endpoints and registry additions.
        del data["data"]["charging_candidates"]
        for field in ("endpoints", "reference_route", "registry_sources"):
            del plan[field]
        for itinerary in plan["itineraries"]:
            del itinerary["geometry"]
        legacy = DriveResponse[JourneyResults].model_validate(data).data
        self.assertEqual(legacy.charging_candidates, ())
        self.assertEqual(legacy.plan.registry_sources, ())
        self.assertIsNone(legacy.plan.reference_route)
        self.assertIsNone(legacy.plan.endpoints)
        self.assertIsNone(legacy.plan.itineraries[0].geometry)

    def test_invalid_drive_inputs_do_not_call_provider(self):
        for path, payload in (("/geocode", {"text": " "}), ("/geocode", {"text": "Test", "limit": 41}),
                              ("/stations/nearby", {"location": [0, 91]}),
                              ("/stations/nearby", {"location": [0, 0], "filters": {"connector": "bogus"}}),
                              ("/routes", {"locations": [[0, 0]] * 51}),
                              ("/itineraries", {"origin": [0, 0], "destination": [1, 1], "vehicle": "compact",
                                                "options": {"max_stops": 99}})):
            self.assertEqual(self.client.post(DRIVE + path, json=payload).status_code, 422)
        self.nlr_open.assert_not_called()
        self.ors_open.assert_not_called()


@unittest.skipUnless((DEFAULT_ROOT / "manifest.json").is_file() and (REPORTS / "phase9c_analysis.json").is_file(),
                     "Publication integration requires the Phase 10A snapshot and validated reports")
class PublicationTests(ApiTestCase):
    def setUp(self):
        self.enter_context(disabled_network())
        self.client = self.enter_context(TestClient(create_app(Settings())))

    def test_offline_http_against_prior_validated_analytics(self):
        def rows(path, params=None):
            response = self.client.get(path, params=params)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["rows"]

        overview, = rows(INTEL + "/overview")
        hive = read_json(REPORTS / "hive_report.json")
        self.assertEqual(overview["sessions"], hive["overall_results"]["sessions"])
        self.assertEqual(Decimal(overview["total_energy_kwh"]), Decimal(hive["overall_results"]["total_energy_kwh"]))
        advanced = read_json(REPORTS / "advanced_analytics_report.json")
        sites = rows(INTEL + "/geography/sites")
        self.assertEqual(sum(row["sessions"] for row in sites), advanced["geospatial"]["located_sessions"])
        self.assertEqual(sum(Decimal(row["total_energy_kwh"]) for row in sites),
                         Decimal(advanced["geospatial"]["located_energy_kwh"]))
        stations = rows(INTEL + "/stations", {"limit": 2})
        ids = [row["station_id"] for row in stations]
        comparison = self.client.get(INTEL + "/stations/compare", params={"station_id": ids}).json()
        self.assertEqual(comparison["stations"], stations)
        metrics = rows(ENGINEERING + "/ml-evaluation")
        with (REPORTS / "forecast_model_comparison.csv").open(encoding="utf-8-sig", newline="") as handle:
            reference = {(row["prediction_target"], row["model"], row["evaluation"]): row
                         for row in csv.DictReader(handle)}
        self.assertEqual(len(metrics), len(reference))
        for row in metrics:
            expected = reference[row["prediction_target"], row["model"], row["evaluation"]]
            self.assertAlmostEqual(row["rmse"], float(expected["rmse"]))
        forecast = self.client.get(INTEL + "/forecasts/cutoff")
        self.assertEqual(forecast.json()["data_kind"], "historical_model_outputs")
        revenue = rows(INTEL + "/revenue")
        self.assertEqual(len(revenue), len(hive["additional_results"]["revenue_by_currency_status"]))
        sustainability, = rows(INTEL + "/sustainability")
        self.assertEqual(sustainability["sessions"], overview["sessions"])

    def test_engineering_reports_reconcile_without_exposing_job_metadata(self):
        spark = self.client.get(ENGINEERING + "/spark/optimization")
        self.assertEqual(spark.status_code, 200, spark.text)
        validated = read_json(REPORTS / "spark_analytics_report.json")["optimization"]
        self.assertEqual(spark.json()["cache_comparison"]["cached"]["median_seconds"],
                         validated["cache_comparison"]["cached"]["median_seconds"])
        for key in ("physical_plan", "jobs", "stages"):
            self.assertNotIn(key, spark.text)
        response = self.client.get(ENGINEERING + "/reconciliation")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["benchmark_trials_compared"], 40)
        self.assertEqual(response.json()["network_occupied_port_seconds"], 2377235029)

    def test_rankings_and_simulations_reproduce_phase9c(self):
        prior = read_json(REPORTS / "phase9c_analysis.json")
        actual = self.client.post(INFRA + "/simulations", json=study())
        self.assertEqual(actual.status_code, 200, actual.text)
        self.assertEqual(actual.json()["scenarios"], prior["scenarios"])
        expected = prior["candidate_assessment"]
        ranking = self.client.get(INFRA + "/rankings", params={"limit": 2, "offset": 1}).json()
        self.assertEqual(ranking["page"]["rows"], expected["candidates"][1:3])
        self.assertEqual(ranking["page"]["data_kind"], "exploratory_historical_assessment")
        tuned = self.client.post(INFRA + "/rankings", json={"perturbation": 0}, params={"limit": 1})
        self.assertEqual(tuned.status_code, 200, tuned.text)
        self.assertEqual(len(tuned.json()["assessment"]["weight_cases"]), 1)
        weights = dict.fromkeys(expected["weight_cases"][0]["weights"], 1e15)
        invalid = self.client.post(INFRA + "/rankings", json={"weights": weights})
        self.assertEqual(invalid.status_code, 422)
        self.assertEqual(invalid.json()["error"]["code"], "invalid_weights")
        baseline = self.client.get(INFRA + "/baselines").json()["baselines"]
        self.assertIn(actual.json()["scenarios"][0]["observed_baseline"], baseline)

    def test_simulation_assumptions_remain_editable_and_validated(self):
        inputs = study()
        baseline = self.client.post(INFRA + "/simulations", json=inputs).json()["scenarios"][0]
        inputs["capacity"]["existing_ports"] = 2
        inputs["capacity"]["utilization_target"] = .25
        changed = self.client.post(INFRA + "/simulations", json=inputs).json()["scenarios"][0]
        self.assertEqual(changed["observed_baseline"], baseline["observed_baseline"])
        self.assertEqual(changed["capacity_assumptions"]["existing_ports"], 2)
        self.assertLess(changed["estimate"]["served_sessions"], baseline["estimate"]["served_sessions"])
        for invalid, error in (({**inputs, "year": 2050}, "unknown_baseline_year"),
                               ({**inputs, "scenarios": [inputs["scenarios"][0]] * 2}, "duplicate_scenario"),
                               ({**inputs, "capacity": {**inputs["capacity"], "utilization_target": 1.5}},
                                "validation_error"),
                               ({**inputs, "capacity": {**inputs["capacity"], "existing_ports": True}},
                                "validation_error")):
            response = self.client.post(INFRA + "/simulations", json=invalid)
            self.assertEqual(response.status_code, 422)
            self.assertEqual(response.json()["error"]["code"], error)

    def test_reports_are_in_memory_attachments_and_csv_escapes_formulas(self):
        inputs = study()
        inputs["scenarios"][0]["name"] = "=2+2"
        for extension, media_type in (("json", "application/json"), ("csv", "text/csv"), ("pdf", "application/pdf")):
            response = self.client.post(INFRA + "/reports/" + extension, json=inputs)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["Content-Disposition"],
                             f'attachment; filename="chargeiq-infrastructure.{extension}"')
            self.assertTrue(response.headers["Content-Type"].startswith(media_type))
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            if extension == "csv":
                rows = list(csv.reader(StringIO(response.text)))
                self.assertTrue(any(row[0] == "scenario" and row[1] == "'=2+2" for row in rows))
            if extension == "json":
                self.assertEqual(response.json()["scenarios"][0]["scenario"]["name"], "=2+2")
            if extension == "pdf":
                self.assertTrue(response.content.startswith(b"%PDF-"))
        self.assertIn(self.client.post(INFRA + "/reports/exe", json=inputs).status_code, (404, 422))
        self.assertEqual(self.client.post(INFRA + "/reports/json", json={**inputs, "path": "../secret"}).status_code, 422)

