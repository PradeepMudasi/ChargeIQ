"""Profile the Palo Alto EV charging CSV and write two aggregate reports."""

import csv
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path("data/raw/EVChargingStationUsage.csv")
OUTPUT = ROOT / "outputs"
ENERGY = "Energy (kWh)"
TOTAL = "Total Duration (hh:mm:ss)"
CHARGING = "Charging Time (hh:mm:ss)"
START = "Start Date"
END = "End Date"
TRANSACTION = "Transaction Date (Pacific Time)"
TIME_FIELDS = (START, END, TRANSACTION)
EVENT_ID = "Plug In Event Id"
WALL_CLOCK = "M/D/YYYY H:MM (24-hour clock)"
SERIAL = "Numeric serial days (Excel 1900 convention, inferred)"
UNRECOGNIZED = "Unrecognized"
CALENDAR_PATTERN = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4}) (\d{1,2}):(\d{2})", re.ASCII)
SERIAL_PATTERN = re.compile(r"\d{5}\.\d{4,5}", re.ASCII)
DURATION_PATTERN = re.compile(r"(-?)(\d+):([0-5]\d):([0-5]\d)", re.ASCII)
ZONE_OFFSETS = {"PST": -8, "PDT": -7, "UTC": 0}
ELAPSED_TOLERANCE_SECONDS = 60
FIELD_TYPES = {
    **dict.fromkeys(TIME_FIELDS, "timestamp"),
    **dict.fromkeys((TOTAL, CHARGING), "duration"),
    **dict.fromkeys(
        (ENERGY, "GHG Savings (kg)", "Gasoline Savings (gallons)", "Latitude",
         "Longitude", "Fee"), "decimal"
    ),
    **dict.fromkeys(
        ("MAC Address", EVENT_ID, "EVSE ID", "User ID", "System S/N",
         "Model Number", "Postal Code", "Driver Postal Code"), "identifier stored as text"
    ),
    "Port Number": "integer port label",
}
ASSET_FIELDS = {
    "station_names": ("Station Name",),
    "station_mac_addresses": ("MAC Address",),
    "port_number_labels": ("Port Number",),
    "ports_by_station_name_and_port_number": ("Station Name", "Port Number"),
    "ports_by_mac_address_and_port_number": ("MAC Address", "Port Number"),
    "evse_ids": ("EVSE ID",),
}
LOCATION_FIELDS = {
    "countries": ("Country",),
    "state_or_province_and_country": ("State/Province", "Country"),
    "cities_by_state_and_country": ("City", "State/Province", "Country"),
    "counties_by_state_and_country": ("County", "State/Province", "Country"),
    "station_postal_codes_by_country": ("Postal Code", "Country"),
    "station_addresses": ("Address 1", "City", "State/Province", "Country"),
}
REQUIRED_FIELDS = {
    *FIELD_TYPES, "Start Time Zone", "End Time Zone",
    *(field for fields in (*ASSET_FIELDS.values(), *LOCATION_FIELDS.values()) for field in fields),
}


def parse_timestamp(value, allow_serial):
    match = CALENDAR_PATTERN.fullmatch(value)
    if match:
        month, day, year, hour, minute = map(int, match.groups())
        try:
            return datetime(year, month, day, hour, minute), WALL_CLOCK
        except ValueError:
            return None, WALL_CLOCK
    if allow_serial and SERIAL_PATTERN.fullmatch(value):
        return datetime(1899, 12, 30) + timedelta(days=float(value)), SERIAL
    return None, UNRECOGNIZED


def parse_number(value):
    if not value:
        return None, "missing"
    try:
        number = float(value)
    except ValueError:
        return None, "invalid"
    if not math.isfinite(number):
        return None, "non_finite"
    return number, "valid"


def parse_duration(value):
    if not value:
        return None, "missing"
    match = DURATION_PATTERN.fullmatch(value)
    if not match:
        return None, "invalid"
    sign, hours, minutes, seconds = match.groups()
    elapsed = int(hours) * 3600 + int(minutes) * 60 + int(seconds)
    return (-elapsed if sign else elapsed), "valid"


def measure(value, parser, counts, samples):
    number, status = parser(value)
    if status == "valid":
        if number < 0:
            status = "negative"
        else:
            samples.append(number)
            if number == 0:
                counts["zero"] += 1
    counts[status] += 1
    return number if status == "valid" else None


def summarize(values, unit):
    result = dict.fromkeys(("minimum", "median", "mean", "p95", "maximum", "sum"))
    result.update(unit=unit, count=len(values))
    if values:
        ordered = sorted(values)
        total = math.fsum(ordered)
        result.update(
            minimum=ordered[0],
            median=percentile(ordered, 0.5),
            mean=total / len(ordered),
            p95=percentile(ordered, 0.95),
            maximum=ordered[-1],
            sum=total,
        )
    return result


def percentile(ordered, fraction):
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def update_coverage(coverage, origin, date):
    entry = coverage.setdefault(origin, {"first_date": date, "last_date": date})
    entry["first_date"] = min(entry["first_date"], date)
    entry["last_date"] = max(entry["last_date"], date)


def repeated_groups(frequencies):
    groups = [count for count in frequencies if count > 1]
    return {
        "distinct_groups": len(groups),
        "rows_in_groups": sum(groups),
        "excess_rows": sum(count - 1 for count in groups),
    }


def profile(path):
    row_widths = Counter()
    missing = Counter()
    unknown_end_reason = 0
    row_counts = Counter()
    event_counts = Counter()
    event_distinct_rows = Counter()
    timestamp_counts = {name: Counter() for name in TIME_FIELDS}
    timestamp_formats = {name: Counter() for name in TIME_FIELDS}
    date_coverage = {name: {} for name in TIME_FIELDS}
    start_years = Counter()
    zone_counts = {"Start Time Zone": Counter(), "End Time Zone": Counter()}
    elapsed_checks = defaultdict(Counter)
    duration_checks = Counter(compared_rows=0, charging_exceeds_total=0)
    measures = {
        ENERGY: (parse_number, "kWh"),
        TOTAL: (parse_duration, "seconds"),
        CHARGING: (parse_duration, "seconds"),
    }
    value_counts = {name: Counter() for name in measures}
    samples = {name: [] for name in measures}
    identity_fields = {**ASSET_FIELDS, **LOCATION_FIELDS}
    distinct_keys = {name: set() for name in identity_fields}
    missing_key_rows = Counter()
    coordinates = set()
    coordinate_counts = Counter()

    with path.open(encoding="utf-8-sig", newline="") as dataset:
        reader = csv.reader(dataset, strict=True)
        header = next(reader, [])
        if len(set(header)) != len(header) or REQUIRED_FIELDS.difference(header):
            raise ValueError("CSV header needs distinct columns and all expected profiling fields.")

        for raw_row in reader:
            row_widths[len(raw_row)] += 1
            if len(raw_row) != len(header):
                continue

            # Canonical serialization preserves every parsed field for exact equality.
            # It retains the original whitespace and fits in memory as compact bytes.
            key = json.dumps(raw_row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            row_counts[key] += 1
            row = dict(zip(header, (field.strip() for field in raw_row)))
            missing.update(name for name, field in row.items() if not field)
            if row.get("Ended By", "").casefold() == "unknown":
                unknown_end_reason += 1

            if event_id := row[EVENT_ID]:
                event_counts[event_id] += 1
                if row_counts[key] == 1:
                    event_distinct_rows[event_id] += 1

            times = {}
            for name in TIME_FIELDS:
                if not row[name]:
                    timestamp_counts[name]["missing"] += 1
                    continue
                parsed, source_format = parse_timestamp(row[name], allow_serial=name != START)
                timestamp_formats[name][source_format] += 1
                if parsed is None:
                    timestamp_counts[name]["invalid"] += 1
                    continue
                times[name] = (parsed, source_format)
                timestamp_counts[name]["parsed"] += 1
                date = parsed.date().isoformat()
                update_coverage(date_coverage[name], "all_parsed", date)
                update_coverage(date_coverage[name], source_format, date)
                if name == START:
                    start_years[str(parsed.year)] += 1

            for name, counts in zone_counts.items():
                zone = row[name]
                counts[zone if zone in ZONE_OFFSETS else ("unrecognized" if zone else "missing")] += 1

            values = {
                name: measure(row[name], parser, value_counts[name], samples[name])
                for name, (parser, _) in measures.items()
            }
            total, charging = values[TOTAL], values[CHARGING]
            if total is not None and charging is not None:
                duration_checks["compared_rows"] += 1
                if charging > total:
                    duration_checks["charging_exceeds_total"] += 1

            if START in times and END in times:
                start_offset = ZONE_OFFSETS.get(row["Start Time Zone"])
                end_offset = ZONE_OFFSETS.get(row["End Time Zone"])
                if start_offset is not None and end_offset is not None:
                    start, _ = times[START]
                    end, end_format = times[END]
                    elapsed = (end - start).total_seconds() + (start_offset - end_offset) * 3600
                    checks = elapsed_checks[end_format]
                    checks["compared_rows"] += 1
                    if elapsed < 0:
                        checks["end_before_start"] += 1
                    if total is not None:
                        checks["compared_with_total_duration"] += 1
                        if abs(elapsed - total) > ELAPSED_TOLERANCE_SECONDS:
                            checks["differs_from_total_duration_by_over_60_seconds"] += 1
                else:
                    elapsed_checks["Skipped for missing or unrecognized time zone"]["skipped_rows"] += 1

            for name, fields in identity_fields.items():
                identity = tuple(row[field] for field in fields)
                if all(identity):
                    distinct_keys[name].add(identity)
                else:
                    missing_key_rows[name] += 1

            lat, lat_status = parse_number(row["Latitude"])
            lon, lon_status = parse_number(row["Longitude"])
            if "missing" in (lat_status, lon_status):
                coordinate_counts["missing_pairs"] += 1
            elif lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                coordinate_counts["invalid_pairs"] += 1
            else:
                coordinate_counts["valid_pairs"] += 1
                coordinates.add((lat, lon))

    record_count = sum(row_widths.values())
    profiled = row_widths[len(header)]
    sizes = path.stat().st_size
    keys = {
        name: {"distinct": len(values), "rows_with_incomplete_key": missing_key_rows[name]}
        for name, values in distinct_keys.items()
    }
    exact = repeated_groups(row_counts.values())
    repeated = repeated_groups(event_counts.values())
    repeated.update(
        distinct_nonblank_ids=len(event_counts),
        missing_id_rows=missing[EVENT_ID],
        groups_with_different_records=sum(count > 1 for count in event_distinct_rows.values()),
    )
    repeated["groups_with_identical_records_only"] = (
        repeated["distinct_groups"] - repeated["groups_with_different_records"]
    )

    return {
        "dataset": {
            "path": SOURCE.as_posix(),
            "encoding": "UTF-8 (optional BOM)",
            "size_bytes": sizes,
            "size_mb": round(sizes / 1_000_000, 4),
            "size_mib": round(sizes / 1024**2, 4),
            "records": record_count,
            "columns": len(header),
            "profiled_records": profiled,
            "wrong_width_records": record_count - profiled,
            "rows_by_field_count": dict(sorted(row_widths.items())),
        },
        "schema": [
            {
                "position": position,
                "column": name,
                "logical_type": FIELD_TYPES.get(name, "text"),
                "missing_count": missing[name],
                "missing_percent": round(100 * missing[name] / profiled, 4) if profiled else None,
            }
            for position, name in enumerate(header, start=1)
        ],
        "duplicates": {"exact_records": exact, "repeated_charging_event_ids": repeated},
        "timestamps": {
            name: {
                "counts": {key: timestamp_counts[name][key] for key in ("parsed", "missing", "invalid")},
                "observed_nonblank_formats": dict(timestamp_formats[name].most_common()),
                "date_coverage": date_coverage[name],
            }
            for name in TIME_FIELDS
        },
        "sessions_by_start_year": dict(sorted(start_years.items())),
        "time_zones": {name: dict(counts.most_common()) for name, counts in zone_counts.items()},
        "value_validation": {
            name: {
                key: value_counts[name][key]
                for key in ("valid", "missing", "invalid", "negative", "non_finite", "zero")
                if key != "non_finite" or name == ENERGY
            }
            for name in measures
        },
        "duration_consistency": {
            **duration_checks,
            "elapsed_tolerance_seconds": ELAPSED_TOLERANCE_SECONDS,
            "start_end_checks_by_end_format": {
                source_format: {
                    key: counts[key]
                    for key in ("compared_rows", "end_before_start", "compared_with_total_duration",
                                "differs_from_total_duration_by_over_60_seconds")
                }
                for source_format, counts in elapsed_checks.items()
                if source_format in (WALL_CLOCK, SERIAL)
            },
            "timestamp_pairs_skipped_for_time_zone": elapsed_checks[
                "Skipped for missing or unrecognized time zone"
            ]["skipped_rows"],
        },
        "stations_and_ports": {name: keys[name] for name in ASSET_FIELDS},
        "geography": {
            **{name: keys[name] for name in LOCATION_FIELDS},
            "coordinates": {
                **{key: coordinate_counts[key] for key in ("valid_pairs", "missing_pairs", "invalid_pairs")},
                "distinct_valid_pairs": len(coordinates),
            },
        },
        "summary_statistics": {name: summarize(samples[name], unit) for name, (_, unit) in measures.items()},
        "data_quality_issues": {
            "columns_with_missing_values": len(missing),
            "entirely_missing_columns": [name for name in header if profiled and missing[name] == profiled],
            "unknown_ended_by_rows": unknown_end_reason,
            "numeric_end_timestamps": timestamp_formats[END][SERIAL],
            "numeric_transaction_timestamps": timestamp_formats[TRANSACTION][SERIAL],
        },
        "methodology": [
            "The header is excluded from record counts. Rows with an unexpected width are counted but "
            "excluded from all field-level profiling.",
            "Missing means an empty or whitespace-only field. Missing percentages use profiled rows. "
            "The recorded Ended By category Unknown is counted separately.",
            "Exact duplicates match all parsed field strings before trimming. Excess rows exclude one row "
            "per group. Repeated event IDs use trimmed, nonblank strings and can overlap exact duplicates.",
            "Date coverage uses the calendar date as represented in each source column. Numeric serial "
            "coverage is provisional, using the Excel 1900 convention for these observed modern values. "
            "Elapsed-time checks use the supplied start and end zone labels as UTC offsets.",
            "Duration hours may exceed 23. Minutes and seconds must be in 00–59. Energy and duration "
            "statistics include zeroes and duplicate rows, and use only valid, nonnegative values. "
            "The median and p95 use linear interpolation of sorted values.",
            "Location and asset counts use complete, trimmed keys. Coordinate counts use numeric "
            "latitude/longitude pairs within geographic bounds. Station name and MAC address are "
            "reported as separate candidate identifiers.",
        ],
        "recommended_cleaning_rules": [
            "Trim field whitespace and convert blanks to null. Keep an explicit Unknown end-reason category. "
            "Preserve identifiable fields as text so leading zeroes are retained, and exclude driver "
            "identifiers and driver postal codes from analytical exports.",
            "Keep one row per exact duplicate group. Resolve event IDs with differing rows against session "
            "and asset fields before selecting a record. Retain missing event IDs for review.",
            "Parse slash dates explicitly in month/day/year order. Validate the inferred Excel serial "
            "convention and time-zone semantics against the source. Normalize trusted session timestamps "
            "to UTC and retain Pacific local time for calendar aggregation. Keep missing transaction dates null.",
            "Parse durations into elapsed seconds and preserve hours beyond 23. Flag missing, invalid or "
            "negative durations, charging time above total duration, reversed events and discrepancies "
            "above one minute between timestamp elapsed time and total duration.",
            "Parse energy as numeric kWh and quarantine missing, malformed, non-finite or negative values. "
            "Review zero-energy sessions and unusually long sessions against source records before applying "
            "analysis-specific filters.",
            "Reconcile station names and MAC addresses with the station inventory. Use a station identifier "
            "plus port number for port-level analysis, and review inconsistencies in station metadata or "
            "coordinates before spatial aggregation.",
        ],
    }


def display(value):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:,.6f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def render_fields(fields, indent=0):
    lines = []
    pad = " " * indent
    for name, value in fields.items():
        label = str(name).replace("_", " ")
        if isinstance(value, dict):
            lines.append(f"{pad}{label}")
            lines.extend(render_fields(value, indent + 2))
        elif isinstance(value, list):
            lines.append(f"{pad}{label}: {', '.join(value) or 'None'}")
        else:
            lines.append(f"{pad}{label}: {display(value)}")
    return lines


def render_text(report):
    lines = ["ChargeIQ dataset quality report", "=" * 30]
    for name, section in report.items():
        lines.extend(("", name.replace("_", " ").capitalize()))
        if name == "schema":
            lines.append(f"{'#':>2}  {'Column':32} {'Logical type':26} {'Missing':>9} {'Missing %':>10}")
            for field in section:
                lines.append(
                    f"{field['position']:>2}  {field['column']:32} {field['logical_type']:26} "
                    f"{field['missing_count']:>9,} {display(field['missing_percent']):>10}"
                )
        elif isinstance(section, list):
            lines.extend(f"- {item}" for item in section)
        else:
            lines.extend(render_fields(section))
    return "\n".join(lines) + "\n"


def main():
    report = profile(ROOT / SOURCE)
    json_report = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    text_report = render_text(report)
    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / "data_quality_report.txt").write_text(text_report, encoding="utf-8")
    (OUTPUT / "data_quality_report.json").write_text(json_report, encoding="utf-8")
    print("Wrote outputs/data_quality_report.txt and outputs/data_quality_report.json.")


if __name__ == "__main__":
    main()
