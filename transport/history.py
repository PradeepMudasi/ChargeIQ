"""Local historical catalog and conservative AFDC-to-site matching."""

from dataclasses import dataclass
import json
from math import asin, cos, radians, sin, sqrt
from pathlib import Path
import re
from unicodedata import normalize

from .schemas import Station, point

ARCHIVE_START = "2011-07-29"
ARCHIVE_END = "2020-12-31"
TIME_ZONE = "America/Los_Angeles"
CATALOG_VERSION = 1
MAX_MATCH_METERS = 150
MIN_PROFILE_DAYS = 12
MIN_RANKED_PERIODS = 8

_STREET = {"street": "st", "avenue": "ave", "road": "rd", "boulevard": "blvd",
           "drive": "dr", "lane": "ln", "court": "ct", "place": "pl", "way": "way",
           "parkway": "pkwy", "terrace": "ter", "north": "n", "south": "s",
           "east": "e", "west": "w"}
_NAME_FILLER = {"city", "of", "charging", "charger", "station", "stations", "ev",
                "chargepoint", "powerflex", "network", "electric", "vehicle"}
_CONNECTORS = {
    "j1772": "J1772", "saej1772": "J1772", "j1772combo": "J1772COMBO", "ccs": "J1772COMBO",
    "ccs1": "J1772COMBO", "chademo": "CHADEMO", "tesla": "TESLA", "nacs": "TESLA",
    "j3400": "TESLA", "j3271": "J3271", "nema1450": "NEMA1450", "nema1450r": "NEMA1450",
    "nema515": "NEMA515", "nema515r": "NEMA515", "nema520": "NEMA520", "nema520r": "NEMA520",
}


def tokens(value):
    ascii_text = normalize("NFKD", value or "").encode("ascii", "ignore").decode().lower()
    return tuple(re.findall(r"[a-z0-9]+", ascii_text))


def street_key(value):
    # The house number and street must agree. Unit or suite text is not street evidence.
    first = re.split(r"[,#]|\b(?:suite|unit|apt)\b", value or "", maxsplit=1, flags=re.I)[0]
    words = tokens(first)
    if len(words) < 2 or re.fullmatch(r"\d+[a-z]?", words[0]) is None:
        return ()
    return tuple(_STREET.get(word, word) for word in words)


def name_key(value, city, state):
    words = tokens(value)
    locality = tokens(city)
    for prefix in ((*locality, state_key(state)), locality):
        if locality and words[:len(prefix)] == prefix:
            words = words[len(prefix):]
            break
    return frozenset(word for word in words if word not in _NAME_FILLER)


def state_key(value):
    code = "".join(tokens(value))
    return "ca" if code == "california" else code


def country_key(value):
    code = "".join(tokens(value))
    return "us" if code in ("us", "usa", "unitedstates", "unitedstatesofamerica") else code


def connector_keys(values):
    return frozenset(_CONNECTORS[key] for value in values
                     if (key := "".join(tokens(value))) in _CONNECTORS)


def station_connectors(station):
    known = list(station.connector_types or ())
    known.extend(plug.connector_type for unit in station.charging_units or ()
                 for plug in unit.connectors or () if plug.port_count != 0)
    return connector_keys(known)


def distance_m(first, second):
    lon1, lat1 = map(radians, first)
    lon2, lat2 = map(radians, second)
    part = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371008.8 * asin(sqrt(min(1, part)))


@dataclass(frozen=True)
class HistoricalAnchor:
    name: str | None
    address: str | None
    city: str | None
    state: str | None
    country: str | None
    longitude: float
    latitude: float
    connectors: tuple[str, ...]


@dataclass(frozen=True)
class HourPattern:
    weekday: int
    hour: int
    arrivals: int
    arrival_sample_days: int
    average_arrivals_per_observed_day: float | None
    occupancy_sample_days: int
    occupancy_sample_hours: int
    occupied_port_seconds: int
    average_observed_occupied_ports: float | None
    peak_occupied_ports: int | None
    activity_band: str


@dataclass(frozen=True)
class HistoricalSummary:
    first_arrival_date: str
    last_arrival_date: str
    observed_devices: int
    observed_ports: int
    sessions: int
    total_energy_kwh: float
    average_energy_kwh: float
    arrival_sample_days: int
    valid_connection_count: int
    average_connection_seconds: float | None
    valid_charging_count: int
    average_charging_seconds: float | None
    occupancy_sample_days: int
    occupancy_sample_hours: int
    occupied_port_seconds: int
    average_observed_occupied_ports: float | None
    peak_occupied_ports: int | None


@dataclass(frozen=True)
class HistoricalSite:
    site_id: str
    anchors: tuple[HistoricalAnchor, ...]
    summary: HistoricalSummary
    hourly: tuple[HourPattern, ...]


@dataclass(frozen=True)
class HistoricalCatalog:
    sites: tuple[HistoricalSite, ...]

    @classmethod
    def load(cls, path):
        try:
            with Path(path).open("rb") as handle:
                raw = handle.read(4 * 1024 * 1024 + 1)
            if len(raw) > 4 * 1024 * 1024:
                raise ValueError
            data = json.loads(raw)
            if (data["version"] != CATALOG_VERSION or data["archive_start"] != ARCHIVE_START
                    or data["archive_end"] != ARCHIVE_END or data["timezone"] != TIME_ZONE
                    or not 1 <= len(data["sites"]) <= 100):
                raise ValueError
            sites = []
            for row in data["sites"]:
                anchors = tuple(HistoricalAnchor(**{**anchor, "connectors": tuple(anchor["connectors"])})
                                for anchor in row["anchors"])
                hours = tuple(HourPattern(**hour) for hour in row["hourly"])
                if (not anchors or not isinstance(row["site_id"], str)
                        or len({(hour.weekday, hour.hour) for hour in hours}) != len(hours)
                        or any(not 1 <= hour.weekday <= 7 or not 0 <= hour.hour <= 23 for hour in hours)):
                    raise ValueError
                for anchor in anchors:
                    point((anchor.longitude, anchor.latitude))
                sites.append(HistoricalSite(row["site_id"], anchors, HistoricalSummary(**row["summary"]), hours))
            if len({site.site_id for site in sites}) != len(sites):
                raise ValueError
        except (OSError, TypeError, ValueError, KeyError, OverflowError):
            raise ValueError("Invalid or unavailable historical site catalog") from None
        return cls(tuple(sites))


@dataclass(frozen=True)
class MatchEvidence:
    site_id: str
    distance_m: float
    address_agrees: bool
    name_agrees: bool
    equipment: str
    rule: str


@dataclass(frozen=True)
class HistoricalMatch:
    status: str
    confidence: str | None
    site_id: str | None
    reason: str
    candidates: tuple[MatchEvidence, ...] = ()


@dataclass(frozen=True)
class HistoricalIntelligence:
    status: str
    match: HistoricalMatch
    summary: HistoricalSummary | None = None
    hourly: tuple[HourPattern, ...] = ()
    weekday_arrivals: tuple[int, ...] = ()
    hour_arrivals: tuple[int, ...] = ()
    quieter_periods: tuple[tuple[int, int], ...] = ()
    busier_periods: tuple[tuple[int, int], ...] = ()
    data_kind: str = "historical_observations"
    archive_start: str = ARCHIVE_START
    archive_end: str = ARCHIVE_END
    timezone: str = TIME_ZONE


def anchor_evidence(station, site_id, anchor, distance, equipment_keys):
    for external, archived, key in (
        (station.city, anchor.city, tokens),
        (station.state, anchor.state, state_key),
        (station.country, anchor.country, country_key),
    ):
        left, right = key(external), key(archived)
        if left and right and left != right:
            return None
    external_street, archived_street = street_key(station.address), street_key(anchor.address)
    if external_street and archived_street and external_street != archived_street:
        return None
    address_agrees = bool(external_street and external_street == archived_street)
    external_name = name_key(station.name, station.city, station.state)
    archived_name = name_key(anchor.name, anchor.city, anchor.state)
    name_agrees = sum(any(char.isalpha() for char in word) for word in external_name) >= 2 and (
        external_name == archived_name)
    known_equipment = connector_keys(anchor.connectors)
    equipment = "unknown"
    if equipment_keys and known_equipment:
        equipment = "overlap" if equipment_keys & known_equipment else "different"
    if address_agrees and name_agrees:
        rule = "address_and_name"
    elif address_agrees and distance <= 75:
        rule = "address_and_nearby"
    elif name_agrees and distance <= 40 and equipment == "overlap":
        rule = "name_and_equipment_nearby"
    else:
        return None
    return MatchEvidence(site_id, round(distance, 3), address_agrees, name_agrees, equipment, rule)


def match_station(station: Station, catalog: HistoricalCatalog):
    if station.longitude is None or station.latitude is None:
        return HistoricalMatch("unmatched", None, None, "missing_station_coordinates")
    coordinates = point((station.longitude, station.latitude))
    connectors = station_connectors(station)
    candidates = []
    nearby = False
    order = {"address_and_name": 0, "address_and_nearby": 1, "name_and_equipment_nearby": 2}
    for site in catalog.sites:
        evidence = []
        for anchor in site.anchors:
            distance = distance_m(coordinates, (anchor.longitude, anchor.latitude))
            if distance <= MAX_MATCH_METERS:
                nearby = True
                match = anchor_evidence(station, site.site_id, anchor, distance, connectors)
                if match is not None:
                    evidence.append(match)
        if evidence:
            candidates.append(min(evidence, key=lambda item: (order[item.rule], item.distance_m)))
    qualified = tuple(sorted(candidates, key=lambda item: (order[item.rule], item.distance_m, item.site_id)))
    if len(qualified) > 1:
        return HistoricalMatch("ambiguous", None, None, "multiple_sites_qualified", qualified)
    if not qualified:
        reason = "insufficient_identity_evidence" if nearby else "outside_historical_site_radius"
        return HistoricalMatch("unmatched", None, None, reason)
    best = qualified[0]
    confidence = "high" if best.rule == "address_and_name" else "moderate"
    return HistoricalMatch("matched", confidence, best.site_id, best.rule, qualified)


def historical_intelligence(station, catalog):
    if catalog is None:
        return HistoricalIntelligence("catalog_unavailable",
                                      HistoricalMatch("unavailable", None, None, "catalog_unavailable"))
    match = match_station(station, catalog)
    if match.status != "matched":
        return HistoricalIntelligence(match.status, match)
    site = next(site for site in catalog.sites if site.site_id == match.site_id)
    sufficient = any(hour.arrival_sample_days >= MIN_PROFILE_DAYS and hour.occupancy_sample_days >= MIN_PROFILE_DAYS
                     for hour in site.hourly)
    weekdays = tuple(sum(hour.arrivals for hour in site.hourly if hour.weekday == day) for day in range(1, 8))
    hours = tuple(sum(hour.arrivals for hour in site.hourly if hour.hour == hour_of_day)
                  for hour_of_day in range(24))
    quieter = tuple((hour.weekday, hour.hour) for hour in site.hourly if hour.activity_band == "quieter")
    busier = tuple((hour.weekday, hour.hour) for hour in site.hourly if hour.activity_band == "busier")
    return HistoricalIntelligence("available" if sufficient else "insufficient_coverage",
                                  match, site.summary, site.hourly, weekdays, hours, quieter, busier)
