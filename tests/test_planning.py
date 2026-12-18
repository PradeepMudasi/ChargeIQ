"""Synthetic Phase 9B.2 energy, search and request-budget tests."""

from contextlib import redirect_stdout
from dataclasses import replace
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from transport.__main__ import main
from transport.http import ProviderError, RequestBudget, Source
from transport.nlr import NlrClient
from transport.ors import OrsClient, routed_legs
from transport.planning import PlanOptions, plan_journey
from transport.scenario import synthetic_journey
from transport.schemas import RoadLeg, RoutedLegs
from transport.vehicle import (EXAMPLE_VEHICLES, METERS_PER_MILE, charging_estimate,
                               load_vehicle, single_energy_rate, trip_energy)

TOKEN = "planning-fixture-token"
START, A, B, END = (0, 0), (1, 0), (2, 0), (3, 0)
FIXTURE = ROOT / "tests/fixtures/phase9b2_journey.json"
VEHICLE = EXAMPLE_VEHICLES["compact"]
OFFLINE_OPTIONS = PlanOptions(corridor_sections=1, max_stops=2)


def envelope(payload):
    return BytesIO(json.dumps(payload).encode())


def route_response(points, distances, *, segments=False):
    road = [{"distance": dist, "duration": dist / 20} for dist in distances]
    properties = {"summary": {field: sum(leg[field] for leg in road) for field in ("distance", "duration")}}
    if segments:
        properties["segments"] = road
    return {"type": "FeatureCollection", "features": [{"type": "Feature",
            "properties": properties, "geometry": {"type": "LineString", "coordinates": points}}]}


def station(key, coords, *, power=80, connector="J1772COMBO", **fields):
    row = {
        "fuel_type_code": "ELEC", "id": key, "station_name": "Synthetic station", "longitude": coords[0],
        "latitude": coords[1], "distance": 0.3, "country": "US", "status_code": "E",
        "restricted_access": False, "access_code": "public", "ev_pricing": "$0.40/kWh",
        "ev_connector_types": [connector], "ev_charging_units": [
            {"connectors": {connector: {"power_kw": power, "port_count": 1}}}],
    }
    return dict(row, **fields)


class SyntheticProviders:
    """Provider-shaped responses with strict local-only openers."""

    def __init__(self, stations=(), *, total=None, baseline=300000, geometry=(START, A, B, END),
                 matrix=None, paths=None, nlr_payloads=None, matrix_durations=None):
        self.station_requests = []
        self.routing_requests = []
        self.paths = paths or {}
        self.matrix = matrix
        self.matrix_durations = matrix_durations
        self.baseline = baseline
        self.geometry = geometry
        self.station_pages = iter(nlr_payloads or [{"fuel_stations": stations,
                                                  "total_results": len(stations) if total is None else total}])
        self.nlr = NlrClient(TOKEN, opener=self.nlr_call)
        self.ors = OrsClient(TOKEN, opener=self.ors_call)

    def nlr_call(self, req, *, timeout):
        assert req.get_method() == "POST"
        assert urlsplit(req.full_url).path == "/api/alt-fuel-stations/v1/nearby-route.json"
        form = parse_qs(req.data.decode())
        self.station_requests.append(form)
        return envelope(next(self.station_pages))

    def ors_call(self, req, *, timeout):
        data = json.loads(req.data)
        if req.full_url.endswith("/matrix/driving-car"):
            self.routing_requests.append(("matrix", data))
            assert self.matrix is not None
            durations = self.matrix_durations or [
                [None if distance is None else distance / 20 for distance in row] for row in self.matrix]
            return envelope({"distances": self.matrix, "durations": durations})
        assert req.full_url.endswith("/directions/driving-car/geojson")
        assert req.get_header("Accept") == "application/geo+json"
        self.routing_requests.append(("segments" if data["instructions"] else "directions", data))
        if data["instructions"]:
            points = tuple(tuple(coords) for coords in data["coordinates"])
            return envelope(route_response(points, self.paths[points], segments=True))
        return envelope(route_response(self.geometry, [self.baseline]))

    def plan(self, *, vehicle=VEHICLE, options=OFFLINE_OPTIONS, budget=None):
        if budget is None:
            budget = RequestBudget(12, nlr=4, ors=8)
        return plan_journey(self.nlr, self.ors, START, END, vehicle, options=options, budget=budget)


class EnergyTests(unittest.TestCase):
    def test_vehicle_validation_and_example_json(self):
        for overrides in (
            {"reserve_soc_percent": 81}, {"preferred_limit_percent": 2}, {"charging_efficiency": 1.1},
            {"consumption_wh_per_km": 0}, {"compatible_connectors": ("incompatible",)},
            {"starting_soc_percent": True}, {"max_charging_kw": float("inf")},
        ):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                replace(VEHICLE, **overrides)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "custom.json"
            path.write_text(json.dumps(dict(vars(VEHICLE), compatible_connectors=["TESLA", "TESLA"])))
            self.assertEqual(load_vehicle(str(path)).compatible_connectors, ("TESLA",))

    def test_units_range_and_trip_reserve(self):
        trip = trip_energy(VEHICLE, 100 * METERS_PER_MILE)
        self.assertAlmostEqual(trip.driving_energy_kwh, 27.358848)
        self.assertAlmostEqual(trip.starting_range_km, 205.882352941)
        self.assertAlmostEqual(trip.no_stop_arrival_soc_percent, 25.282304)
        self.assertTrue(trip.no_stop_feasible)
        self.assertTrue(trip_energy(VEHICLE, trip.starting_range_km * 1000).no_stop_feasible)
        beyond = trip_energy(VEHICLE, 300000)
        self.assertIsNone(beyond.no_stop_arrival_soc_percent)
        self.assertAlmostEqual(beyond.reserve_shortfall_kwh, 16)

    def test_charging_efficiency_power_limit_and_cost(self):
        estimate = charging_estimate(VEHICLE, 18, 150, 0.4)
        self.assertEqual(estimate.electricity_delivered_kwh, 20)
        self.assertEqual(estimate.effective_power_kw, 100)
        self.assertEqual(estimate.duration_s, 720)
        self.assertEqual(estimate.cost_usd, 8)
        unknown = charging_estimate(VEHICLE, 18)
        self.assertIsNone(unknown.station_power_kw)
        self.assertIsNone(unknown.duration_s)
        self.assertIsNone(unknown.cost_usd)
        self.assertEqual(single_energy_rate("Free", None), 0)
        self.assertEqual(single_energy_rate("USD 0.40 per kWh", None), 0.4)
        for price, country in (("$0.40/kWh", "CA"), ("$0.40/kWh + parking fee", "US"),
                               ("$0.40/min", "US"), (None, "US")):
            self.assertIsNone(single_energy_rate(price, country))

    def test_trip_cli_is_offline(self):
        out = StringIO()
        with patch("transport.__main__.OrsClient", side_effect=AssertionError), redirect_stdout(out):
            self.assertEqual(main(["trip", "100", "--unit", "mi", "--charge-kwh", "18"]), 0)
        result = json.loads(out.getvalue())
        self.assertEqual(result["requests"], {})
        self.assertAlmostEqual(result["result"]["estimate"]["distance_m"], 160934.4)
        self.assertIsNone(result["result"]["charging_estimate"]["duration_s"])


class PlanningTests(unittest.TestCase):
    def test_no_stop_skips_discovery_and_matrix(self):
        providers = SyntheticProviders(baseline=200000)
        result = providers.plan()
        self.assertEqual(result.status, "feasible")
        leg, = result.itineraries[0].legs
        self.assertGreaterEqual(leg.arrival_soc_percent, VEHICLE.reserve_soc_percent)
        self.assertEqual(result.itineraries[0].estimated_charging_cost_usd, 0)
        self.assertEqual(providers.station_requests, [])
        self.assertEqual(result.requests["total"], 1)

    def test_reference_cache_hit_works_with_zero_budget(self):
        providers = SyntheticProviders(baseline=200000)
        providers.ors.directions((START, END))
        result = providers.plan(budget=RequestBudget())
        self.assertEqual(result.status, "feasible")
        self.assertTrue(result.itineraries[0].routing_source.cache_hit)
        self.assertEqual(result.requests["total"], 0)
        self.assertEqual(len(providers.routing_requests), 1)

    def test_single_stop_reserve_and_navigation_use_routed_values(self):
        matrix = [[0, 130000, 300000], [145000, 0, 172000], [300000, 175000, 0]]
        providers = SyntheticProviders([station(10, A)], matrix=matrix,
                                       paths={(START, A, END): [135000, 176000]})
        result = providers.plan()
        self.assertEqual(result.status, "feasible")
        itinerary, = result.itineraries
        stop, = itinerary.stops
        self.assertAlmostEqual(stop.arrival_soc_percent, 34.1)
        self.assertAlmostEqual(stop.departure_soc_percent, 69.84)
        self.assertAlmostEqual(itinerary.legs[-1].arrival_soc_percent, 10)
        self.assertAlmostEqual(itinerary.detour_distance_m, 11000)
        self.assertAlmostEqual(itinerary.detour_penalty_s, 275)
        self.assertAlmostEqual(itinerary.score_s, itinerary.driving_s + itinerary.charging_s + 275)
        self.assertEqual(itinerary.legs[0].road.distance_m, 135000)
        navigation = parse_qs(urlsplit(itinerary.legs[0].navigation_url).query)
        self.assertEqual(navigation["destination"], ["0.0000000,1.0000000"])

    def test_road_revalidation_rejects_unsafe_detour_even_with_same_total(self):
        matrix = [[0, 130000, 300000], [140000, 0, 170000], [300000, 180000, 0]]
        providers = SyntheticProviders([station(10, A)], matrix=matrix,
                                       paths={(START, A, END): [210000, 90000]})
        result = providers.plan()
        self.assertEqual(result.status, "insufficient_data")
        self.assertEqual(result.itineraries, ())
        self.assertIn("matrix_itinerary_failed_route_validation", result.issues)

    def test_failed_shortlist_candidate_can_fall_back_to_verified_alternative(self):
        matrix = [[0, 140000, 150000, 300000], [140000, 0, 22000, 160000],
                  [150000, 23000, 0, 150000], [300000, 160000, 150000, 0]]
        providers = SyntheticProviders(
            [station(10, A, power=100), station(20, B, power=75)], matrix=matrix,
            paths={(START, A, END): [210000, 90000], (START, B, END): [152000, 152000]},
        )
        result = providers.plan(options=replace(OFFLINE_OPTIONS, max_stops=1))
        self.assertEqual(result.status, "feasible")
        self.assertEqual([item.stops[0].station_id for item in result.itineraries], [20])
        self.assertIn("matrix_itinerary_failed_route_validation", result.issues)

    def test_filtering_deduplication_and_units_before_the_matrix(self):
        filtered = [station(10, A), station(10, A, distance=0.8),
                    station(11, A, connector="CHADEMO"), station(12, A, access_code="private"),
                    station(13, A, status_code="T"), station(14, A, distance=2.01),
                    station(15, A, restricted_access=True), station(16, A, power=None)]
        providers = SyntheticProviders(filtered, total=20,
            matrix=[[0, 135000, 300000], [135000, 0, 170000], [300000, 170000, 0]],
            paths={(START, A, END): [135000, 170000]})
        result = providers.plan()
        self.assertEqual(result.status, "feasible")
        self.assertEqual(result.registry_records, 8)
        self.assertEqual(result.duplicates_removed, 1)
        self.assertEqual(result.matrix_candidates, 1)
        self.assertEqual(providers.routing_requests[1][1]["locations"], [list(START), list(A), list(END)])
        self.assertEqual(providers.routing_requests[1][1]["units"], "m")
        self.assertEqual(providers.station_requests[0]["distance"], ["2.0"])
        self.assertEqual(providers.station_requests[0]["ev_connector_type"], ["J1772,J1772COMBO"])
        self.assertIn("corridor_results_truncated", result.issues)
        self.assertIn("station_metadata_incomplete", result.issues)
        self.assertEqual(len(providers.station_requests), 1)

    def test_cross_section_dedup_and_no_invented_pagination(self):
        payload = {"fuel_stations": [station(10, A)], "total_results": 100}
        providers = SyntheticProviders(nlr_payloads=[payload, payload, payload],
            matrix=[[0, 135000, 300000], [135000, 0, 170000], [300000, 170000, 0]],
            paths={(START, A, END): [135000, 170000]})
        result = providers.plan(options=replace(OFFLINE_OPTIONS, corridor_sections=3))
        self.assertEqual(result.status, "feasible")
        self.assertEqual((result.registry_records, result.duplicates_removed), (3, 2))
        self.assertEqual(len({form["route"][0] for form in providers.station_requests}), 3)
        self.assertTrue(all("offset" not in form for form in providers.station_requests))

    def test_conflicting_registry_status_excludes_station(self):
        result = SyntheticProviders([station(10, A), station(10, A, status_code="T")]).plan()
        self.assertEqual(result.status, "insufficient_data")
        self.assertIn("conflicting_station_records", result.issues)
        self.assertEqual(result.matrix_candidates, 0)

    def test_unknown_power_and_unknown_price_have_distinct_results(self):
        unknown_power = SyntheticProviders([station(10, A, power=None)])
        self.assertEqual(unknown_power.plan().status, "insufficient_data")
        self.assertEqual(len(unknown_power.routing_requests), 1)
        unknown_price = SyntheticProviders([station(10, A, ev_pricing="ask host")],
            matrix=[[0, 140000, 300000], [140000, 0, 160000], [300000, 160000, 0]],
            paths={(START, A, END): [140000, 160000]})
        itinerary, = unknown_price.plan().itineraries
        self.assertIsNone(itinerary.estimated_charging_cost_usd)
        self.assertEqual(itinerary.stops[0].registry_pricing, "ask host")
        self.assertGreater(itinerary.charging_s, 0)

    def test_power_and_connector_are_selected_from_compatible_equipment(self):
        row = station(10, A, power=50)
        row["ev_connector_types"].append("CHADEMO")
        row["ev_charging_units"][0]["connectors"]["CHADEMO"] = {"power_kw": 120, "port_count": 1}
        providers = SyntheticProviders([row],
            matrix=[[0, 140000, 300000], [140000, 0, 160000], [300000, 160000, 0]],
            paths={(START, A, END): [140000, 160000]})
        stop, = providers.plan().itineraries[0].stops
        self.assertEqual(stop.connector_type, "J1772COMBO")
        self.assertEqual(stop.estimate.station_power_kw, 50)

    def test_infeasible_when_complete_graph_has_no_reachable_stop(self):
        providers = SyntheticProviders([station(10, A)],
            matrix=[[0, 211000, 300000], [200000, 0, 100000], [300000, 100000, 0]])
        result = providers.plan()
        self.assertEqual(result.status, "infeasible")
        self.assertEqual(len(providers.routing_requests), 2)

    def test_preferred_charge_limit_is_a_hard_ceiling_for_charging(self):
        providers = SyntheticProviders([station(10, A)],
            matrix=[[0, 130000, 300000], [130000, 0, 150000], [300000, 150000, 0]])
        vehicle = replace(VEHICLE, preferred_limit_percent=60)
        self.assertEqual(providers.plan(vehicle=vehicle).status, "infeasible")
        direct = SyntheticProviders(baseline=190000).plan(vehicle=vehicle)
        self.assertEqual(direct.status, "feasible")
        self.assertEqual(direct.itineraries[0].legs[0].departure_soc_percent, 80)

    def test_charge_allocation_uses_faster_station_before_slower_one(self):
        providers = SyntheticProviders(
            [station(10, A, power=100), station(20, B, power=50)], baseline=340000,
            matrix=[[0, 120000, 230000, 340000], [125000, 0, 110000, 220000],
                    [230000, 110000, 0, 110000], [340000, 220000, 110000, 0]],
            paths={(START, A, B, END): [120000, 110000, 110000]},
        )
        itinerary, = providers.plan().itineraries
        first, second = itinerary.stops
        self.assertEqual(first.departure_soc_percent, VEHICLE.preferred_limit_percent)
        self.assertAlmostEqual(second.estimate.battery_energy_added_kwh, 2.4)
        self.assertAlmostEqual(itinerary.legs[-1].arrival_soc_percent, VEHICLE.reserve_soc_percent)

    def test_missing_distance_or_duration_produces_insufficient_data(self):
        for distance, duration in ((140000, None), (None, 7000)):
            with self.subTest(distance=distance, duration=duration):
                providers = SyntheticProviders([station(10, A)],
                    matrix=[[0, distance, 300000], [140000, 0, 160000], [300000, 160000, 0]],
                    matrix_durations=[[0, duration, 15000], [7000, 0, 8000], [15000, 8000, 0]])
                result = providers.plan()
                self.assertEqual(result.status, "insufficient_data")
                self.assertIn("matrix_legs_missing", result.issues)

    def test_candidate_search_bounds_report_partial_coverage(self):
        providers = SyntheticProviders([station(10, A), station(20, B)],
            matrix=[[0, 140000, 300000], [140000, 0, 160000], [300000, 160000, 0]])
        result = providers.plan(options=replace(OFFLINE_OPTIONS, max_candidates=1, max_expansions=1))
        self.assertEqual(result.status, "insufficient_data")
        self.assertEqual(result.matrix_candidates, 1)
        self.assertIn("candidate_limit_reached", result.issues)
        self.assertIn("expansion_limit_reached", result.issues)

    def test_two_stop_fixture_conserves_energy_and_returns_ranked_alternatives(self):
        start, end, nlr, ors = synthetic_journey(FIXTURE)
        plan = plan_journey(nlr, ors, start, end, VEHICLE, options=OFFLINE_OPTIONS,
                            budget=RequestBudget(5, nlr=1, ors=4))
        self.assertEqual(plan.status, "feasible")
        self.assertEqual(len(plan.itineraries), 2)
        self.assertEqual(plan.requests["total"], 5)
        self.assertLess(plan.itineraries[0].score_s, plan.itineraries[1].score_s)
        self.assertEqual({tuple(stop.station_id for stop in item.stops) for item in plan.itineraries},
                         {(101, 102), (101, 103)})
        for item in plan.itineraries:
            self.assertEqual(len(item.stops), 2)
            final = VEHICLE.energy_at(item.legs[-1].arrival_soc_percent)
            self.assertAlmostEqual(VEHICLE.starting_kwh + item.battery_energy_added_kwh,
                                   item.driving_energy_kwh + final)
            self.assertAlmostEqual(item.electricity_delivered_kwh * VEHICLE.charging_efficiency,
                                   item.battery_energy_added_kwh)
            self.assertTrue(all(leg.arrival_soc_percent >= VEHICLE.reserve_soc_percent for leg in item.legs))

    def test_synthetic_cli_cannot_construct_a_network_opener(self):
        out = StringIO()
        with patch("transport.http.build_opener", side_effect=AssertionError), redirect_stdout(out):
            code = main(["plan", "--fixture", str(FIXTURE), "--corridor-sections", "1", "--max-stops", "2"])
        result = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(result["result"]["synthetic"])
        self.assertEqual(result["requests"], {"nlr": 1, "ors": 4})


class BudgetTests(unittest.TestCase):
    def test_default_zero_budget_stops_before_first_http_attempt(self):
        providers = SyntheticProviders()
        outcome = plan_journey(providers.nlr, providers.ors, START, END, VEHICLE)
        self.assertEqual(outcome.requests["total"], 0)
        self.assertEqual(outcome.status, "insufficient_data")
        self.assertEqual(outcome.provider_errors[0]["code"], "request_budget_exhausted")
        self.assertEqual(providers.routing_requests, [])

    def test_provider_budget_denies_nlr_with_total_still_available(self):
        providers = SyntheticProviders()
        outcome = providers.plan(budget=RequestBudget(5, nlr=0, ors=5))
        self.assertEqual(outcome.requests["total"], 1)
        self.assertEqual(outcome.provider_errors[0]["provider"], "AFDC/NLR")
        self.assertEqual(outcome.provider_errors[0]["code"], "request_budget_exhausted")
        self.assertEqual(providers.station_requests, [])

    def test_total_budget_denies_final_validation_even_if_matrix_is_feasible(self):
        providers = SyntheticProviders([station(10, A)],
            matrix=[[0, 140000, 300000], [140000, 0, 160000], [300000, 160000, 0]])
        outcome = providers.plan(budget=RequestBudget(3, nlr=4, ors=4))
        self.assertEqual(outcome.requests["total"], 3)
        self.assertEqual(outcome.status, "insufficient_data")
        self.assertEqual(outcome.itineraries, ())
        self.assertIn("route_validation_unavailable", outcome.issues)
        self.assertEqual(outcome.provider_errors[0]["code"], "request_budget_exhausted")

    def test_rate_limit_retry_consumes_same_budget(self):
        def limited(req, **kwargs):
            raise HTTPError(req.full_url, 429, "Synthetic limit", {"Retry-After": "0"}, BytesIO())

        opener = Mock(side_effect=limited)
        ors = OrsClient(TOKEN, opener=opener, wait=Mock(), attempts=3)
        budget = RequestBudget(2, nlr=2, ors=2)
        with self.assertRaises(ProviderError) as failure:
            ors.directions((START, END), budget=budget)
        self.assertEqual(failure.exception.code, "request_budget_exhausted")
        self.assertEqual((opener.call_count, budget.counts()["total"]), (2, 2))
        nlr_opener = Mock(side_effect=AssertionError)
        with self.assertRaises(ProviderError):
            NlrClient(TOKEN, opener=nlr_opener).along_route(
                {"type": "LineString", "coordinates": (START, END)}, budget=budget)
        nlr_opener.assert_not_called()

    def test_segment_count_and_totals_are_validated(self):
        for segments in ([], [{"distance": 280000, "duration": 15000}]):
            payload = route_response((START, END), [300000], segments=True)
            payload["features"][0]["properties"]["segments"] = segments
            ors = OrsClient(TOKEN, opener=Mock(return_value=envelope(payload)))
            with self.assertRaises(ProviderError) as failure:
                ors.route_legs((START, END), budget=RequestBudget(1, ors=1))
            self.assertEqual(failure.exception.code, "malformed_response")

    def test_routed_legs_parser_and_constructor_remain_compatible(self):
        coordinates = (START, (1.5, 0.2), END)
        payload = route_response(coordinates, [300000], segments=True)
        legs = (RoadLeg(300000, 15000),)
        self.assertEqual(routed_legs(payload, 1), legs)
        self.assertIsNone(RoutedLegs(legs, Source("fixture", "2026-01-01"), "fixture").geometry)

        opener = Mock(return_value=envelope(payload))
        actual = OrsClient(TOKEN, opener=opener).route_legs((START, END), budget=RequestBudget(1, ors=1))
        self.assertEqual(actual.legs, legs)
        self.assertEqual(actual.geometry, {"type": "LineString", "coordinates": coordinates})
        opener.assert_called_once()


if __name__ == "__main__":
    unittest.main()
