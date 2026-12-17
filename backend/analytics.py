"""Read-only analytical routes and station comparison."""

from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from typing import Annotated

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, StringConstraints

from serving.catalog import TABLES

from .runtime import ApiError
from .schemas import PageResponse, TableQuery, row_model

intelligence = APIRouter(prefix="/intelligence", tags=["Intelligence"])
engineering = APIRouter(prefix="/engineering", tags=["Engineering"])


def typed_filters(dataset, entries):
    fields = dict(TABLES[dataset].schema)
    filters = {}
    for entry in entries:
        name, separator, value = entry.partition("=")
        if not separator or name not in fields or name in filters or fields[name].endswith("[]"):
            raise ApiError(422, "invalid_filter", "Use unique equality filters on fields in the dataset.",
                           dataset=dataset)
        kind = fields[name]
        if value == "null":
            parsed = None
        else:
            try:
                if kind == "BOOLEAN":
                    parsed = {"true": True, "false": False}[value]
                elif kind == "BIGINT":
                    parsed = int(value)
                elif kind == "DOUBLE" or kind.startswith("DECIMAL"):
                    parsed = Decimal(value)
                else:
                    parsed = value
            except (ValueError, KeyError, InvalidOperation):
                raise ApiError(422, "invalid_filter", "A filter value does not match the field type.",
                               dataset=dataset) from None
        filters[name] = parsed
    return filters


def table_endpoint(dataset):
    async def read(request: Request, params: Annotated[TableQuery, Query()]):
        runtime = request.app.state.runtime
        filters = typed_filters(dataset, params.filter)

        def query():
            return asdict(runtime.analytics().query(
                dataset, filters=filters, **params.model_dump(exclude={"filter"})))

        return await runtime.run(query)

    return read


INTELLIGENCE_TABLES = {
    "/overview": ("overview", "Historical network overview"),
    "/demand/daily": ("daily_demand", "Historical daily demand"),
    "/demand/hourly": ("hourly_arrivals", "Historical arrivals by hour"),
    "/stations": ("stations", "Explore archived stations"),
    "/stations/monthly": ("station_monthly", "Archived station trends by month"),
    "/geography/sites": ("sites", "Archived sites and geographic evidence"),
    "/occupancy/hourly": ("occupancy_hourly", "Historical connection occupancy"),
    "/occupancy/profiles": ("activity_profiles", "Historical activity profiles"),
    "/network/evolution": ("network_evolution", "Archived infrastructure and demand evolution"),
    "/anomalies": ("anomalies", "Published historical demand anomalies"),
    "/forecasts/holdout": ("forecast_predictions", "Held-out historical forecasts and observed comparison"),
    "/forecasts/cutoff": ("forecast_cutoff", "Forecasts from the historical archive cutoff"),
    "/sustainability": ("sustainability", "Source-reported environmental estimates"),
    "/revenue": ("revenue", "Recorded historical fees with currency and coverage"),
}
ENGINEERING_TABLES = {
    "/benchmarks/trials": ("benchmark_trials", "Recorded processing engine benchmark trials"),
    "/benchmarks/summary": ("benchmark_summary", "Recorded processing engine benchmark summary"),
    "/data-quality": ("data_quality", "Recorded data quality measurements"),
    "/ml-evaluation": ("forecast_metrics", "Phase 8 model evaluation metrics"),
}

for router, endpoints in ((intelligence, INTELLIGENCE_TABLES), (engineering, ENGINEERING_TABLES)):
    for path, (dataset, summary) in endpoints.items():
        table = TABLES[dataset]
        scalar_fields = ", ".join(name for name, kind in table.schema if not kind.endswith("[]"))
        descriptions = [f"Equality filters and sorting support {scalar_fields}."]
        if table.date_column:
            descriptions.append(f"Inclusive date filters apply to {table.date_column}.")
        if {"latitude", "longitude"} <= set(table.names):
            descriptions.append("Geographic bounds are supported.")
        router.add_api_route(path, table_endpoint(dataset), methods=["GET"], name=dataset, summary=summary,
                             description=" ".join(descriptions), response_model=PageResponse[row_model(dataset)])


class StationComparison(BaseModel):
    data_kind: str
    content_id: str
    stations: list[row_model("stations")]
    missing_station_ids: list[str]


StationKey = Annotated[str, StringConstraints(min_length=1, max_length=180)]


@intelligence.get("/stations/compare", response_model=StationComparison)
async def compare_stations(request: Request,
                           station_id: Annotated[list[StationKey], Query(min_length=2, max_length=10)]):
    if len(set(station_id)) != len(station_id):
        raise ApiError(422, "invalid_query", "Provide distinct station IDs.", dataset="stations")
    runtime = request.app.state.runtime

    def compare():
        service = runtime.analytics()
        stations, missing = [], []
        for identifier in station_id:
            page = service.query("stations", filters={"station_id": identifier}, limit=1)
            if page.rows:
                stations.append(page.rows[0])
            else:
                missing.append(identifier)
        return {"data_kind": page.data_kind, "content_id": page.content_id,
                "stations": stations, "missing_station_ids": missing}

    return await runtime.run(compare)

