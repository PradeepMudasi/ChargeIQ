"""Combine or reduce sorted ChargeIQ key-value records in constant group memory."""

import argparse
from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from itertools import groupby
from operator import itemgetter
import sys

from mapper import ENERGY_SCALE, JOBS, write_records

AVERAGE_QUANTUM = Decimal("0.000000000001")


def decode(lines, width):
    for line in lines:
        key, *fields = line.rstrip("\r\n").split("\t")
        if not key or len(fields) != width or any(not field.isascii() or not field.isdigit() for field in fields):
            raise ValueError("Invalid ChargeIQ intermediate record.")
        yield key, tuple(map(int, fields))


def average(total, count, scale=1):
    if not count:
        return ""
    with localcontext() as context:
        context.prec = 50
        value = Decimal(total) / (count * scale)
        return format(value.quantize(AVERAGE_QUANTUM, rounding=ROUND_HALF_EVEN), "f")


def final_values(width, totals):
    if width == 2:
        count, energy = totals
        return count, f"{energy // ENERGY_SCALE}.{energy % ENERGY_SCALE:012d}", average(energy, count, ENERGY_SCALE)
    count, connection_count, connection_total, charging_count, charging_total, idle_count, idle_total = totals
    return (*totals, average(connection_total, connection_count), average(charging_total, charging_count),
            average(idle_total, idle_count))


def aggregate(lines, job, combine=False):
    width, _ = JOBS[job]
    for key, group in groupby(decode(lines, width), key=itemgetter(0)):
        totals = [0] * width
        for _, values in group:
            for index, value in enumerate(values):
                totals[index] += value
        yield key, totals if combine else final_values(width, totals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=JOBS)
    parser.add_argument("--combine", action="store_true")
    args = parser.parse_args()
    write_records(aggregate(sys.stdin, args.job, args.combine), sys.stdout)


if __name__ == "__main__":
    main()