"""HeiGIT geocoding, driving and distance matrix client."""

from .http import JsonClient, api_key
from .schemas import (DistanceMatrix, DrivingRoute, GeocodedPlace, Geocoding, RoadLeg, RoutedLegs, array,
                      numeric, optional, point, positions)

ATTRIBUTION = "© openrouteservice by HeiGIT | Data from OpenStreetMap"
ROUTING = "/openrouteservice/v2"


def features(response):
    if response["type"] != "FeatureCollection":
        raise ValueError("Expected a FeatureCollection")
    records = array(response["features"])
    if any(not isinstance(item, dict) or item.get("type") != "Feature" for item in records):
        raise ValueError("Expected GeoJSON features")
    return records


def geocoded(response):
    places = []
    for feature in features(response):
        geometry, properties = feature["geometry"], feature["properties"]
        if geometry["type"] != "Point" or not isinstance(properties["label"], str):
            raise ValueError("Invalid geocoding feature")
        confidence = properties.get("confidence")
        places.append(GeocodedPlace(
            properties["label"], point(geometry["coordinates"]), optional(properties, "layer", str),
            None if confidence is None else numeric(confidence, 0, 1),
            optional(properties, "source", str),
        ))
    return tuple(places)


def driving_route(response):
    feature = features(response)[0]
    geometry = feature["geometry"]
    if geometry["type"] != "LineString":
        raise ValueError("Expected a driving LineString")
    summary = feature["properties"]["summary"]
    return ({"type": "LineString", "coordinates": positions(geometry["coordinates"])},
            numeric(summary["distance"]), numeric(summary["duration"]))


def routed_legs(response, expected):
    legs, _ = _routed_legs_with_geometry(response, expected)
    return legs


def _routed_legs_with_geometry(response, expected):
    segments = array(features(response)[0]["properties"]["segments"])
    if len(segments) != expected:
        raise ValueError("Unexpected number of route segments")
    legs = tuple(RoadLeg(numeric(segment["distance"]), numeric(segment["duration"])) for segment in segments)
    geometry, distance, duration = driving_route(response)
    # ORS rounds the summary and each segment independently.
    tolerance = 0.11 * len(legs)
    if (abs(sum(leg.distance_m for leg in legs) - distance) > tolerance
            or abs(sum(leg.duration_s for leg in legs) - duration) > tolerance):
        raise ValueError("Route segments do not reconcile to the summary")
    return legs, geometry


def matrix_values(values, rows, columns):
    values = array(values)
    if len(values) != rows or any(len(array(row)) != columns for row in values):
        raise ValueError("Unexpected matrix dimensions")
    return tuple(tuple(None if cell is None else numeric(cell) for cell in row) for row in values)


def indices(values, length):
    result = tuple(range(length)) if values is None else tuple(values)
    if not result or any(type(index) is not int or not 0 <= index < length for index in result):
        raise ValueError("Invalid matrix indices")
    return result


class OrsClient(JsonClient):
    def __init__(self, key=None, *, cache_seconds=300, **options):
        super().__init__("HeiGIT/ORS", "https://api.heigit.org", "Authorization",
                         api_key("ORS_API_KEY") if key is None else key, cache_seconds=cache_seconds, **options)

    def geocode(self, text, *, limit=5, country=None, budget=None):
        if not isinstance(text, str) or not text.strip() or type(limit) is not int or not 1 <= limit <= 40:
            raise ValueError("Expected a place name or address and a result limit of 1–40")
        query = {"text": text.strip(), "size": limit}
        if country:
            query["boundary.country"] = country
        result, source = self.request("geocode", "/pelias/v1/search", geocoded, query=query, cache=False,
                                      budget=budget)
        return Geocoding(result, source, ATTRIBUTION)

    def directions(self, coordinates, *, budget=None):
        points = positions(coordinates, maximum=50)
        payload = {"coordinates": points, "instructions": False, "units": "m"}
        result, source = self.request("directions", ROUTING + "/directions/driving-car/geojson",
                                      driving_route, payload=payload, accept="application/geo+json", budget=budget)
        return DrivingRoute(*result, source, ATTRIBUTION)

    def route_legs(self, coordinates, *, budget=None):
        points = positions(coordinates, maximum=50)
        payload = {"coordinates": points, "instructions": True, "units": "m"}
        (legs, geometry), source = self.request(
            "route_legs", ROUTING + "/directions/driving-car/geojson",
            lambda response: _routed_legs_with_geometry(response, len(points) - 1),
            payload=payload, accept="application/geo+json", budget=budget)
        return RoutedLegs(legs, source, ATTRIBUTION, geometry)

    def matrix(self, coordinates, *, sources=None, destinations=None, budget=None):
        points = positions(coordinates, minimum=1)
        origins = indices(sources, len(points))
        targets = indices(destinations, len(points))
        if len(origins) * len(targets) > 3500 or len(points) > 3500:
            raise ValueError("Matrix exceeds the 3,500 location pair limit")
        payload = {"locations": points, "sources": origins, "destinations": targets,
                   "metrics": ["distance", "duration"], "units": "m"}

        def parse(response):
            return tuple(matrix_values(response[key], len(origins), len(targets))
                         for key in ("distances", "durations"))

        (distances, durations), source = self.request(
            "matrix", ROUTING + "/matrix/driving-car", parse, payload=payload, budget=budget)
        return DistanceMatrix(distances, durations, origins, targets, source, ATTRIBUTION)
