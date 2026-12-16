"""Command-line entry point for ChargeIQ transport lookups."""

import argparse
from dataclasses import asdict
import json
import sys

from .http import ProviderError, RequestBudget
from .nlr import NlrClient, StationFilters
from .ors import OrsClient
from .planning import PlanOptions, plan_journey
from .scenario import synthetic_journey
from .service import discover_corridor, drive, resolve_location
from .vehicle import METERS_PER_MILE, charging_estimate, load_vehicle, trip_energy


def station_arguments(parser, distance, default):
    parser.add_argument(distance, type=float, default=default)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--access", choices=("public", "private", "all"), default="public")
    parser.add_argument("--status", default="E", help="Registry status codes E, P, T, or all")
    parser.add_argument("--connector", default="all", help="AFDC connector code(s)")
    parser.add_argument("--level", choices=("all", "1", "2", "dc_fast"), default="all")


def command_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    nearby = commands.add_parser("nearby", help="Find stations around a coordinate")
    nearby.add_argument("longitude", type=float)
    nearby.add_argument("latitude", type=float)
    station_arguments(nearby, "--radius-miles", 5)
    details = commands.add_parser("details", help="Look up an AFDC EV station by ID")
    details.add_argument("station_id", type=int)
    geocode = commands.add_parser("geocode", help="Find matching addresses or cities")
    geocode.add_argument("text")
    geocode.add_argument("--country")
    geocode.add_argument("--limit", type=int, default=5)
    route = commands.add_parser("route", help="Route between cities or addresses")
    route.add_argument("start")
    route.add_argument("end")
    route.add_argument("--via", action="append", default=[], help="Repeat for ordered waypoints")
    route.add_argument("--country")
    route.add_argument("--stations", action="store_true", help="Search for stations along the route")
    station_arguments(route, "--distance-miles", 2)
    matrix = commands.add_parser("matrix", help="Calculate road distances and durations between places")
    matrix.add_argument("locations", nargs="+")
    matrix.add_argument("--country")
    trip = commands.add_parser("trip", help="Estimate battery range, trip energy, and optional charging")
    trip.add_argument("distance", type=float)
    trip.add_argument("--unit", choices=("m", "km", "mi"), default="km")
    trip.add_argument("--vehicle", default="compact", help="Example name or vehicle JSON file")
    trip.add_argument("--charge-kwh", type=float, help="Battery energy added")
    trip.add_argument("--station-kw", type=float)
    trip.add_argument("--rate-usd-per-kwh", type=float)
    plan = commands.add_parser("plan", help="Plan reserve-constrained charging stops")
    plan.add_argument("origin", nargs="?", help="Address, city, or longitude,latitude")
    plan.add_argument("destination", nargs="?", help="Address, city, or longitude,latitude")
    plan.add_argument("--fixture", help="Replay a synthetic fixture with no external network requests")
    plan.add_argument("--vehicle", default="compact", help="Example name or vehicle JSON file")
    plan.add_argument("--country")
    plan.add_argument("--request-limit", type=int)
    plan.add_argument("--nlr-limit", type=int)
    plan.add_argument("--ors-limit", type=int)
    plan.add_argument("--corridor-miles", type=float, default=2)
    plan.add_argument("--corridor-sections", type=int, default=3)
    plan.add_argument("--records-per-section", type=int, default=30)
    plan.add_argument("--max-candidates", type=int, default=20)
    plan.add_argument("--max-stops", type=int, default=4)
    plan.add_argument("--max-expansions", type=int, default=2000)
    plan.add_argument("--max-validations", type=int, default=4)
    plan.add_argument("--alternatives", type=int, default=2, help="Additional feasible itineraries")
    plan.add_argument("--detour-seconds-per-km", type=float, default=25)
    return parser


def parse_location(text):
    try:
        lon, lat = text.split(",")
        return float(lon), float(lat)
    except ValueError:
        return text


def plan_command(args, clients):
    vehicle = load_vehicle(args.vehicle)
    options = PlanOptions(
        corridor_miles=args.corridor_miles, corridor_sections=args.corridor_sections,
        records_per_section=args.records_per_section, max_candidates=args.max_candidates,
        max_stops=args.max_stops, max_expansions=args.max_expansions, max_validations=args.max_validations,
        alternatives=args.alternatives, detour_seconds_per_km=args.detour_seconds_per_km,
    )
    synthetic = args.fixture is not None
    total, nlr_limit, ors_limit = (
        explicit if explicit is not None else (example if synthetic else 0)
        for explicit, example in zip((args.request_limit, args.nlr_limit, args.ors_limit), (12, 4, 8))
    )
    budget = RequestBudget(total, nlr=nlr_limit, ors=ors_limit)
    if synthetic:
        if args.origin is not None or args.destination is not None:
            raise ValueError("A planning fixture supplies its own endpoints")
        start, end, clients["nlr"], clients["ors"] = synthetic_journey(args.fixture)
    else:
        if args.origin is None or args.destination is None:
            raise ValueError("Expected an origin and destination")
        start, end = parse_location(args.origin), parse_location(args.destination)
        clients["ors"] = OrsClient()
        clients["nlr"] = NlrClient()
    outcome = plan_journey(clients["nlr"], clients["ors"], start, end, vehicle,
                           options=options, budget=budget, country=args.country)
    code = {"feasible": 0, "infeasible": 3, "insufficient_data": 4}[outcome.status]
    return {"synthetic": synthetic, "vehicle": asdict(vehicle), "journey": asdict(outcome)}, code


def main(argv=None):
    args = command_parser().parse_args(argv)
    clients = {}

    def client(name, factory):
        if name not in clients:
            clients[name] = factory()
        return clients[name]

    def request_counts():
        return {name: item.request_count for name, item in clients.items()}

    exit_code = 0
    try:
        if args.command in ("nearby", "route"):
            filters = StationFilters(args.access, args.status, args.connector, args.level)
            filters.parameters()
        if args.command == "nearby":
            result = client("nlr", NlrClient).nearby(
                args.longitude, args.latitude, radius_miles=args.radius_miles, limit=args.limit, filters=filters)
        elif args.command == "details":
            result = client("nlr", NlrClient).details(args.station_id)
        elif args.command == "geocode":
            result = client("ors", OrsClient).geocode(args.text, limit=args.limit, country=args.country)
        elif args.command == "matrix":
            ors = client("ors", OrsClient)
            if len(args.locations) ** 2 > 3500:
                raise ValueError("Matrix exceeds the 3,500 location pair limit")
            result = ors.matrix([resolve_location(ors, name, country=args.country) for name in args.locations])
        elif args.command == "trip":
            vehicle = load_vehicle(args.vehicle)
            distance_m = args.distance * {"m": 1, "km": 1000, "mi": METERS_PER_MILE}[args.unit]
            result = {"vehicle": asdict(vehicle), "estimate": asdict(trip_energy(vehicle, distance_m))}
            if args.charge_kwh is not None:
                result["charging_estimate"] = asdict(charging_estimate(
                    vehicle, args.charge_kwh, args.station_kw, args.rate_usd_per_kwh))
            elif args.station_kw is not None or args.rate_usd_per_kwh is not None:
                raise ValueError("Expected --charge-kwh with a charging power or tariff")
        elif args.command == "plan":
            result, exit_code = plan_command(args, clients)
        else:
            route = drive(client("ors", OrsClient), [args.start, *args.via, args.end], country=args.country)
            result = {"route": asdict(route)}
            if args.stations:
                result["stations"] = asdict(discover_corridor(
                    client("nlr", NlrClient), route, distance_miles=args.distance_miles,
                    limit=args.limit, filters=filters))
    except ProviderError as exc:
        print(json.dumps({"error": exc.as_dict(), "requests": request_counts()}), file=sys.stderr)
        return 1
    except ValueError as exc:
        print(json.dumps({"error": {"code": "invalid_input", "message": str(exc)},
                          "requests": request_counts()}), file=sys.stderr)
        return 2
    print(json.dumps({"result": result if isinstance(result, dict) else asdict(result),
                      "requests": request_counts()}, indent=2, ensure_ascii=True))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
