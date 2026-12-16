"""Deterministic capacity, operating economics and sustainability models."""

from dataclasses import asdict, dataclass
from datetime import date
from itertools import product
from math import ceil, isfinite
import re


def quantity(name, value, minimum=0, maximum=1e15):
    if type(value) not in (float, int) or not minimum <= value <= maximum or not isfinite(value):
        raise ValueError(f"{name} must be a finite number between {minimum} and {maximum}")
    return float(value)


def integer(name, value, minimum=0, maximum=1_000_000_000):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer between {minimum} and {maximum}")
    return value


@dataclass(frozen=True)
class Baseline:
    year: int
    first_date: str
    last_date: str
    calendar_days: int
    partial_year: bool
    sessions: int
    total_energy_kwh: float
    distinct_observed_ports: int
    arrival_days: int
    valid_connection_count: int
    connection_total_seconds: int
    occupied_port_seconds: int | None
    positive_occupancy_days: int | None
    peak_occupied_ports: int | None

    def __post_init__(self):
        integer("year", self.year, 1900, 9999)
        integer("calendar_days", self.calendar_days, 1, 366)
        first, last = date.fromisoformat(self.first_date), date.fromisoformat(self.last_date)
        if first.year != self.year or last.year != self.year or (last - first).days + 1 != self.calendar_days:
            raise ValueError("Baseline coverage dates and calendar days do not agree")
        if type(self.partial_year) is not bool:
            raise ValueError("partial_year must be a boolean")
        if self.partial_year != (first != date(self.year, 1, 1) or last != date(self.year, 12, 31)):
            raise ValueError("partial_year must agree with the archive dates")
        integer("sessions", self.sessions)
        quantity("total_energy_kwh", self.total_energy_kwh)
        integer("distinct_observed_ports", self.distinct_observed_ports)
        integer("arrival_days", self.arrival_days, maximum=self.calendar_days)
        integer("valid_connection_count", self.valid_connection_count, maximum=self.sessions)
        integer("connection_total_seconds", self.connection_total_seconds, maximum=10**13)
        for name in ("occupied_port_seconds", "positive_occupancy_days", "peak_occupied_ports"):
            value = getattr(self, name)
            if value is not None:
                integer(name, value, maximum=self.calendar_days if name == "positive_occupancy_days" else 10**13)
        if not self.sessions and (self.total_energy_kwh or self.connection_total_seconds):
            raise ValueError("A zero-session baseline cannot report arrival energy or connection duration")
        if not self.valid_connection_count and self.connection_total_seconds:
            raise ValueError("Connection duration requires observations")

    @property
    def mean_connection_hours(self):
        return self.connection_total_seconds / (3600 * self.valid_connection_count) if self.valid_connection_count else None

    @property
    def mean_energy_kwh(self):
        return self.total_energy_kwh / self.sessions if self.sessions else None


@dataclass(frozen=True)
class Capacity:
    existing_ports: int
    open_hours_per_day: float
    delivered_power_kw_per_port: float
    utilization_target: float
    grid_to_vehicle_efficiency: float

    def __post_init__(self):
        integer("existing_ports", self.existing_ports, maximum=100_000)
        quantity("open_hours_per_day", self.open_hours_per_day, 0.01, 24)
        quantity("delivered_power_kw_per_port", self.delivered_power_kw_per_port, 0.001, 10_000)
        quantity("utilization_target", self.utilization_target, 0.001, 1)
        quantity("grid_to_vehicle_efficiency", self.grid_to_vehicle_efficiency, 0.001, 1)


@dataclass(frozen=True)
class Economics:
    currency: str
    installation_per_added_port: float
    fixed_installation: float
    electricity_per_grid_kwh: float
    annual_maintenance_per_port: float
    annual_fixed_maintenance: float
    tariff_per_delivered_kwh: float

    def __post_init__(self):
        if not isinstance(self.currency, str) or not re.fullmatch(r"[A-Z]{3}", self.currency):
            raise ValueError("currency must have three uppercase letters")
        for name, value in asdict(self).items():
            if name != "currency":
                quantity(name, value)


@dataclass(frozen=True)
class Emissions:
    grid_kg_co2e_per_input_kwh: float
    displaced_kg_co2e_per_delivered_kwh: float
    displacement_fraction: float

    def __post_init__(self):
        quantity("grid emission factor", self.grid_kg_co2e_per_input_kwh)
        quantity("displaced emission factor", self.displaced_kg_co2e_per_delivered_kwh)
        quantity("displacement_fraction", self.displacement_fraction, 0, 1)


@dataclass(frozen=True)
class Scenario:
    name: str
    demand_multiplier: float = 1
    duration_multiplier: float = 1
    energy_multiplier: float = 1
    added_ports: int = 0

    def __post_init__(self):
        if (not isinstance(self.name, str) or not self.name.strip() or len(self.name) > 70
                or not self.name.isprintable()):
            raise ValueError("Scenario name must be a printable label of 1 to 70 characters")
        for name in ("demand_multiplier", "duration_multiplier", "energy_multiplier"):
            quantity(name, getattr(self, name), maximum=100)
        integer("added_ports", self.added_ports, maximum=100_000)


@dataclass(frozen=True)
class StressFactors:
    demand: tuple[float, float] = (1, 1)
    duration: tuple[float, float] = (1, 1)
    energy: tuple[float, float] = (1, 1)

    def __post_init__(self):
        for name, values in asdict(self).items():
            if not isinstance(values, (tuple, list)) or len(values) != 2:
                raise ValueError(f"{name} stress factors must contain a low and high value")
            low, high = values
            quantity(name, low, 0, 1)
            quantity(name, high, 1, 10)
            object.__setattr__(self, name, (low, high))


@dataclass(frozen=True)
class CapacityEstimate:
    status: str
    modeled_ports: int
    modeled_days: int
    estimated_demand_sessions: float
    mean_connection_hours: float
    mean_delivered_kwh_per_session: float
    requested_connection_port_hours: float
    requested_delivered_kwh: float
    theoretical_open_port_hours: float
    theoretical_nameplate_kwh: float
    planned_usable_port_hours: float
    planned_nameplate_kwh: float
    required_ports: int | None
    additional_ports_required: int | None
    demand_utilization: float | None
    modeled_utilization: float | None
    served_sessions: float
    unserved_sessions: float
    delivered_kwh: float
    unserved_kwh: float
    grid_input_kwh: float


def estimate_capacity(baseline, capacity, scenario, *, factors=(1, 1, 1)):
    days = baseline.calendar_days
    ports = capacity.existing_ports + scenario.added_ports
    demand_factor, duration_factor, energy_factor = factors
    sessions = baseline.sessions * scenario.demand_multiplier * demand_factor
    energy = (baseline.mean_energy_kwh or 0) * scenario.energy_multiplier * energy_factor
    mean_hours = baseline.mean_connection_hours
    if sessions and mean_hours is None:
        raise ValueError("The selected baseline needs valid connection-duration evidence")
    hours = (mean_hours or 0) * scenario.duration_multiplier * duration_factor
    per_port = capacity.open_hours_per_day * days
    open_hours = ports * per_port
    kw = capacity.delivered_power_kw_per_port
    usable_hours = open_hours * capacity.utilization_target
    usable_kwh = usable_hours * kw
    needed_hours, needed_energy = sessions * hours, sessions * energy
    if not sessions:
        status, required, served = "zero_demand", 0, 0.0
    elif energy > hours * kw:
        status, required, served = "session_energy_exceeds_connection_time", None, 0.0
    elif not hours:
        status, required, served = "zero_connection_time", None, 0.0
    else:
        port_load = max(needed_hours, needed_energy / kw) / (per_port * capacity.utilization_target)
        required = ceil(port_load)
        served = min(sessions, usable_hours / hours if hours else sessions, usable_kwh / energy if energy else sessions)
        status = "capacity_shortfall" if ports < required else "within_planned_capacity"
    delivered = served * energy
    return CapacityEstimate(
        status, ports, days, sessions, hours, energy, needed_hours, needed_energy, open_hours, open_hours * kw,
        usable_hours, usable_kwh, required, None if required is None else max(0, required - ports),
        needed_hours / open_hours if open_hours else None, served * hours / open_hours if open_hours else None,
        served, max(0, sessions - served), delivered, max(0, needed_energy - delivered),
        delivered / capacity.grid_to_vehicle_efficiency,
    )


def operating_result(estimate, assumptions):
    maintenance = (estimate.modeled_ports * assumptions.annual_maintenance_per_port
                   + assumptions.annual_fixed_maintenance) * estimate.modeled_days / 365
    electricity = estimate.grid_input_kwh * assumptions.electricity_per_grid_kwh
    revenue = estimate.delivered_kwh * assumptions.tariff_per_delivered_kwh
    margin = revenue - electricity - maintenance
    return {
        "revenue": revenue, "electricity_expense": electricity, "maintenance_expense": maintenance,
        "operating_margin": margin, "operating_margin_pct": 100 * margin / revenue if revenue else None,
        "operating_break_even_tariff_per_delivered_kwh": (electricity + maintenance) / estimate.delivered_kwh
        if estimate.delivered_kwh else None,
    }


def economic_result(estimate, without_added_ports, assumptions, added_ports):
    result = operating_result(estimate, assumptions)
    without = operating_result(without_added_ports, assumptions)
    incremental = result["operating_margin"] - without["operating_margin"]
    annual_incremental = incremental * 365 / estimate.modeled_days
    investment = (assumptions.fixed_installation + added_ports * assumptions.installation_per_added_port
                  if added_ports else 0)
    if not investment:
        payback = None
        status = "no_installation_outlay"
    elif annual_incremental <= 0:
        payback = None
        status = "no_positive_incremental_margin"
    else:
        payback = investment / annual_incremental
        status = "estimated"
    return {
        "currency": assumptions.currency, **result, "added_port_installation_cost": investment,
        "no_expansion_operating_margin": without["operating_margin"],
        "annual_incremental_operating_margin": annual_incremental,
        "simple_payback_years": payback, "payback_status": status,
    }


def environmental_result(estimate, assumptions):
    displaced = (estimate.delivered_kwh * assumptions.displacement_fraction
                 * assumptions.displaced_kg_co2e_per_delivered_kwh)
    grid = estimate.grid_input_kwh * assumptions.grid_kg_co2e_per_input_kwh
    return {"displaced_kg_co2e": displaced, "grid_kg_co2e": grid, "net_avoided_kg_co2e": displaced - grid}


def stress_estimates(baseline, capacity, scenario, stress, central):
    estimates = [central]
    cases = sorted(set(product(stress.demand, stress.duration, stress.energy)))
    for factors in cases:
        if factors != (1, 1, 1):
            estimates.append(estimate_capacity(baseline, capacity, scenario, factors=factors))
    summary = {}
    for metric in ("required_ports", "additional_ports_required", "unserved_sessions",
                   "modeled_utilization", "delivered_kwh"):
        known = [value for item in estimates if (value := getattr(item, metric)) is not None]
        summary[metric] = {"min": min(known) if known else None, "max": max(known) if known else None,
                           "unavailable_cases": len(estimates) - len(known)}
    return {"kind": "deterministic_stress_range", "cases": len(estimates), "metrics": summary}


def simulate(baseline, capacity, scenario, *, economics=None, emissions=None, stress=None):
    """Compare against the historical year and an equal-assumption reference case."""
    reference = estimate_capacity(baseline, capacity, Scenario("Historical demand reference"))
    outcome = estimate_capacity(baseline, capacity, scenario)
    no_expansion = estimate_capacity(baseline, capacity, Scenario(
        scenario.name, scenario.demand_multiplier, scenario.duration_multiplier, scenario.energy_multiplier))
    return {
        "data_kind": "hypothetical_scenario", "scenario": asdict(scenario),
        "capacity_assumptions": asdict(capacity), "economics_assumptions": asdict(economics) if economics else None,
        "emissions_assumptions": asdict(emissions) if emissions else None,
        "stress_assumptions": asdict(stress) if stress else None,
        "observed_baseline": asdict(baseline), "modeled_historical_demand_reference": asdict(reference),
        "estimate": asdict(outcome),
        "comparison_to_observed": {
            "demand_sessions_delta": outcome.estimated_demand_sessions - baseline.sessions,
            "demand_kwh_delta": outcome.requested_delivered_kwh - baseline.total_energy_kwh,
        },
        "economics": economic_result(outcome, no_expansion, economics, scenario.added_ports) if economics else None,
        "sustainability": environmental_result(outcome, emissions) if emissions else None,
        "uncertainty": stress_estimates(baseline, capacity, scenario, stress, outcome) if stress else None,
    }
