"""Shared API contracts and dataset-specific response schemas."""

from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Literal, TypeVar, Generic

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, JsonValue, create_model

from serving.catalog import TABLES
from serving.engine import MAX_LIMIT, MAX_OFFSET
from transport.history import HistoricalIntelligence
from transport.schemas import DrivingRoute
from transport.transportation import StationResults
from transport.vehicle import ChargingEstimate, TripEnergy

T = TypeVar("T")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


def domain_input(model):
    """Validate raw JSON values before Pydantic can coerce domain dataclass fields."""
    def validate(value):
        if not isinstance(value, dict):
            return value
        try:
            return model(**value)
        except OverflowError:
            raise ValueError("A configuration number is outside the supported range.") from None
        except TypeError:
            raise ValueError("The configuration contains missing or unknown fields.") from None

    return Annotated[model, BeforeValidator(validate)]


class Error(BaseModel):
    code: str
    message: str
    dataset: str | None = None
    details: dict[str, JsonValue] | None = None


class ErrorResponse(BaseModel):
    error: Error


class Pagination(Input):
    limit: int = Field(50, ge=1, le=MAX_LIMIT)
    offset: int = Field(0, ge=0, le=MAX_OFFSET)


class TableQuery(Pagination):
    filter: list[Annotated[str, Field(max_length=220)]] = Field(
        default_factory=list, max_length=8, description="Repeat field=value for named equality filters. Use null for SQL null.")
    date_from: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str | None = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    bounds: list[float] | None = Field(None, min_length=4, max_length=4,
                                      description="Repeat in west, south, east, north order.")
    sort: str | None = Field(None, max_length=64)
    descending: bool = False


class PageResponse(BaseModel, Generic[T]):
    dataset: str
    data_kind: str
    content_id: str
    coverage: dict[str, JsonValue]
    rows: list[T]
    limit: int
    offset: int
    next_offset: int | None


@lru_cache
def row_model(dataset):
    types = {"VARCHAR": str, "BIGINT": int, "DOUBLE": float, "DATE": date, "BOOLEAN": bool,
             "DECIMAL(34,12)": Decimal, "VARCHAR[]": list[str]}
    return create_model(
        "".join(part.title() for part in dataset.split("_")) + "Row",
        **{name: (types[kind] | None, ...) for name, kind in TABLES[dataset].schema},
    )


class ProviderIssue(BaseModel):
    provider: str
    operation: str
    code: str
    status: int | None = None
    retry_after_seconds: float | None = None


class Attempts(BaseModel):
    nlr: int = Field(serialization_alias="AFDC/NLR", validation_alias="AFDC/NLR")
    ors: int = Field(serialization_alias="HeiGIT/ORS", validation_alias="HeiGIT/ORS")
    total: int


class DriveResponse(BaseModel, Generic[T]):
    data_kind: str
    status: str
    data: T
    provider_errors: tuple[ProviderIssue, ...]
    requests: Attempts


class CorridorRoute(BaseModel):
    route: DrivingRoute
    energy: TripEnergy | None
    corridor: StationResults | None


class HistoryResponse(BaseModel):
    registry_kind: Literal["external_registry_supplied_by_caller"]
    station_id: int
    historical: HistoricalIntelligence


class VehicleCalculation(BaseModel):
    data_kind: Literal["vehicle_estimate"] = "vehicle_estimate"
    trip: TripEnergy | None = None
    charging: ChargingEstimate | None = None
    starting_usable_range_km: float | None = None


class DatasetStatus(BaseModel):
    status: str
    kind: str
    source: str
    format: str
    schema_fields: dict[str, str] = Field(validation_alias="schema", serialization_alias="schema")
    rows: int
    coverage: dict[str, JsonValue]
    bytes: int
    sha256: str
    error: Error | None = None


class SnapshotStatus(BaseModel):
    status: str
    content_id: str
    exported_at: str
    age_hours: float
    archive: dict[str, str]
    payload_bytes: int
    datasets: dict[str, DatasetStatus]


class ProviderStatus(BaseModel):
    configured: bool
    enabled: bool


class Health(BaseModel):
    status: Literal["ok"] = "ok"


class Readiness(BaseModel):
    status: str
    snapshot: SnapshotStatus | None = None
    error: Error | None = None
    capabilities: dict[str, bool]
    providers: dict[str, ProviderStatus]
    engineering_publications: dict[str, str]

