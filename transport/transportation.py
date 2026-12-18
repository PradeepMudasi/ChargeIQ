"""Structured transportation services with shared attempt budgets and local history."""

from dataclasses import dataclass

from .history import HistoricalIntelligence, historical_intelligence, station_connectors
from .http import ProviderError, RequestBudget, Source
from .nlr import StationFilters
from .planning import PlanOptions, PlanResult, plan_with_stations
from .schemas import DrivingRoute
from .service import discover_corridor, drive, resolve_location
from .vehicle import TripEnergy, Vehicle, trip_energy


@dataclass(frozen=True)
class StationView:
    station_id: int
    name: str | None
    address: str | None
    city: str | None
    state: str | None
    longitude: float | None
    latitude: float | None
    distance_miles: float | None
    access_code: str | None
    access_hours: str | None
    restricted_access: bool | None
    registry_status_code: str | None
    connector_types: tuple[str, ...] | None
    compatibility: str
    pricing: str | None
    historical: HistoricalIntelligence


@dataclass(frozen=True)
class StationResults:
    stations: tuple[StationView, ...]
    total_results: int
    source: Source


@dataclass(frozen=True)
class StationDetails:
    station: StationView
    source: Source


@dataclass(frozen=True)
class RouteResults:
    route: DrivingRoute
    energy: TripEnergy | None
    corridor: StationResults | None = None


@dataclass(frozen=True)
class JourneyResults:
    vehicle: Vehicle
    plan: PlanResult
    charging_stations: tuple[StationView, ...]
    charging_candidates: tuple[StationView, ...] = ()


@dataclass(frozen=True)
class ServiceResult:
    status: str
    data: StationResults | StationDetails | RouteResults | JourneyResults | None
    provider_errors: tuple[dict, ...]
    requests: dict


def station_view(station, vehicle, catalog):
    connectors = station_connectors(station)
    connector_types = tuple(sorted(connectors)) if connectors else (() if station.connector_types == () else None)
    if vehicle is None:
        compatibility = "not_evaluated"
    elif connector_types is None:
        compatibility = "unknown"
    else:
        compatibility = "compatible" if connectors.intersection(vehicle.compatible_connectors) else "incompatible"
    return StationView(
        station.station_id, station.name, station.address, station.city, station.state,
        station.longitude, station.latitude, station.distance_miles, station.access_code, station.access_hours,
        station.restricted_access, station.registry_status_code, connector_types, compatibility,
        station.pricing, historical_intelligence(station, catalog),
    )


def result(budget, data=None, *, status="ok", errors=()):
    return ServiceResult(status, data, tuple(errors), budget.counts())


def failure(budget, error, data=None):
    if data is not None:
        status = "partial"
    else:
        status = {"request_budget_exhausted": "budget_exhausted", "not_found": "not_found",
                  "no_match": "not_found", "not_an_ev_station": "not_found"}.get(error.code, "provider_unavailable")
    return result(budget, data, status=status, errors=(error.as_dict(),))


class TransportationService:
    """Use existing providers and a snapshot-loaded catalog. Defaults to cache-only requests."""

    def __init__(self, nlr, ors, catalog=None):
        self.nlr = nlr
        self.ors = ors
        self.catalog = catalog

    def _station_results(self, found, vehicle):
        views = tuple(station_view(station, vehicle, self.catalog) for station in found.stations)
        return StationResults(views, found.total_results, found.source)

    def nearby(self, location, *, vehicle=None, radius_miles=5, limit=20,
               filters=StationFilters(), country=None, budget=None):
        budget = RequestBudget() if budget is None else budget
        try:
            lon, lat = resolve_location(self.ors, location, country=country, budget=budget)
            found = self.nlr.nearby(lon, lat, radius_miles=radius_miles, limit=limit, filters=filters, budget=budget)
        except ProviderError as error:
            return failure(budget, error)
        return result(budget, self._station_results(found, vehicle))

    def details(self, station_id, *, vehicle=None, budget=None):
        budget = RequestBudget() if budget is None else budget
        try:
            detail = self.nlr.details(station_id, budget=budget)
        except ProviderError as error:
            return failure(budget, error)
        return result(budget, StationDetails(station_view(detail.station, vehicle, self.catalog), detail.source))

    def route(self, locations, *, vehicle=None, country=None, corridor=False,
              corridor_miles=2, limit=20, filters=StationFilters(), budget=None):
        budget = RequestBudget() if budget is None else budget
        try:
            route = drive(self.ors, locations, country=country, budget=budget)
        except ProviderError as error:
            return failure(budget, error)
        energy = None if vehicle is None else trip_energy(vehicle, route.distance_m)
        if not corridor:
            return result(budget, RouteResults(route, energy))
        try:
            found = discover_corridor(self.nlr, route, distance_miles=corridor_miles,
                                      limit=limit, filters=filters, budget=budget)
        except ProviderError as error:
            return failure(budget, error, RouteResults(route, energy))
        return result(budget, RouteResults(route, energy, self._station_results(found, vehicle)))

    def plan(self, origin, destination, vehicle, *, options=PlanOptions(), country=None, budget=None):
        budget = RequestBudget() if budget is None else budget
        planned = plan_with_stations(self.nlr, self.ors, origin, destination, vehicle, options=options,
                                     country=country, budget=budget)
        plan = planned.plan
        stations = tuple(station_view(station, vehicle, self.catalog) for station in planned.stations)
        selected = {station.station_id: station for station in stations}
        candidates = tuple(selected[station.station_id] if station.station_id in selected
                           else station_view(station, vehicle, None) for station in planned.candidates)
        return result(budget, JourneyResults(vehicle, plan, stations, candidates),
                      status=plan.status, errors=plan.provider_errors)
