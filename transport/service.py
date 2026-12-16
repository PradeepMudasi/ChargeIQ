"""Compose geocoding, driving directions and corridor discovery."""

from .http import ProviderError
from .nlr import StationFilters
from .schemas import point


def resolve_location(ors, location, *, country=None, budget=None):
    """Resolve a text query or validate a longitude, latitude pair."""
    if not isinstance(location, str):
        return point(location)
    if budget is None:
        matches = ors.geocode(location, limit=1, country=country)
    else:
        matches = ors.geocode(location, limit=1, country=country, budget=budget)
    if not matches.places:
        raise ProviderError(ors.provider, "geocode", "no_match")
    return matches.places[0].coordinates


def drive(ors, locations, *, country=None, budget=None):
    """Route through input locations in the given order."""
    if not 2 <= len(locations) <= 50:
        raise ValueError("A driving route requires 2–50 locations")
    points = [resolve_location(ors, location, country=country, budget=budget) for location in locations]
    return ors.directions(points) if budget is None else ors.directions(points, budget=budget)


def discover_corridor(nlr, route, *, distance_miles=2, limit=20, filters=StationFilters(), budget=None):
    """Find registry stations near the actual driving geometry."""
    options = dict(distance_miles=distance_miles, limit=limit, filters=filters)
    if budget is not None:
        options["budget"] = budget
    return nlr.along_route(route.geometry, **options)
