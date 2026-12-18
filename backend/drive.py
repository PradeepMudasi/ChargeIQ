"""Drive endpoints backed by the existing transportation and vehicle services."""

from dataclasses import asdict, replace
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Request
from pydantic import Field, StrictInt, StringConstraints, model_validator

from transport.http import ProviderError
from transport.nlr import StationFilters
from transport.planning import PlanOptions
from transport.schemas import Geocoding, numeric
from transport.transportation import JourneyResults, StationDetails, StationResults, failure, result
from transport.vehicle import EXAMPLE_VEHICLES, Vehicle, charging_estimate, trip_energy

from .runtime import ApiError
from .schemas import CorridorRoute, DriveResponse, HistoryResponse, Input, VehicleCalculation, domain_input

router = APIRouter(prefix="/drive", tags=["Drive"])

Place = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=240,
                                         pattern=r"^[^\x00-\x1f\x7f]+$")]
Longitude = Annotated[float, Field(strict=True, ge=-180, le=180)]
Latitude = Annotated[float, Field(strict=True, ge=-90, le=90)]
Location = Place | tuple[Longitude, Latitude]
Country = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,3}$")]
VehicleSpec = Literal["compact", "touring"] | domain_input(Vehicle)
StationId = Annotated[int, Path(ge=1, le=2**63 - 1)]


def vehicle(spec):
    return EXAMPLE_VEHICLES[spec] if isinstance(spec, str) else spec


class GeocodeRequest(Input):
    text: Place
    country: Country | None = None
    limit: int = Field(5, strict=True, ge=1, le=40)


class NearbyRequest(Input):
    location: Location
    vehicle: VehicleSpec | None = None
    country: Country | None = None
    radius_miles: float = Field(5, strict=True, ge=0, le=500)
    limit: int = Field(20, strict=True, ge=1, le=100)
    filters: StationFilters = Field(default_factory=StationFilters)

    @model_validator(mode="after")
    def validate_filters(self):
        self.filters.parameters()
        return self


class RouteRequest(Input):
    locations: list[Location] = Field(min_length=2, max_length=50)
    vehicle: VehicleSpec | None = None
    country: Country | None = None
    corridor: bool = Field(False, strict=True)
    corridor_miles: float = Field(2, strict=True, ge=0, le=100)
    limit: int = Field(20, strict=True, ge=1, le=100)
    filters: StationFilters = Field(default_factory=StationFilters)

    @model_validator(mode="after")
    def validate_filters(self):
        self.filters.parameters()
        return self


class PlanRequest(Input):
    origin: Location
    destination: Location
    vehicle: VehicleSpec
    options: domain_input(PlanOptions) = Field(default_factory=PlanOptions)
    country: Country | None = None


class VehicleRequest(Input):
    vehicle: VehicleSpec
    distance_m: float | None = Field(None, strict=True, ge=0, le=1e9)
    battery_kwh: float | None = Field(None, strict=True, ge=0)
    target_soc_percent: float | None = Field(None, strict=True, ge=0, le=100)
    station_kw: float | None = Field(None, strict=True, ge=.001, le=10_000)
    rate_usd_per_kwh: float | None = Field(None, strict=True, ge=0, le=1e6)

    @model_validator(mode="after")
    def validate_calculation(self):
        if self.distance_m is None and self.battery_kwh is None and self.target_soc_percent is None:
            raise ValueError("A driving distance, battery energy or target charge is required.")
        if self.battery_kwh is not None:
            if self.target_soc_percent is not None:
                raise ValueError("Supply battery energy or a target charge, but not both.")
            numeric(self.battery_kwh, 0, vehicle(self.vehicle).usable_capacity_kwh)
        elif self.target_soc_percent is None and (self.station_kw is not None or self.rate_usd_per_kwh is not None):
            raise ValueError("Charging assumptions require battery energy or a target charge.")
        return self


RegistryText = Annotated[str, StringConstraints(max_length=240)]


class RegistryRecord(Input):
    id: Annotated[StrictInt, Field(ge=1, le=2**63 - 1)]
    fuel_type_code: Literal["ELEC"]
    station_name: RegistryText | None = None
    street_address: RegistryText | None = None
    city: RegistryText | None = None
    state: RegistryText | None = None
    country: RegistryText | None = None
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    geocode_status: RegistryText | None = None
    ev_connector_types: list[RegistryText] | None = Field(None, max_length=32)
    ev_charging_units: list["RegistryUnit"] | None = Field(None, max_length=32)


class RegistryConnector(Input):
    port_count: int | None = Field(None, strict=True, ge=0, le=100_000)
    power_kw: float | None = Field(None, strict=True, ge=0, le=10_000)


class RegistryUnit(Input):
    network: RegistryText | None = None
    charging_level: RegistryText | None = None
    port_count: int | None = Field(None, strict=True, ge=0, le=100_000)
    connectors: dict[RegistryText, RegistryConnector] | None = Field(None, max_length=32)


def envelope(outcome, data_kind):
    if outcome.data is None:
        issues = outcome.provider_errors
        code = issues[0]["code"] if issues else outcome.status
        status = {
            "not_found": 404, "no_match": 404, "not_an_ev_station": 404, "rate_limited": 503,
            "request_budget_exhausted": 503, "temporary_failure": 503,
            "timeout": 504, "deadline_exceeded": 504,
        }.get(code, 502)
        raise ApiError(status, code, "The external service could not complete the operation.",
                       details={"provider_errors": list(issues), "requests": outcome.requests})
    return {"data_kind": data_kind, **asdict(outcome)}


async def transport(request, method, required, data_kind, *args, history=True, **kwargs):
    runtime = request.app.state.runtime
    budget = runtime.budget()

    def call():
        service = runtime.transportation(*required, history=history)
        return envelope(getattr(service, method)(*args, budget=budget, **kwargs), data_kind)

    return await runtime.run(call)


@router.post("/stations/nearby", response_model=DriveResponse[StationResults],
             description="Search the external registry. Registry status describes the listing lifecycle.")
async def nearby(request: Request, payload: NearbyRequest):
    required = ("nlr", "ors") if isinstance(payload.location, str) else ("nlr",)
    return await transport(request, "nearby", required, "external_station_registry", payload.location,
                           vehicle=vehicle(payload.vehicle), radius_miles=payload.radius_miles,
                           limit=payload.limit, filters=payload.filters, country=payload.country)


@router.get("/stations/{station_id}", response_model=DriveResponse[StationDetails])
async def details(request: Request, station_id: StationId):
    return await transport(request, "details", ("nlr",), "external_station_registry", station_id)


@router.post("/geocode", response_model=DriveResponse[Geocoding])
async def geocode(request: Request, payload: GeocodeRequest):
    runtime = request.app.state.runtime
    budget = runtime.budget()

    def call():
        ors = runtime.provider("ors")
        try:
            found = ors.geocode(payload.text, limit=payload.limit, country=payload.country, budget=budget)
        except ProviderError as exc:
            return envelope(failure(budget, exc), "external_geocoding")
        return envelope(result(budget, found), "external_geocoding")

    return await runtime.run(call)


@router.post("/routes", response_model=DriveResponse[CorridorRoute])
async def routes(request: Request, payload: RouteRequest):
    required = ("ors", "nlr") if payload.corridor else ("ors",)
    return await transport(request, "route", required, "external_route_with_vehicle_estimates", payload.locations,
                           vehicle=vehicle(payload.vehicle), country=payload.country, corridor=payload.corridor,
                           corridor_miles=payload.corridor_miles, limit=payload.limit, filters=payload.filters,
                           history=payload.corridor)


@router.post("/itineraries", response_model=DriveResponse[JourneyResults],
             description="Plan road-validated itineraries using registry equipment and modeled charging estimates.")
async def itineraries(request: Request, payload: PlanRequest):
    return await transport(request, "plan", ("ors", "nlr"), "estimated_itinerary_with_external_registry",
                           payload.origin, payload.destination, vehicle(payload.vehicle),
                           options=payload.options, country=payload.country)


@router.get("/vehicles", response_model=dict[str, Vehicle])
async def vehicles():
    return EXAMPLE_VEHICLES


@router.post("/vehicle-calculations", response_model=VehicleCalculation)
async def calculations(payload: VehicleRequest):
    config = vehicle(payload.vehicle)
    trip = None if payload.distance_m is None else trip_energy(config, payload.distance_m)
    battery_kwh = payload.battery_kwh
    if payload.target_soc_percent is not None:
        battery_kwh = max(0, config.energy_at(payload.target_soc_percent) - config.starting_kwh)
    charging = None if battery_kwh is None else charging_estimate(
        config, battery_kwh, payload.station_kw, payload.rate_usd_per_kwh)
    usable_range = None if trip is None else replace(config, reserve_soc_percent=0).range_km(config.starting_kwh)
    return VehicleCalculation(trip=trip, charging=charging, starting_usable_range_km=usable_range)


@router.post("/station-history", response_model=HistoryResponse,
             description="Match a supplied AFDC station record to archived observations without a provider request.")
async def station_history(request: Request, payload: RegistryRecord):
    runtime = request.app.state.runtime
    return await runtime.run(
        lambda: runtime.analytics().station_history(payload.model_dump(exclude_none=True)))

