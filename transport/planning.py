"""Bounded, road-distance EV charging itinerary search."""

from dataclasses import dataclass, replace
from heapq import heappop, heappush
from itertools import zip_longest

from .http import ProviderError, RequestBudget, Source
from .itinerary import Candidate, Itinerary, evaluate
from .nlr import StationFilters
from .schemas import DrivingRoute, RoadLeg, Station, numeric
from .service import resolve_location
from .vehicle import TripEnergy, meets_energy, trip_energy


@dataclass(frozen=True)
class PlanOptions:
    corridor_miles: float = 2
    corridor_sections: int = 3
    records_per_section: int = 30
    max_candidates: int = 20
    max_stops: int = 4
    max_expansions: int = 2000
    max_validations: int = 4
    alternatives: int = 2
    detour_seconds_per_km: float = 25

    def __post_init__(self):
        numeric(self.corridor_miles, 0, 100)
        numeric(self.detour_seconds_per_km, 0, 3600)
        limits = (
            (self.corridor_sections, 1, 4), (self.records_per_section, 1, 100),
            (self.max_candidates, 1, 24), (self.max_stops, 0, 6),
            (self.max_expansions, 1, 10000), (self.max_validations, 1, 12),
            (self.alternatives, 0, 4),
        )
        if any(type(value) is not int or not low <= value <= high for value, low, high in limits):
            raise ValueError("Invalid planner search bounds")


@dataclass(frozen=True)
class PlanResult:
    status: str
    direct_trip: TripEnergy | None
    itineraries: tuple[Itinerary, ...]
    issues: tuple[str, ...]
    provider_errors: tuple[dict, ...]
    registry_records: int
    duplicates_removed: int
    matrix_candidates: int
    requests: dict
    endpoints: tuple[tuple[float, float], tuple[float, float]] | None = None
    reference_route: DrivingRoute | None = None
    registry_sources: tuple[Source, ...] = ()


@dataclass(frozen=True)
class JourneyWithStations:
    plan: PlanResult
    stations: tuple[Station, ...]
    candidates: tuple[Station, ...] = ()


def corridor_sections(route, requested):
    points = route.geometry["coordinates"]
    segments = len(points) - 1
    count = min(requested, segments)
    for i in range(count):
        start, end = segments * i // count, segments * (i + 1) // count
        yield {"type": "LineString", "coordinates": points[start:end + 1]}


def candidate_for(station, connectors, corridor_miles):
    """Return a candidate or identify metadata that could hide a feasible stop."""
    if (station.access_code not in (None, "public") or station.registry_status_code not in (None, "E")
            or station.restricted_access is True
            or (station.distance_miles is not None and station.distance_miles > corridor_miles)):
        return None, None
    equipment = [
        plug for unit in station.charging_units or () for plug in unit.connectors or () if plug.port_count != 0
    ]
    advertised = set(station.connector_types or ()).union(plug.connector_type for plug in equipment)
    if advertised and connectors.isdisjoint(advertised):
        return None, None
    if station.connector_types == () and not advertised:
        return None, None
    compatible = [
        plug for plug in equipment
        if plug.connector_type in connectors and plug.power_kw is not None and plug.power_kw >= 0.001
    ]
    if (station.access_code is None or station.registry_status_code is None or station.restricted_access is None
            or station.longitude is None or station.latitude is None or station.distance_miles is None
            or not compatible):
        issue = "station_power_unknown" if not compatible and connectors.intersection(advertised) else "station_metadata_incomplete"
        return None, issue
    plug = max(compatible, key=lambda item: (item.power_kw, item.connector_type))
    return Candidate(station, plug.connector_type, plug.power_kw), None


def discover_candidates(nlr, route, vehicle, options, budget, issues, errors, sources):
    filters = StationFilters(connector=",".join(sorted(vehicle.compatible_connectors)))
    groups = []
    seen_records = set()
    registry_records = 0
    per_station = {}
    conflicts = set()
    missing = {}
    connectors = set(vehicle.compatible_connectors)
    for geometry in corridor_sections(route, options.corridor_sections):
        try:
            found = nlr.along_route(geometry, distance_miles=options.corridor_miles,
                                    limit=options.records_per_section, filters=filters, budget=budget)
        except ProviderError as exc:
            issues.add("corridor_lookup_incomplete")
            errors.append(exc.as_dict())
            break
        sources.append(found.source)
        if found.total_results > len(found.stations) or len(found.stations) > options.records_per_section:
            issues.add("corridor_results_truncated")
        group = {}
        for station in found.stations[:options.records_per_section]:
            registry_records += 1
            seen_records.add(station.station_id)
            record = replace(station, distance_miles=None)
            previous = per_station.setdefault(station.station_id, record)
            if previous != record:
                conflicts.add(station.station_id)
            candidate, issue = candidate_for(station, connectors, options.corridor_miles)
            if issue:
                missing[station.station_id] = issue
            if candidate is None:
                continue
            group[station.station_id] = candidate
        groups.append(sorted(group.values(), key=lambda item: (item.station.distance_miles, item.station.station_id)))

    valid = {item.station.station_id for group in groups for item in group} - conflicts
    if conflicts:
        issues.add("conflicting_station_records")
    missing_ids = missing.keys() - valid
    if missing_ids:
        issues.add("station_metadata_incomplete")
        issues.update(missing[station_id] for station_id in missing_ids)
    if len(valid) > options.max_candidates:
        issues.add("candidate_limit_reached")
    ordered = {}
    for row in zip_longest(*groups):
        for candidate in row:
            if candidate is not None and candidate.station.station_id in valid:
                ordered.setdefault(candidate.station.station_id, candidate)
    return tuple(ordered.values())[:options.max_candidates], registry_records, registry_records - len(seen_records)


def matrix_edges(matrix):
    return tuple(tuple(
        RoadLeg(distance, seconds) if distance is not None and seconds is not None else None
        for distance, seconds in zip(distances, durations)
    ) for distances, durations in zip(matrix.distances_m, matrix.durations_s))


def find_paths(vehicle, points, candidates, edges, route, options, issues):
    """Search simple directed paths and keep only the best matrix-ranked finalists."""
    end = len(points) - 1
    queue = [(0.0, (0,), vehicle.starting_kwh)]
    finalists = []
    expanded = 0
    valid_paths = 0
    while queue and expanded < options.max_expansions:
        priority, path, arrival = heappop(queue)
        expanded += 1
        current = path[-1]
        departure = max(arrival, vehicle.limit_kwh) if current else arrival
        to_visit = (end,) if len(path) - 1 >= options.max_stops else range(1, end + 1)
        for nxt in to_visit:
            if nxt in path or (nxt == end and not current):
                continue
            leg = edges[current][nxt]
            if leg is None:
                issues.add("matrix_legs_missing")
                continue
            spent = vehicle.driving_energy(leg.distance_m)
            if not meets_energy(departure, vehicle.reserve_kwh + spent):
                continue
            remaining = max(vehicle.reserve_kwh, departure - spent)
            next_path = (*path, nxt)
            if nxt != end:
                next_priority = priority + leg.duration_s + leg.distance_m / 1000 * options.detour_seconds_per_km
                heappush(queue, (next_priority, next_path, remaining))
                continue
            itinerary = evaluate(
                vehicle, tuple(points[i] for i in next_path), tuple(candidates[i - 1] for i in path[1:]),
                tuple(edges[a][b] for a, b in zip(next_path, next_path[1:])),
                route.distance_m, options.detour_seconds_per_km, route.source, route.attribution,
            )
            if itinerary is not None:
                valid_paths += 1
                finalists.append((itinerary.score_s, next_path))
                finalists.sort()
                del finalists[options.max_validations:]
    if queue:
        issues.add("expansion_limit_reached")
    if valid_paths > options.max_validations:
        issues.add("validation_shortlist_limited")
    return [path for _, path in finalists]


def plan_journey(nlr, ors, origin, destination, vehicle, *, options=PlanOptions(), budget=None, country=None):
    """Return only road-validated recommendations. Default budget permits cache hits only."""
    return plan_with_stations(nlr, ors, origin, destination, vehicle,
                              options=options, budget=budget, country=country).plan


def plan_with_stations(nlr, ors, origin, destination, vehicle, *, options=PlanOptions(), budget=None, country=None):
    """Carry original registry rows for recommended stops through without extra requests."""
    budget = RequestBudget() if budget is None else budget
    issues, errors = set(), []
    direct = endpoints = route = None
    registry_sources = []
    candidates = ()
    registry_records = duplicates = candidate_count = 0

    def result(status, itineraries=(), stations=()):
        plan = PlanResult(status, direct, tuple(itineraries), tuple(sorted(issues)), tuple(errors),
                          registry_records, duplicates, candidate_count, budget.counts(),
                          endpoints, route, tuple(registry_sources))
        return JourneyWithStations(plan, tuple(stations), tuple(candidate.station for candidate in candidates))

    try:
        start = resolve_location(ors, origin, country=country, budget=budget)
        end = resolve_location(ors, destination, country=country, budget=budget)
        endpoints = (start, end)
        route = ors.directions(endpoints, budget=budget)
    except ProviderError as exc:
        errors.append(exc.as_dict())
        issues.add("reference_route_unavailable")
        return result("insufficient_data")
    direct = trip_energy(vehicle, route.distance_m)
    if direct.no_stop_feasible:
        itinerary = evaluate(vehicle, (start, end), (), (RoadLeg(route.distance_m, route.duration_s),),
                             route.distance_m, options.detour_seconds_per_km, route.source, route.attribution)
        return result("feasible", (replace(itinerary, geometry=route.geometry),))
    if options.max_stops == 0:
        issues.add("charging_stops_disabled")
        return result("infeasible")

    candidates, registry_records, duplicates = discover_candidates(
        nlr, route, vehicle, options, budget, issues, errors, registry_sources)
    candidate_count = len(candidates)
    if not candidates:
        return result("insufficient_data" if issues else "infeasible")

    points = (start, *(candidate.coordinates for candidate in candidates), end)
    try:
        matrix = ors.matrix(points, budget=budget)
    except ProviderError as exc:
        errors.append(exc.as_dict())
        issues.add("matrix_unavailable")
        return result("insufficient_data")
    paths = find_paths(vehicle, points, candidates, matrix_edges(matrix), route, options, issues)

    verified = []
    for path in paths:
        locations = tuple(points[i] for i in path)
        selected = tuple(candidates[i - 1] for i in path[1:-1])
        try:
            routed = ors.route_legs(locations, budget=budget)
        except ProviderError as exc:
            errors.append(exc.as_dict())
            issues.add("route_validation_unavailable")
            if exc.code == "request_budget_exhausted":
                break
            continue
        itinerary = evaluate(vehicle, locations, selected, routed.legs, route.distance_m,
                             options.detour_seconds_per_km, routed.source, routed.attribution)
        if itinerary is None:
            issues.add("matrix_itinerary_failed_route_validation")
            continue
        verified.append(replace(itinerary, geometry=routed.geometry))
    if verified:
        verified.sort(key=lambda item: (item.score_s, tuple(stop.station_id for stop in item.stops)))
        itineraries = verified[:options.alternatives + 1]
        retained = {stop.station_id for itinerary in itineraries for stop in itinerary.stops}
        return result("feasible", itineraries,
                      (candidate.station for candidate in candidates if candidate.station.station_id in retained))
    return result("insufficient_data" if issues else "infeasible")
