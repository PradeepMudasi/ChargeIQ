"""AFDC EV station registry client."""

from dataclasses import dataclass

from .http import JsonClient, ProviderError, api_key
from .schemas import (ChargingUnit, ConnectorEquipment, Station, StationDetail, StationSearch,
                      array, numeric, optional, positions)

STATUS = {"E": "operational", "P": "planned", "T": "temporarily_unavailable"}
CONNECTORS = {"NEMA1450", "NEMA515", "NEMA520", "J1772", "TESLA", "J1772COMBO",
              "CHADEMO", "J3271"}


@dataclass(frozen=True)
class StationFilters:
    access: str = "public"
    status: str = "E"
    connector: str = "all"
    level: str = "all"

    def parameters(self):
        if self.access not in ("public", "private", "all"):
            raise ValueError("Invalid station access filter")
        if self.status != "all" and any(code not in STATUS for code in self.status.split(",")):
            raise ValueError("Invalid registry status filter")
        if self.connector != "all" and any(code not in CONNECTORS for code in self.connector.split(",")):
            raise ValueError("Invalid connector filter")
        if self.level not in ("all", "1", "2", "dc_fast"):
            raise ValueError("Invalid charging level filter")
        return {"fuel_type": "ELEC", "access": self.access, "status": self.status,
                "ev_connector_type": self.connector, "ev_charging_level": self.level}


def count(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid count")
    return value


def ports(record, field):
    value = record.get(field)
    return None if value is None else count(value)


def number(record, field, low=0, high=float("inf")):
    value = record.get(field)
    return None if value is None else numeric(value, low, high)


def charging_unit(record):
    connectors = optional(record, "connectors", dict)
    return ChargingUnit(
        network=optional(record, "network", str),
        charging_level=optional(record, "charging_level", str),
        port_count=ports(record, "port_count"),
        connectors=None if connectors is None else tuple(
            ConnectorEquipment(name, ports(item, "port_count"), number(item, "power_kw"))
            for name, item in sorted(connectors.items())),
    )


def station(record):
    def string(name):
        return optional(record, name, str)

    if record.get("fuel_type_code") != "ELEC":
        raise ValueError("Expected an electric fuel station")
    connectors = optional(record, "ev_connector_types", list)
    if connectors is not None and not all(isinstance(item, str) for item in connectors):
        raise ValueError("Invalid connectors")
    units = optional(record, "ev_charging_units", list)
    status = string("status_code")
    return Station(
        station_id=count(record["id"], 1), name=string("station_name"),
        address=string("street_address"), city=string("city"), state=string("state"),
        postal_code=string("zip"), country=string("country"),
        latitude=number(record, "latitude", -90, 90), longitude=number(record, "longitude", -180, 180),
        coordinate_quality=string("geocode_status"), phone=string("station_phone"),
        network=string("ev_network"), network_website=string("ev_network_web"),
        facility_type=string("facility_type"), access_code=string("access_code"),
        access_detail_code=string("access_detail_code"),
        restricted_access=optional(record, "restricted_access", bool),
        access_hours=string("access_days_time"), registry_status_code=status,
        registry_status=STATUS.get(status), pricing=string("ev_pricing"),
        connector_types=None if connectors is None else tuple(connectors),
        level_1_ports=ports(record, "ev_level1_evse_num"), level_2_ports=ports(record, "ev_level2_evse_num"),
        dc_fast_ports=ports(record, "ev_dc_fast_num"), power_sharing=optional(record, "ev_power_sharing", bool),
        charging_units=None if units is None else tuple(charging_unit(item) for item in units),
        distance_miles=number(record, "distance"), registry_updated_at=string("updated_at"),
        last_confirmed_on=string("date_last_confirmed"),
    )


def station_list(response):
    records = tuple(station(record) for record in array(response["fuel_stations"]))
    total = count(response["total_results"])
    if total < len(records):
        raise ValueError("Inconsistent station results")
    return records, total


class NlrClient(JsonClient):
    def __init__(self, key=None, *, cache_seconds=900, **options):
        super().__init__("AFDC/NLR", "https://developer.nlr.gov/api/alt-fuel-stations/v1",
                         "X-Api-Key", api_key("NLR_API_KEY") if key is None else key,
                         cache_seconds=cache_seconds, **options)

    def nearby(self, longitude, latitude, *, radius_miles=5, limit=20, filters=StationFilters(), budget=None):
        longitude = numeric(longitude, -180, 180)
        latitude = numeric(latitude, -90, 90)
        query = dict(filters.parameters(), longitude=longitude, latitude=latitude,
                     radius=numeric(radius_miles, 0, 500), limit=count(limit, 1))
        (stations, total), source = self.request("nearby", "/nearest.json", station_list, query=query, budget=budget)
        return StationSearch(stations, total, source)

    def details(self, station_id, *, budget=None):
        count(station_id, 1)

        def parse(response):
            record = response["alt_fuel_station"]
            if record["id"] != station_id:
                raise ValueError("Mismatched station ID")
            if record["fuel_type_code"] != "ELEC":
                raise ProviderError(self.provider, "details", "not_an_ev_station")
            return station(record)

        result, source = self.request("details", f"/{station_id}.json", parse, budget=budget)
        return StationDetail(result, source)

    def along_route(self, geometry, *, distance_miles=2, limit=20, filters=StationFilters(), budget=None):
        if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
            raise ValueError("Expected a GeoJSON LineString")
        coordinates = positions(geometry.get("coordinates"))
        line = ",".join(f"{longitude:.8f} {latitude:.8f}" for longitude, latitude in coordinates)
        form = dict(filters.parameters(), route=f"LINESTRING({line})",
                    distance=numeric(distance_miles, 0, 100), limit=count(limit, 1))
        (stations, total), source = self.request("along_route", "/nearby-route.json", station_list,
                                                form=form, budget=budget)
        return StationSearch(stations, total, source)
