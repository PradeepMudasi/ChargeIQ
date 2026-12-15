"""Hadoop Streaming mapper, combiner and reducer for the shared benchmark CSV."""

from itertools import groupby
from operator import itemgetter
import re
import sys

SCALE = 10**12
STATION = re.compile(r"[0-9a-f]{64}")
ENERGY = re.compile(r"([0-9]{1,12})\.([0-9]{12})")


def parse(line):
    station, separator, energy = line.rstrip("\r\n").partition(",")
    match = ENERGY.fullmatch(energy)
    if not separator or not STATION.fullmatch(station) or not match:
        raise ValueError("Invalid benchmark station CSV record.")
    return station, (1, int(match[1]) * SCALE + int(match[2]))


def add_totals(left, right):
    return left[0] + right[0], left[1] + right[1]


def format_energy(units):
    return f"{units // SCALE}.{units % SCALE:012d}"


def aggregate(lines):
    for station, group in groupby((line.rstrip("\r\n").split("\t") for line in lines), key=itemgetter(0)):
        count = energy = 0
        for _, record_count, units in group:
            count += int(record_count)
            energy += int(units)
        yield station, (count, energy)


def main():
    mode, = sys.argv[1:]
    if mode not in ("map", "combine", "reduce"):
        raise ValueError("Invalid Streaming task mode.")
    records = map(parse, sys.stdin) if mode == "map" else aggregate(sys.stdin)
    for station, (count, units) in records:
        print(station, count, format_energy(units) if mode == "reduce" else units, sep="\t")


if __name__ == "__main__":
    main()
