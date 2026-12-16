"""Command-line entry point for Phase 9C. All inputs and outputs are local."""

import argparse
from pathlib import Path
import sys

from .reports import DEFAULT_INPUTS, Study, build_report, json_text, load_snapshot, run_simulations, write_report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    for name in ("simulate", "report"):
        command = commands.add_parser(name)
        command.add_argument("study", type=Path)
        command.add_argument("--inputs", type=Path, default=DEFAULT_INPUTS)
    commands.choices["report"].add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        study = Study.load(args.study)
        if args.operation == "simulate":
            print(json_text(run_simulations(load_snapshot(args.inputs), study)), end="")
        else:
            write_report(build_report(study, args.inputs), args.output)
            print(f"Wrote {args.output}")
    except (ValueError, OSError, KeyError, RuntimeError) as exc:
        print(f"ChargeIQ: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
