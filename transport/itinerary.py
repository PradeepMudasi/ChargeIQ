"""Reserve checks, charge allocation and scoring for a fixed road itinerary."""

from dataclasses import dataclass
from urllib.parse import urlencode

from .http import Source
from .schemas import RoadLeg, Station
from .vehicle import ChargingEstimate, charging_estimate, meets_energy, single_energy_rate


@dataclass(frozen=True)
class Candidate:
    station: Station
    connector_type: str
    power_kw: float

    @property
    def coordinates(self):
        return self.station.longitude, self.station.latitude


@dataclass(frozen=True)
class ChargingStop:
    station_id: int
    name: str | None
    coordinates: tuple[float, float]
    registry_status_code: str
    access_hours: str | None
    access_detail_code: str | None
    registry_pricing: str | None
    connector_type: str
    arrival_soc_percent: float
    departure_soc_percent: float
    estimate: ChargingEstimate


@dataclass(frozen=True)
class ItineraryLeg:
    road: RoadLeg
    driving_energy_kwh: float
    departure_soc_percent: float
    arrival_soc_percent: float
    navigation_url: str


@dataclass(frozen=True)
class Itinerary:
    legs: tuple[ItineraryLeg, ...]
    stops: tuple[ChargingStop, ...]
    distance_m: float
    driving_energy_kwh: float
    battery_energy_added_kwh: float
    electricity_delivered_kwh: float
    driving_s: float
    charging_s: float
    detour_distance_m: float
    detour_penalty_s: float
    score_s: float
    estimated_charging_cost_usd: float | None
    routing_source: Source
    routing_attribution: str
    geometry: dict | None = None


def navigation_url(start, end):
    def lat_lon(position):
        lon, lat = position
        return f"{lat:.7f},{lon:.7f}"

    return "https://www.google.com/maps/dir/?" + urlencode({
        "api": 1, "origin": lat_lon(start), "destination": lat_lon(end), "travelmode": "driving",
    })


def evaluate(vehicle, locations, candidates, legs, baseline_distance_m, penalty_s_per_km, source, attribution):
    """Allocate energy to minimize constant-power charging time on a fixed path."""
    stations = tuple(candidates)
    energy = tuple(vehicle.driving_energy(leg.distance_m) for leg in legs)
    powers = tuple(min(vehicle.max_charging_kw, candidate.power_kw) for candidate in stations)
    battery = vehicle.starting_kwh
    stops, road_legs = [], []
    reserve = vehicle.reserve_kwh
    for i, (leg, spent) in enumerate(zip(legs, energy)):
        if i:
            # Buy enough to reach the next equal-or-faster charger, subject to the ceiling.
            next_fast = next((j for j in range(i, len(powers)) if powers[j] >= powers[i - 1]), len(powers))
            target = min(vehicle.limit_kwh, reserve + sum(energy[i:next_fast + 1]))
            after = max(battery, target)
            # A station label in a charging itinerary must correspond to an actual charge.
            if meets_energy(battery, after):
                return None
            candidate = stations[i - 1]
            station = candidate.station
            estimate = charging_estimate(
                vehicle, after - battery, candidate.power_kw, single_energy_rate(station.pricing, station.country))
            stops.append(ChargingStop(
                station.station_id, station.name, candidate.coordinates, station.registry_status_code,
                station.access_hours, station.access_detail_code, station.pricing, candidate.connector_type,
                vehicle.soc(battery), vehicle.soc(after), estimate,
            ))
            battery = after
        if not meets_energy(battery, reserve + spent):
            return None
        arrival = max(reserve, battery - spent)
        road_legs.append(ItineraryLeg(
            leg, spent, vehicle.soc(battery), vehicle.soc(arrival), navigation_url(locations[i], locations[i + 1]),
        ))
        battery = arrival

    distance = sum(leg.distance_m for leg in legs)
    driving = sum(leg.duration_s for leg in legs)
    charging = sum(stop.estimate.duration_s for stop in stops)
    detour = max(0, distance - baseline_distance_m)
    penalty = detour / 1000 * penalty_s_per_km
    costs = tuple(stop.estimate.cost_usd for stop in stops)
    cost = None if any(amount is None for amount in costs) else sum(costs)
    return Itinerary(
        tuple(road_legs), tuple(stops), distance, sum(energy),
        sum(stop.estimate.battery_energy_added_kwh for stop in stops),
        sum(stop.estimate.electricity_delivered_kwh for stop in stops),
        driving, charging, detour, penalty, driving + charging + penalty, cost, source, attribution,
    )
