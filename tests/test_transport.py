"""Offline Phase 9B.1 provider contract and resilience tests."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from transport.__main__ import main
from transport.http import NoRedirect, ProviderError, api_key
from transport.nlr import NlrClient, StationFilters
from transport.ors import OrsClient
from transport.service import discover_corridor, drive

KEY = "fixture-secret-never-print"
POINTS = [(-122.4, 37.8), (-122.1, 37.4), (-121.9, 37.3)]
STATION = {
    "id": 123, "fuel_type_code": "ELEC", "station_name": "Fixture station", "status_code": "E",
    "latitude": 37.4, "longitude": -122.1, "access_code": "public", "ev_level1_evse_num": 0,
    "ev_connector_types": ["J1772"], "access_days_time": "24 hours daily",
    "ev_pricing": "$0.25/kWh", "updated_at": "2026-12-01T00:00:00Z",
    "ev_charging_units": [{"charging_level": "2", "port_count": 1,
                           "connectors": {"J1772": {"port_count": 1, "power_kw": 7.2}}}],
}
SEARCH = {"fuel_stations": [STATION], "total_results": 12}
PLACE = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "Point", "coordinates": POINTS[0]},
     "properties": {"label": "Fixture, CA", "layer": "locality", "confidence": 1, "source": "whosonfirst"}},
]}
ROUTE = {"type": "FeatureCollection", "features": [
    {"type": "Feature", "geometry": {"type": "LineString", "coordinates": POINTS},
     "properties": {"summary": {"distance": 26000, "duration": 2100}}},
]}


def response(payload):
    return BytesIO(json.dumps(payload).encode())


def http_error(status, retry_after=None):
    return HTTPError(f"https://example.test/{KEY}", status, KEY,
                     {"Retry-After": retry_after}, BytesIO(KEY.encode()))


class TransportTests(unittest.TestCase):
    def test_nearby_filters_and_normalization(self):
        opener = Mock(return_value=response(SEARCH))
        result = NlrClient(KEY, opener=opener).nearby(
            *POINTS[0], limit=3, filters=StationFilters("public", "E,P", "J1772", "2"))
        req = opener.call_args.args[0]
        url = urlsplit(req.full_url)
        self.assertEqual(url.netloc, "developer.nlr.gov")
        self.assertEqual(url.path, "/api/alt-fuel-stations/v1/nearest.json")
        self.assertEqual(req.get_header("X-api-key"), KEY)
        self.assertEqual(parse_qs(url.query), dict(
            access=["public"], status=["E,P"], fuel_type=["ELEC"], ev_connector_type=["J1772"],
            ev_charging_level=["2"], longitude=["-122.4"], latitude=["37.8"], radius=["5.0"], limit=["3"]))
        self.assertEqual(result.total_results, 12)
        station = result.stations[0]
        self.assertEqual(station.registry_status, "operational")
        self.assertEqual(station.access_hours, "24 hours daily")
        self.assertEqual(station.pricing, "$0.25/kWh")
        self.assertEqual(station.level_1_ports, 0)
        self.assertIsNone(station.level_2_ports)
        self.assertIsNone(station.restricted_access)
        self.assertEqual(station.charging_units[0].connectors[0].power_kw, 7.2)
        self.assertIsNone(station.charging_units[0].network)
        self.assertEqual(station.registry_updated_at, "2026-12-01T00:00:00Z")
        self.assertFalse(hasattr(station, "availability"))

    def test_station_details_and_non_ev(self):
        opener = Mock(side_effect=[response({"alt_fuel_station": STATION}),
                                   response({"alt_fuel_station": {"id": 124, "fuel_type_code": "CNG"}})])
        nlr = NlrClient(KEY, opener=opener)
        self.assertEqual(nlr.details(123).station.station_id, 123)
        self.assertTrue(opener.call_args.args[0].full_url.endswith("/123.json"))
        with self.assertRaises(ProviderError) as caught:
            nlr.details(124)
        self.assertEqual(caught.exception.code, "not_an_ev_station")

    def test_directions_and_corridor_use_full_geometry(self):
        ors_open = Mock(return_value=response(ROUTE))
        nlr_open = Mock(return_value=response(SEARCH))
        route = drive(OrsClient(KEY, opener=ors_open), POINTS)
        found = discover_corridor(NlrClient(KEY, opener=nlr_open), route)
        request = ors_open.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.heigit.org/openrouteservice/v2/directions/driving-car/geojson")
        self.assertEqual(request.get_header("Accept"), "application/geo+json")
        self.assertEqual(request.get_header("Authorization"), KEY)
        self.assertEqual(json.loads(request.data)["coordinates"], [list(point) for point in POINTS])
        self.assertEqual((route.distance_m, route.duration_s), (26000, 2100))
        route_request = nlr_open.call_args.args[0]
        self.assertEqual(route_request.get_method(), "POST")
        self.assertTrue(route_request.full_url.endswith("/nearby-route.json"))
        self.assertEqual(route_request.get_header("Content-type"), "application/x-www-form-urlencoded")
        form = parse_qs(route_request.data.decode())
        self.assertEqual(form["route"],
                         ["LINESTRING(-122.40000000 37.80000000,-122.10000000 37.40000000,-121.90000000 37.30000000)"])
        self.assertEqual(form["distance"], ["2.0"])
        self.assertEqual(found.stations[0].station_id, 123)

    def test_geocoding_address_and_no_match(self):
        empty = {"type": "FeatureCollection", "features": []}
        opener = Mock(side_effect=[response(PLACE), response(empty)])
        ors = OrsClient(KEY, opener=opener)
        place = ors.geocode("1 Fixture St", country="USA").places[0]
        self.assertEqual(place.coordinates, POINTS[0])
        self.assertEqual(place.data_source, "whosonfirst")
        url = urlsplit(opener.call_args.args[0].full_url)
        self.assertEqual(url.path, "/pelias/v1/search")
        self.assertEqual(parse_qs(url.query)["boundary.country"], ["USA"])
        self.assertNotIn(KEY, url.query)
        with self.assertRaises(ProviderError) as caught:
            drive(ors, ["Unknown", POINTS[1]])
        self.assertEqual(caught.exception.code, "no_match")

    def test_matrix_dimensions_and_nulls(self):
        opener = Mock(return_value=response({"distances": [[45, None]], "durations": [[10, None]]}))
        matrix = OrsClient(KEY, opener=opener).matrix(POINTS, sources=[1], destinations=[0, 2])
        self.assertEqual(matrix.distances_m, ((45, None),))
        self.assertEqual(matrix.durations_s, ((10, None),))
        self.assertEqual(matrix.source_indices, (1,))
        request = opener.call_args.args[0]
        self.assertTrue(request.full_url.endswith("/matrix/driving-car"))
        self.assertEqual(json.loads(request.data)["metrics"], ["distance", "duration"])

    def test_auth_errors_are_safe_and_never_retried(self):
        for status in (401, 403):
            with self.subTest(status=status):
                opener = Mock(side_effect=http_error(status))
                with self.assertRaises(ProviderError) as caught:
                    NlrClient(KEY, opener=opener).nearby(*POINTS[0])
                exc = caught.exception
                self.assertEqual((exc.code, exc.status), ("authentication", status))
                self.assertNotIn(KEY, str(exc) + repr(exc.as_dict()))
                self.assertIsNone(exc.__context__)
                self.assertEqual(opener.call_count, 1)

    def test_missing_credentials_prevent_http(self):
        opener = Mock()
        with self.assertRaises(ProviderError) as caught:
            OrsClient("", opener=opener).geocode("Palo Alto")
        self.assertEqual(caught.exception.code, "missing_or_invalid_credentials")
        opener.assert_not_called()

    def test_environment_credential_takes_precedence(self):
        with patch.dict(os.environ, {"NLR_API_KEY": KEY}):
            self.assertEqual(api_key("NLR_API_KEY"), KEY)

    def test_timeouts_have_bounded_retries(self):
        opener = Mock(side_effect=URLError(TimeoutError(KEY)))
        wait = Mock()
        client = OrsClient(KEY, opener=opener, wait=wait, timeout=2)
        with self.assertRaises(ProviderError) as caught:
            client.geocode("Palo Alto")
        self.assertEqual(caught.exception.code, "timeout")
        self.assertEqual(client.request_count, 3)
        self.assertEqual([item.kwargs["timeout"] for item in opener.call_args_list], [2, 2, 2])
        self.assertEqual([item.args[0] for item in wait.call_args_list], [0.5, 1.0])

    def test_rate_limit_short_retry_and_long_retry_after(self):
        opener = Mock(side_effect=[http_error(429, "2"), response(SEARCH), http_error(429, "3600")])
        wait = Mock()
        client = NlrClient(KEY, opener=opener, wait=wait, cache_seconds=0)
        client.nearby(*POINTS[0])
        wait.assert_called_once_with(2)
        with self.assertRaises(ProviderError) as caught:
            client.nearby(*POINTS[0])
        self.assertEqual((caught.exception.code, caught.exception.retry_after), ("rate_limited", 3600))
        self.assertEqual(client.request_count, 3)

    def test_malformed_payloads_and_provider_echo_are_not_cached(self):
        for payload in (KEY.encode(), b"[]", b"{}", b'{"features":null}',
                        json.dumps({"fuel_stations": [None], "total_results": 1}).encode(),
                        json.dumps(dict(SEARCH, unexpected=KEY)).encode()):
            with self.subTest(payload_length=len(payload)):
                opener = Mock(side_effect=[BytesIO(payload), response(SEARCH)])
                client = NlrClient(KEY, opener=opener)
                with self.assertRaises(ProviderError) as caught:
                    client.nearby(*POINTS[0])
                self.assertEqual(caught.exception.code, "malformed_response")
                self.assertNotIn(KEY, str(caught.exception))
                self.assertIsNone(caught.exception.__context__)
                self.assertEqual(client.nearby(*POINTS[0]).total_results, 12)
                self.assertEqual(client.request_count, 2)

    def test_malformed_route_and_matrix_are_structured_errors(self):
        for payload, call in (
            ({"type": "FeatureCollection", "features": []}, lambda client: client.directions(POINTS)),
            ({"distances": [[1]], "durations": [[1]]}, lambda client: client.matrix(POINTS)),
        ):
            client = OrsClient(KEY, opener=Mock(return_value=response(payload)))
            with self.assertRaises(ProviderError) as caught:
                call(client)
            self.assertEqual(caught.exception.code, "malformed_response")

    def test_cache_expiry_timestamp_filter_key_and_eviction(self):
        opener = Mock(side_effect=[response(SEARCH) for _ in range(132)])
        clock = Mock(return_value=10)
        client = NlrClient(KEY, opener=opener, clock=clock, cache_seconds=20)
        first = client.nearby(*POINTS[0])
        cached = client.nearby(*POINTS[0])
        self.assertTrue(cached.source.cache_hit)
        self.assertEqual(first.source.fetched_at, cached.source.fetched_at)
        clock.return_value = 30
        self.assertFalse(client.nearby(*POINTS[0]).source.cache_hit)
        client.nearby(*POINTS[0], filters=StationFilters(level="2"))
        for limit in range(1, 130):
            client.nearby(*POINTS[0], limit=limit)
        self.assertEqual(len(client._cache), 128)
        self.assertEqual(client.request_count, 131)

    def test_ors_caches_routes_and_keeps_geocoding_uncached(self):
        opener = Mock(side_effect=[response(PLACE), response(PLACE), response(ROUTE)])
        client = OrsClient(KEY, opener=opener)
        for _ in range(2):
            self.assertFalse(client.geocode("Fixture").source.cache_hit)
        route = client.directions(POINTS)
        route.geometry.clear()
        cached = client.directions(POINTS)
        self.assertEqual(cached.geometry["type"], "LineString")
        self.assertTrue(cached.source.cache_hit)
        self.assertEqual(cached.source.fetched_at, route.source.fetched_at)
        self.assertEqual(client.request_count, 3)

    def test_invalid_inputs_do_not_make_requests(self):
        opener = Mock()
        nlr, ors = NlrClient(KEY, opener=opener), OrsClient(KEY, opener=opener)
        for call in (lambda: nlr.nearby(185, 0),
                     lambda: nlr.nearby(0, 0, filters=StationFilters(status="live")),
                     lambda: nlr.along_route({"type": "LineString", "coordinates": [POINTS[0]]}),
                     lambda: ors.directions(POINTS[:1]),
                     lambda: ors.matrix(POINTS * 20)):
            with self.assertRaises(ValueError):
                call()
        opener.assert_not_called()

    def test_redirect_handler_refuses_to_forward_key(self):
        self.assertIsNone(NoRedirect().redirect_request(None, None, 302, "", {}, "https://example.test"))

    def test_cli_outputs_results_and_safe_errors(self):
        client = NlrClient(KEY, opener=Mock(side_effect=[response(SEARCH), http_error(401)]))
        with patch("transport.__main__.NlrClient", return_value=client):
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(main(["nearby", "-122.4", "37.8"]), 0)
            self.assertEqual(json.loads(out.getvalue())["result"]["total_results"], 12)
            err = StringIO()
            with redirect_stderr(err):
                self.assertEqual(main(["details", "123"]), 1)
            self.assertEqual(json.loads(err.getvalue())["error"]["code"], "authentication")
            self.assertNotIn(KEY, out.getvalue() + err.getvalue())


if __name__ == "__main__":
    unittest.main()
