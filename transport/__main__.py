"""Command-line entry point for ChargeIQ transport lookups."""

import argparse
from dataclasses import asdict
import json
import sys

from .http import ProviderError
from .nlr import NlrClient, StationFilters
from .ors import OrsClient
from .service import discover_corridor, drive, resolve_location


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
    return parser


def main(argv=None):
    args = command_parser().parse_args(argv)
    clients = {}

    def client(name, factory):
        if name not in clients:
            clients[name] = factory()
        return clients[name]

    def request_counts():
        return {name: item.request_count for name, item in clients.items()}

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
    return 0


if __name__ == "__main__":
    sys.exit(main())
