"""ChargeIQ offline analytical serving CLI."""

import argparse
from dataclasses import asdict, is_dataclass
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

from .catalog import DEFAULT_ROOT, TABLES
from .engine import AnalyticalService
from .snapshot import ServingError, parse_json


def encode(value):
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError("Unexpected serving value")


def filters_from_cli(items):
    result = {}
    for item in items:
        field, separator, value = item.partition("=")
        if not separator or not field or field in result:
            raise ServingError("invalid_query", "Use distinct --filter field=value pairs.")
        try:
            value = json.loads(value)
        except ValueError:
            pass
        result[field] = value
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--max-age-hours", type=float)
    commands = parser.add_subparsers(dest="command", required=True)
    status = commands.add_parser("status")
    status.add_argument("--verify", action="store_true")
    query = commands.add_parser("query")
    query.add_argument("dataset", choices=TABLES)
    query.add_argument("--filter", action="append", default=[])
    query.add_argument("--date-from")
    query.add_argument("--date-to")
    query.add_argument("--bounds", nargs=4, type=float, metavar="COORD")
    query.add_argument("--sort")
    query.add_argument("--descending", action="store_true")
    rankings = commands.add_parser("rankings")
    rankings.add_argument("--study", type=Path)
    for command in (query, rankings):
        command.add_argument("--limit", type=int, default=50)
        command.add_argument("--offset", type=int, default=0)
    simulation = commands.add_parser("simulate")
    simulation.add_argument("study", type=Path)
    history = commands.add_parser("station-history")
    history.add_argument("afdc_json", type=Path)
    reconcile = commands.add_parser("reconcile")
    reconcile.add_argument("--sources", type=Path)
    measurement = commands.add_parser("measure")
    measurement.add_argument("--cold-runs", type=int, default=5)
    measurement.add_argument("--warm-runs", type=int, default=25)
    args = parser.parse_args(argv)
    try:
        with AnalyticalService(args.root, max_age_hours=args.max_age_hours) as service:
            if args.command == "status":
                result = service.status(verify=args.verify)
            elif args.command == "query":
                result = service.query(args.dataset, filters=filters_from_cli(args.filter), date_from=args.date_from,
                                       date_to=args.date_to, bounds=args.bounds, sort=args.sort,
                                       descending=args.descending, limit=args.limit, offset=args.offset)
            elif args.command in ("rankings", "simulate"):
                from decision_support.reports import Study

                study = Study.load(args.study) if args.study else None
                result = (service.simulate(study) if args.command == "simulate" else
                          service.rankings(study=study, limit=args.limit, offset=args.offset))
            elif args.command == "station-history":
                result = service.station_history(parse_json(args.afdc_json, 64 * 1024))
            elif args.command == "reconcile":
                from .reconcile import reconcile

                result = reconcile(service, args.sources) if args.sources else reconcile(service)
            else:
                from .measure import measure

                result = measure(args.root, cold_runs=args.cold_runs, warm_runs=args.warm_runs)
        print(json.dumps(result, default=encode, ensure_ascii=True, allow_nan=False, indent=2))
        return 1 if args.command == "status" and result["status"] == "degraded" else 0
    except ServingError as exc:
        print(json.dumps({"error": exc.as_dict()}), file=sys.stderr)
        return 1
    except (OSError, TypeError, ValueError) as exc:
        print(json.dumps({"error": {"code": "invalid_input", "message": str(exc)}}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
