"""Normalized transport response models and validation."""

from dataclasses import dataclass
from math import isfinite

from .http import Source


def numeric(value, low=0, high=float("inf")):
    if type(value) not in (int, float) or not isfinite(value) or not low <= value <= high:
        raise ValueError("Invalid number")
    return float(value)


def point(value):
    """Validate a GeoJSON position and return longitude, latitude."""
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise ValueError("Expected a longitude, latitude pair")
    return numeric(value[0], -180, 180), numeric(value[1], -90, 90)


def positions(values, minimum=2, maximum=None):
    if not isinstance(values, (tuple, list)) or len(values) < minimum:
        raise ValueError("Too few positions")
    if maximum is not None and len(values) > maximum:
        raise ValueError("Too many positions")
    return tuple(point(value) for value in values)


def array(value):
    if not isinstance(value, list):
        raise ValueError("Expected an array")
    return value


def optional(record, name, kind):
    value = record.get(name)
    if value is not None and type(value) is not kind:
        raise ValueError("Unexpected field type")
    return value


@dataclass(frozen=True)
class ConnectorEquipment:
    connector_type: str
    port_count: int | None
    power_kw: float | None


@dataclass(frozen=True)
class ChargingUnit:
    network: str | None
    charging_level: str | None
    port_count: int | None
    connectors: tuple[ConnectorEquipment, ...] | None


@dataclass(frozen=True)
class Station:
    station_id: int
    name: str | None
    address: str | None
    city: str | None
    state: str | None
    postal_code: str | None
    country: str | None
    latitude: float | None
    longitude: float | None
    coordinate_quality: str | None
    phone: str | None
    network: str | None
    network_website: str | None
    facility_type: str | None
    access_code: str | None
    access_detail_code: str | None
    restricted_access: bool | None
    access_hours: str | None
    registry_status_code: str | None
    registry_status: str | None
    pricing: str | None
    connector_types: tuple[str, ...] | None
    level_1_ports: int | None
    level_2_ports: int | None
    dc_fast_ports: int | None
    power_sharing: bool | None
    charging_units: tuple[ChargingUnit, ...] | None
    distance_miles: float | None
    registry_updated_at: str | None
    last_confirmed_on: str | None


@dataclass(frozen=True)
class StationSearch:
    stations: tuple[Station, ...]
    total_results: int
    source: Source


@dataclass(frozen=True)
class StationDetail:
    station: Station
    source: Source


@dataclass(frozen=True)
class GeocodedPlace:
    label: str
    coordinates: tuple[float, float]
    layer: str | None
    confidence: float | None
    data_source: str | None


@dataclass(frozen=True)
class Geocoding:
    places: tuple[GeocodedPlace, ...]
    source: Source
    attribution: str


@dataclass(frozen=True)
class DrivingRoute:
    geometry: dict
    distance_m: float
    duration_s: float
    source: Source
    attribution: str


@dataclass(frozen=True)
class RoadLeg:
    distance_m: float
    duration_s: float


@dataclass(frozen=True)
class RoutedLegs:
    legs: tuple[RoadLeg, ...]
    source: Source
    attribution: str
    geometry: dict | None = None


@dataclass(frozen=True)
class DistanceMatrix:
    distances_m: tuple[tuple[float | None, ...], ...]
    durations_s: tuple[tuple[float | None, ...], ...]
    source_indices: tuple[int, ...]
    destination_indices: tuple[int, ...]
    source: Source
    attribution: str
