"""Offline Phase 9B.3 matching, historical catalog and composed service tests."""

from dataclasses import asdict, replace
from io import BytesIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from transport.history import (ARCHIVE_END, ARCHIVE_START, CATALOG_VERSION, TIME_ZONE, HistoricalAnchor,
                               HistoricalCatalog, HistoricalSite, HistoricalSummary, HourPattern,
                               historical_intelligence, match_station)
from transport.http import ProviderError, RequestBudget
from transport.nlr import NlrClient, station
from transport.ors import OrsClient
from transport.planning import PlanOptions
from transport.scenario import synthetic_journey
from transport.transportation import TransportationService
from transport.vehicle import EXAMPLE_VEHICLES

TOKEN = "synthetic-history-fixture-token"
VEHICLE = EXAMPLE_VEHICLES["compact"]
COORD = (1.0, 0.0)
SUMMARY = HistoricalSummary(
    "2019-01-01", "2020-12-31", 2, 4, 24, 144, 6, 15, 22, 5500, 23, 3000, 13, 310, 55800, .05, 3
)
HOUR = HourPattern(2, 8, 24, 12, 2, 12, 12, 55800, 55800 / 43200, 3, "quieter")
ANCHOR = HistoricalAnchor("Synthetic Harbor Library", "12 North Sample Avenue", "Synthetic City",
                          "California", "United States", *COORD, ("J1772", "NEMA 5-20R"))
FIXTURE = ROOT / "tests/fixtures/phase9b2_journey.json"


def registry(**changes):
    return dict({"id": 101, "fuel_type_code": "ELEC", "station_name": "Synthetic Harbor Library EV Charging",
                 "street_address": "12 N Sample Ave., Unit 2", "city": "Synthetic City",
                 "state": "CA", "country": "US", "longitude": COORD[0], "latitude": COORD[1],
                 "ev_connector_types": ["J1772"], "access_code": "public", "status_code": "E",
                 "restricted_access": False, "station_phone": "synthetic-unpublished-test-phone"}, **changes)


def catalog(*sites):
    return HistoricalCatalog(sites or (HistoricalSite("synthetic-site-a", (ANCHOR,), SUMMARY, (HOUR,)),))


def response(value):
    return BytesIO(json.dumps(value).encode())


def status_error(request, status, retry_after=None):
    return HTTPError(request.full_url, status, TOKEN, {"Retry-After": retry_after or "0"}, BytesIO(TOKEN.encode()))


class HistoricalMatchTests(unittest.TestCase):
    def test_normalized_address_name_distance_and_equipment_match(self):
        listing = station(registry(ev_connector_types=["NEMA520"]))
        match = match_station(listing, catalog())
        self.assertEqual((match.status, match.confidence, match.reason),
                         ("matched", "high", "address_and_name"))
        candidate, = match.candidates
        self.assertEqual(candidate.equipment, "overlap")
        self.assertEqual(candidate.distance_m, 0)
        self.assertEqual(match.site_id, "synthetic-site-a")

    def test_nearby_address_is_moderate_and_equipment_disagreement_is_exposed(self):
        match = match_station(station(registry(station_name="Synthetic Branch Renovation",
                                              ev_connector_types=["TESLA"], longitude=1.0004)), catalog())
        self.assertEqual((match.status, match.confidence, match.reason),
                         ("matched", "moderate", "address_and_nearby"))
        self.assertEqual(match.candidates[0].equipment, "different")

    def test_name_and_compatible_equipment_can_match_when_street_is_missing(self):
        match = match_station(station(registry(street_address=None, longitude=1.0002)), catalog())
        self.assertEqual(match.reason, "name_and_equipment_nearby")
        unknown = match_station(station(registry(street_address=None, ev_connector_types=None)), catalog())
        self.assertEqual(unknown.status, "unmatched")

    def test_coordinates_only_never_match_even_at_zero_distance(self):
        listing = station(registry(street_address=None, station_name=None, ev_connector_types=None))
        match = match_station(listing, catalog())
        self.assertEqual((match.status, match.reason), ("unmatched", "insufficient_identity_evidence"))
        self.assertEqual(match.candidates, ())

    def test_conflicts_within_one_anchor_or_wrong_locality_do_not_match(self):
        for fields in ({"street_address": "13 N Sample Ave."}, {"city": "Another Synthetic City"},
                       {"country": "CA"}, {"longitude": 1.02}):
            with self.subTest(fields=fields):
                self.assertEqual(match_station(station(registry(**fields)), catalog()).status, "unmatched")

    def test_numbered_facilities_do_not_collapse_on_name(self):
        numbered = replace(ANCHOR, name="Synthetic Public Garage 1")
        site = HistoricalSite("garage", (numbered,), SUMMARY, (HOUR,))
        listing = station(registry(street_address=None, station_name="Synthetic Public Garage 2"))
        self.assertEqual(match_station(listing, catalog(site)).status, "unmatched")

    def test_matching_evidence_cannot_be_combined_across_anchors(self):
        name_only = replace(ANCHOR, address="14 North Sample Avenue")
        street_only = replace(ANCHOR, name="Synthetic Mall Garage", longitude=1.0012)
        site = HistoricalSite("mixed", (name_only, street_only), SUMMARY, (HOUR,))
        self.assertEqual(match_station(station(registry()), catalog(site)).status, "unmatched")

    def test_ambiguous_distinct_sites_return_no_historical_profile(self):
        same = HistoricalSite("synthetic-site-b", (replace(ANCHOR, longitude=1.0001),), SUMMARY, (HOUR,))
        data = historical_intelligence(station(registry()), catalog(catalog().sites[0], same))
        self.assertEqual(data.status, "ambiguous")
        self.assertIsNone(data.match.site_id)
        self.assertIsNone(data.summary)
        self.assertEqual(len(data.match.candidates), 2)

    def test_multiple_anchors_at_one_site_produce_one_candidate(self):
        site = replace(catalog().sites[0], anchors=(ANCHOR, replace(ANCHOR, longitude=1.00005)))
        match = match_station(station(registry()), catalog(site))
        self.assertEqual((match.status, len(match.candidates)), ("matched", 1))

    def test_missing_coordinates_never_uses_name_or_address_alone(self):
        match = match_station(station(registry(latitude=None)), catalog())
        self.assertEqual(match.reason, "missing_station_coordinates")

    def test_matched_profile_exposes_coverage_stats_and_marginals(self):
        data = historical_intelligence(station(registry()), catalog())
        self.assertEqual(data.status, "available")
        self.assertEqual(data.data_kind, "historical_observations")
        self.assertEqual((data.archive_start, data.archive_end, data.timezone), (ARCHIVE_START, ARCHIVE_END, TIME_ZONE))
        self.assertEqual(data.weekday_arrivals, (0, 24, 0, 0, 0, 0, 0))
        self.assertEqual(data.hour_arrivals[8], 24)
        self.assertEqual(data.hourly[0].activity_band, "quieter")
        self.assertEqual(data.quieter_periods, ((2, 8),))
        self.assertEqual(data.busier_periods, ())
        self.assertEqual(data.summary.average_energy_kwh, 6)
        self.assertEqual(data.summary.average_charging_seconds, 3000)
        self.assertEqual(data.summary.average_connection_seconds, 5500)
        self.assertEqual(data.summary.peak_occupied_ports, 3)

    def test_sparse_profile_preserves_counts_and_unknown_occupancy(self):
        sparse = replace(HOUR, arrival_sample_days=3, occupancy_sample_days=0, occupancy_sample_hours=0,
                         average_observed_occupied_ports=None, peak_occupied_ports=None,
                         activity_band="insufficient_coverage")
        site = replace(catalog().sites[0], hourly=(sparse,))
        data = historical_intelligence(station(registry()), catalog(site))
        self.assertEqual(data.status, "insufficient_coverage")
        self.assertEqual(data.hourly[0].arrivals, 24)
        self.assertIsNone(data.hourly[0].average_observed_occupied_ports)
        self.assertEqual(data.hourly[0].activity_band, "insufficient_coverage")
        self.assertEqual(data.quieter_periods, ())

    def test_catalog_roundtrip_and_duplicate_keys_rejected(self):
        value = {"version": CATALOG_VERSION, "archive_start": ARCHIVE_START, "archive_end": ARCHIVE_END,
                 "timezone": TIME_ZONE, "sites": [asdict(catalog().sites[0])]}
        with TemporaryDirectory() as temp:
            path = Path(temp) / "history.json"
            path.write_text(json.dumps(value))
            self.assertEqual(HistoricalCatalog.load(path), catalog())
            value["sites"].append(value["sites"][0])
            path.write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                HistoricalCatalog.load(path)


class TransportationServiceTests(unittest.TestCase):
    def test_afdc_station_coordinates_survive_each_endpoint_and_cache_replay(self):
        longitude, latitude = -12.345678, 0.0
        row = registry(longitude=longitude, latitude=latitude)
        search = {"fuel_stations": [row], "total_results": 1}
        opener = Mock(side_effect=[response(search), response({"alt_fuel_station": row}), response(search)])
        nlr = NlrClient(TOKEN, opener=opener)
        history = catalog(replace(catalog().sites[0], anchors=(
            replace(ANCHOR, longitude=longitude, latitude=latitude),)))
        query_center = (longitude + 0.002, latitude + 0.003)
        geometry = {"type": "LineString", "coordinates": (query_center, (longitude + 0.007, latitude + 0.003))}
        budget = RequestBudget(3, nlr=3)
        lookup = (
            (lambda budget: nlr.nearby(*query_center, budget=budget), lambda found: found.stations[0]),
            (lambda budget: nlr.details(101, budget=budget), lambda found: found.station),
            (lambda budget: nlr.along_route(geometry, budget=budget), lambda found: found.stations[0]),
        )
        for call, read_station in lookup:
            fresh = call(budget)
            replay_budget = RequestBudget()
            replay = call(replay_budget)
            self.assertTrue(replay.source.cache_hit)
            self.assertEqual(replay.source.fetched_at, fresh.source.fetched_at)
            self.assertEqual(replay_budget.counts()["total"], 0)
            for result in (fresh, replay):
                found = read_station(result)
                self.assertEqual((found.longitude, found.latitude), (longitude, latitude))
                self.assertEqual(historical_intelligence(found, history).match.site_id, "synthetic-site-a")
        self.assertEqual(opener.call_count, 3)

    def test_absent_and_null_afdc_coordinates_never_inherit_the_search_center(self):
        omitted = registry(id=102)
        del omitted["longitude"]
        rows = [registry(latitude=None), omitted]
        opener = Mock(return_value=response({"fuel_stations": rows, "total_results": 2}))
        nlr = NlrClient(TOKEN, opener=opener)
        service = TransportationService(nlr, None, catalog())
        for budget in (RequestBudget(1, nlr=1), RequestBudget()):
            output = service.nearby(COORD, budget=budget)
            self.assertEqual(output.status, "ok")
            first, second = output.data.stations
            self.assertEqual((first.longitude, first.latitude), (COORD[0], None))
            self.assertEqual((second.longitude, second.latitude), (None, COORD[1]))
            for found in output.data.stations:
                self.assertEqual(found.historical.match.reason, "missing_station_coordinates")
        self.assertEqual(opener.call_count, 1)

    def test_invalid_non_null_afdc_coordinates_return_a_provider_error(self):
        for fields in ({"latitude": 91}, {"longitude": "1.0"}):
            with self.subTest(fields=fields):
                nlr = NlrClient(TOKEN, opener=Mock(return_value=response(
                    {"alt_fuel_station": registry(**fields)})))
                with self.assertRaises(ProviderError) as caught:
                    nlr.details(101, budget=RequestBudget(1, nlr=1))
                self.assertEqual(caught.exception.code, "malformed_response")
                self.assertEqual(len(nlr._cache), 0)

    def test_cached_station_search_zero_budget_and_missing_prices(self):
        external = registry(ev_pricing=None)
        nlr = NlrClient(TOKEN, opener=Mock(return_value=response({"fuel_stations": [external], "total_results": 1})))
        ors = OrsClient(TOKEN, opener=Mock(side_effect=AssertionError("Unexpected routing lookup")))
        nlr.nearby(*COORD)
        service = TransportationService(nlr, ors, catalog())
        output = service.nearby(COORD, vehicle=VEHICLE)
        self.assertEqual(output.status, "ok")
        self.assertEqual(output.requests["total"], 0)
        self.assertTrue(output.data.source.cache_hit)
        found, = output.data.stations
        self.assertEqual(found.historical.match.site_id, "synthetic-site-a")
        self.assertEqual(found.compatibility, "compatible")
        self.assertIsNone(found.pricing)
        self.assertNotIn("phone", asdict(found))
        self.assertEqual(nlr.request_count, 1)

    def test_station_details_incompatible_and_catalog_unavailable(self):
        nlr = NlrClient(TOKEN, opener=Mock(return_value=response(
            {"alt_fuel_station": registry(ev_connector_types=["CHADEMO"])})))
        ors = OrsClient(TOKEN, opener=Mock(side_effect=AssertionError))
        output = TransportationService(nlr, ors).details(101, vehicle=VEHICLE, budget=RequestBudget(1, nlr=1))
        self.assertEqual(output.data.station.compatibility, "incompatible")
        self.assertEqual(output.data.station.historical.status, "catalog_unavailable")
        self.assertEqual(output.requests["AFDC/NLR"], 1)

    def test_offline_cold_cache_blocks_first_request(self):
        opener = Mock(side_effect=AssertionError)
        service = TransportationService(NlrClient(TOKEN, opener=opener), OrsClient(TOKEN, opener=opener), catalog())
        result = service.nearby(COORD)
        self.assertEqual(result.status, "budget_exhausted")
        self.assertEqual(result.provider_errors[0]["code"], "request_budget_exhausted")
        opener.assert_not_called()

    def test_budget_counts_retries_without_leaking_keys(self):
        def timeout(req, **kwargs):
            raise status_error(req, 429)

        opener = Mock(side_effect=timeout)
        service = TransportationService(NlrClient(TOKEN, attempts=3, opener=opener, wait=Mock()), None)
        output = service.details(101, budget=RequestBudget(2, nlr=2))
        self.assertEqual(output.status, "budget_exhausted")
        self.assertEqual(output.requests["total"], 2)
        self.assertEqual(opener.call_count, 2)
        self.assertNotIn(TOKEN, json.dumps(asdict(output)))

    def test_provider_authentication_failure_is_structured(self):
        def unauthorized(req, **kwargs):
            raise status_error(req, 403)

        service = TransportationService(NlrClient(TOKEN, opener=unauthorized), None)
        result = service.details(101, budget=RequestBudget(3, nlr=3))
        self.assertEqual(result.status, "provider_unavailable")
        self.assertEqual(result.provider_errors[0]["code"], "authentication")
        self.assertEqual(result.requests["total"], 1)

    def test_route_retained_when_corridor_budget_runs_out(self):
        start, end, nlr, ors = synthetic_journey(FIXTURE)
        output = TransportationService(nlr, ors).route(
            (start, end), vehicle=VEHICLE, corridor=True, budget=RequestBudget(1, nlr=1, ors=1))
        self.assertEqual(output.status, "partial")
        self.assertEqual(output.data.route.distance_m, 350000)
        self.assertAlmostEqual(output.data.energy.driving_energy_kwh, 59.5)
        self.assertIsNone(output.data.corridor)
        self.assertEqual(output.requests["AFDC/NLR"], 0)
        self.assertEqual(output.provider_errors[0]["code"], "request_budget_exhausted")

    def test_route_and_corridor_share_provider_budgets(self):
        start, end, nlr, ors = synthetic_journey(FIXTURE)
        result = TransportationService(nlr, ors, catalog()).route(
            (start, end), vehicle=VEHICLE, corridor=True, budget=RequestBudget(2, nlr=1, ors=1))
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.data.corridor.total_results, 3)
        self.assertEqual(result.requests["total"], 2)
        self.assertEqual(result.data.corridor.stations[0].historical.status, "unmatched")

    def test_complete_journey_enriches_stops_without_details_lookups(self):
        value = json.loads(FIXTURE.read_text())
        external = value["replies"]["along_route"][0]["response"]["fuel_stations"][0]
        external.update(station_name="Synthetic Harbor Library", street_address="12 N Sample Ave",
                        city="Synthetic City", state="CA", ev_pricing=None)
        with TemporaryDirectory() as temp:
            path = Path(temp) / "journey.json"
            path.write_text(json.dumps(value))
            with patch("transport.http.build_opener", side_effect=AssertionError):
                start, end, nlr, ors = synthetic_journey(path)
                output = TransportationService(nlr, ors, catalog()).plan(
                    start, end, VEHICLE, options=PlanOptions(corridor_sections=1, max_stops=2),
                    budget=RequestBudget(5, nlr=1, ors=4))
        self.assertEqual(output.status, "feasible")
        self.assertEqual(output.requests, {"AFDC/NLR": 1, "HeiGIT/ORS": 4, "total": 5})
        self.assertEqual(len(output.data.plan.itineraries), 2)
        stops = {item.station_id: item for item in output.data.charging_stations}
        self.assertEqual(stops[101].historical.match.site_id, "synthetic-site-a")
        self.assertIsNone(stops[101].pricing)
        self.assertTrue(all(item.estimated_charging_cost_usd is None for item in output.data.plan.itineraries))
        self.assertEqual(stops[102].historical.status, "unmatched")
        self.assertEqual(nlr.request_count, 1)

    def test_service_preserves_infeasible_journey(self):
        start, end, nlr, ors = synthetic_journey(FIXTURE)
        output = TransportationService(nlr, ors, catalog()).plan(
            start, end, VEHICLE, options=PlanOptions(max_stops=0), budget=RequestBudget(1, ors=1))
        self.assertEqual(output.status, "infeasible")
        self.assertEqual(output.data.charging_stations, ())
        self.assertEqual(nlr.request_count, 0)


if __name__ == "__main__":
    unittest.main()
