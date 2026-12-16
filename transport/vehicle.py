"""Vehicle configuration and constant-rate energy estimates."""

from dataclasses import dataclass
from math import ulp
from pathlib import Path
import json
import re

from .nlr import CONNECTORS
from .schemas import numeric

METERS_PER_MILE = 1609.344


def meets_energy(available, required):
    """Compare kWh with up to two floating-point units of rounding tolerance."""
    return available >= required or required - available <= 2 * max(ulp(available), ulp(required))


@dataclass(frozen=True)
class Vehicle:
    usable_capacity_kwh: float
    starting_soc_percent: float
    reserve_soc_percent: float
    consumption_wh_per_km: float
    compatible_connectors: tuple[str, ...]
    max_charging_kw: float
    charging_efficiency: float
    preferred_limit_percent: float

    def __post_init__(self):
        numeric(self.usable_capacity_kwh, 0.001, 10000)
        numeric(self.starting_soc_percent, 0, 100)
        numeric(self.reserve_soc_percent, 0, self.starting_soc_percent)
        numeric(self.consumption_wh_per_km, 0.001, 100000)
        numeric(self.max_charging_kw, 0.001, 10000)
        numeric(self.charging_efficiency, 0.001, 1)
        numeric(self.preferred_limit_percent, self.reserve_soc_percent, 100)
        values = self.compatible_connectors
        if (not isinstance(values, (tuple, list)) or not values
                or any(not isinstance(code, str) or code not in CONNECTORS for code in values)):
            raise ValueError("Expected compatible AFDC connector codes")
        object.__setattr__(self, "compatible_connectors", tuple(dict.fromkeys(values)))

    def energy_at(self, percent):
        return self.usable_capacity_kwh * (numeric(percent, 0, 100) / 100)

    @property
    def starting_kwh(self):
        return self.energy_at(self.starting_soc_percent)

    @property
    def reserve_kwh(self):
        return self.energy_at(self.reserve_soc_percent)

    @property
    def limit_kwh(self):
        return self.energy_at(self.preferred_limit_percent)

    def soc(self, kwh):
        return 100 * kwh / self.usable_capacity_kwh

    def driving_energy(self, distance_m):
        return numeric(distance_m) / 1000 * (self.consumption_wh_per_km / 1000)

    def range_km(self, energy_kwh):
        return max(0, numeric(energy_kwh, 0, self.usable_capacity_kwh) - self.reserve_kwh) * (
            1000 / self.consumption_wh_per_km)


EXAMPLE_VEHICLES = {
    "compact": Vehicle(50, 80, 10, 170, ("J1772", "J1772COMBO"), 100, 0.90, 80),
    "touring": Vehicle(78, 90, 12, 210, ("TESLA",), 180, 0.92, 85),
}


@dataclass(frozen=True)
class TripEnergy:
    distance_m: float
    driving_energy_kwh: float
    starting_battery_kwh: float
    reserve_kwh: float
    starting_range_km: float
    preferred_limit_range_km: float
    no_stop_arrival_soc_percent: float | None
    reserve_shortfall_kwh: float
    no_stop_feasible: bool


def trip_energy(vehicle, distance_m):
    spent = vehicle.driving_energy(distance_m)
    arrive = vehicle.starting_kwh - spent
    feasible = meets_energy(vehicle.starting_kwh, spent + vehicle.reserve_kwh)
    if feasible:
        arrive = max(arrive, vehicle.reserve_kwh)
    shortfall = 0.0 if feasible else vehicle.reserve_kwh - arrive
    return TripEnergy(
        distance_m, spent, vehicle.starting_kwh, vehicle.reserve_kwh,
        vehicle.range_km(vehicle.starting_kwh), vehicle.range_km(vehicle.limit_kwh),
        vehicle.soc(arrive) if arrive >= 0 else None,
        shortfall, feasible,
    )


@dataclass(frozen=True)
class ChargingEstimate:
    battery_energy_added_kwh: float
    electricity_delivered_kwh: float
    station_power_kw: float | None
    effective_power_kw: float | None
    duration_s: float | None
    rate_usd_per_kwh: float | None
    cost_usd: float | None


def charging_estimate(vehicle, battery_kwh, station_kw=None, rate_usd_per_kwh=None):
    added = numeric(battery_kwh, 0, vehicle.usable_capacity_kwh)
    delivered = added / vehicle.charging_efficiency
    effective_power = None
    if station_kw is not None:
        effective_power = min(numeric(station_kw, 0.001), vehicle.max_charging_kw)
    if rate_usd_per_kwh is not None:
        rate_usd_per_kwh = numeric(rate_usd_per_kwh)
    duration = 0.0 if added == 0 else (None if effective_power is None else 3600 * delivered / effective_power)
    cost = 0.0 if added == 0 else (None if rate_usd_per_kwh is None else numeric(delivered * rate_usd_per_kwh))
    return ChargingEstimate(added, delivered, station_kw, effective_power, duration, rate_usd_per_kwh, cost)


def single_energy_rate(pricing, country):
    """Accept simple USD energy-only tariffs, preserving other pricing as text."""
    if pricing is None:
        return None
    pricing = pricing.strip()
    if pricing.casefold() == "free":
        return 0.0
    match = re.fullmatch(r"(USD\s*|\$\s*)(\d{1,7}(?:\.\d{1,4})?)\s*(?:/|per\s+)\s*kwh", pricing, re.I)
    if match and (country == "US" or match[1].upper().startswith("USD")):
        return float(match[2])
    return None


def load_vehicle(name_or_path):
    if name_or_path in EXAMPLE_VEHICLES:
        return EXAMPLE_VEHICLES[name_or_path]
    try:
        data = json.loads(Path(name_or_path).read_text(encoding="utf-8-sig"))
        return Vehicle(**data)
    except (OSError, TypeError, ValueError, OverflowError):
        raise ValueError("Invalid vehicle JSON file or unknown example vehicle") from None
