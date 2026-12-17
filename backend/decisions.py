"""Infrastructure decisions and in-memory Phase 9C downloads."""

from io import StringIO
from types import SimpleNamespace
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, Field, JsonValue
from pydantic_core import to_jsonable_python

from decision_support.model import Baseline, Capacity, CapacityEstimate, Economics, Emissions, Scenario, StressFactors
from decision_support.pdf import render_pdf
from decision_support.ranking import EvidencePolicy, normalized_weights
from decision_support.reports import Study, assemble_report, baselines, json_text, render_csv

from .runtime import ApiError
from .schemas import Input, PageResponse, Pagination, domain_input

router = APIRouter(prefix="/intelligence/infrastructure", tags=["Intelligence"])


class Weights(Input):
    demand: float = Field(ge=0, le=1e15, strict=True)
    occupancy: float = Field(ge=0, le=1e15, strict=True)
    distance: float = Field(ge=0, le=1e15, strict=True)
    infrastructure_scarcity: float = Field(ge=0, le=1e15, strict=True)
    positive_trend: float = Field(ge=0, le=1e15, strict=True)
    coverage: float = Field(ge=0, le=1e15, strict=True)


class RankingRequest(Input):
    evidence: domain_input(EvidencePolicy) = Field(default_factory=EvidencePolicy)
    weights: Weights | None = None
    perturbation: float = Field(.25, strict=True, ge=0, le=1)
    top_k: int = Field(5, strict=True, ge=1, le=100)

    def study_fields(self):
        weights = None if self.weights is None else self.weights.model_dump()
        if weights is not None:
            try:
                normalized_weights(weights)
                normalized_weights({name: value * (1 + self.perturbation) for name, value in weights.items()})
            except ValueError:
                raise ApiError(422, "invalid_weights",
                               "Ranking weights must include a positive value and stay in range after perturbation.") from None
        return {"evidence": self.evidence, "weights": weights,
                "perturbation": self.perturbation, "top_k": self.top_k}


class StudyRequest(Input):
    year: int = Field(strict=True, ge=1900, le=9999)
    capacity: domain_input(Capacity)
    scenarios: list[domain_input(Scenario)] = Field(min_length=1, max_length=30)
    economics: domain_input(Economics) | None = None
    emissions: domain_input(Emissions) | None = None
    stress: domain_input(StressFactors) | None = None
    ranking: RankingRequest = Field(default_factory=RankingRequest)

    def study(self):
        if len({scenario.name for scenario in self.scenarios}) != len(self.scenarios):
            raise ApiError(422, "duplicate_scenario", "Provide unique scenario names.")
        return Study(self.year, self.capacity, tuple(self.scenarios), self.economics,
                     self.emissions, self.stress, **self.ranking.study_fields())


class CandidateRow(BaseModel):
    cell_id: str
    latitude: float
    longitude: float
    grid_m: int
    evidence: dict[str, JsonValue]
    components: dict[str, float | None]
    weighted_contributions: dict[str, float | None]
    score: float | None
    rank: int | None
    status: str
    evidence_flags: list[str]
    ranking_drivers: list[dict[str, JsonValue]]
    sensitivity: dict[str, JsonValue]


class RankingResponse(BaseModel):
    assessment: dict[str, JsonValue]
    page: PageResponse[CandidateRow]


class ScenarioResult(BaseModel):
    data_kind: Literal["hypothetical_scenario"]
    scenario: Scenario
    capacity_assumptions: Capacity
    economics_assumptions: Economics | None
    emissions_assumptions: Emissions | None
    stress_assumptions: StressFactors | None
    observed_baseline: Baseline
    modeled_historical_demand_reference: CapacityEstimate
    estimate: CapacityEstimate
    comparison_to_observed: dict[str, float]
    economics: dict[str, JsonValue] | None
    sustainability: dict[str, JsonValue] | None
    uncertainty: dict[str, JsonValue] | None


class SimulationResponse(BaseModel):
    data_kind: Literal["hypothetical_scenario"] = "hypothetical_scenario"
    content_id: str
    scenarios: list[ScenarioResult]


class BaselineResponse(BaseModel):
    data_kind: Literal["archived_observations"] = "archived_observations"
    content_id: str
    baselines: list[Baseline]


def decision_inputs(service, year):
    data = service.snapshot.document("decision_inputs")
    if not any(row["year"] == year for row in data["baselines"]):
        raise ApiError(422, "unknown_baseline_year", "Choose a year from the published baselines.",
                       dataset="decision_inputs")
    return data


@router.get("/baselines", response_model=BaselineResponse)
async def published_baselines(request: Request):
    runtime = request.app.state.runtime

    def read():
        service = runtime.analytics()
        return {"content_id": service.snapshot.manifest["content_id"],
                "baselines": baselines(service.snapshot.document("decision_inputs"))}

    return await runtime.run(read)


async def rankings(request, pagination, options=None):
    runtime = request.app.state.runtime

    def read():
        result = runtime.analytics().rankings(study=options, **pagination.model_dump())
        return to_jsonable_python(result)

    return await runtime.run(read)


@router.get("/rankings", response_model=RankingResponse)
async def default_rankings(request: Request, pagination: Annotated[Pagination, Query()]):
    return await rankings(request, pagination)


@router.post("/rankings", response_model=RankingResponse)
async def custom_rankings(request: Request, payload: RankingRequest, pagination: Annotated[Pagination, Query()]):
    return await rankings(request, pagination, SimpleNamespace(**payload.study_fields()))


@router.post("/simulations", response_model=SimulationResponse)
async def simulate(request: Request, payload: StudyRequest):
    runtime = request.app.state.runtime
    study = payload.study()

    def run():
        service = runtime.analytics()
        decision_inputs(service, study.year)
        return {"content_id": service.snapshot.manifest["content_id"], "scenarios": service.simulate(study)}

    return await runtime.run(run)


REPORT_TYPES = {"json": "application/json", "csv": "text/csv", "pdf": "application/pdf"}


def render_report(service, study, report_format):
    inputs = decision_inputs(service, study.year)
    manifest = service.snapshot.manifest
    names = ("decision_inputs", "transport_history", "sustainability", "forecast_metrics")
    sources = [{"path": manifest["datasets"][name]["path"],
                "sha256": manifest["datasets"][name]["sha256"],
                "purpose": f"Validated serving dataset {name} in snapshot {manifest['content_id']}"}
               for name in names]
    environment = service.query("sustainability", limit=2).rows
    if len(environment) != 1:
        raise ApiError(503, "report_unavailable", "The verified snapshot has incomplete environmental totals.")
    metrics = service.query("forecast_metrics", limit=500)
    if not metrics.rows or metrics.next_offset is not None:
        raise ApiError(503, "report_unavailable", "The forecast scorecard is empty or exceeds the report size limit.")
    report = assemble_report(study, inputs, service.history(), to_jsonable_python(environment[0]),
                             list(metrics.rows), sources)
    if report_format == "json":
        return json_text(report).encode("utf-8")
    if report_format == "csv":
        output = StringIO(newline="")
        render_csv(report, output)
        return output.getvalue().encode("utf-8")
    return render_pdf(report).output(dest="S").encode("latin-1")


@router.post("/reports/{report_format}", response_class=Response, responses={
    200: {"description": "Phase 9C attachment", "content": {
        media_type: {"schema": {"type": "string", "format": "binary"}} for media_type in REPORT_TYPES.values()
    }}
})
async def download(request: Request, payload: StudyRequest, report_format: Literal["json", "csv", "pdf"]):
    runtime = request.app.state.runtime
    study = payload.study()
    body = await runtime.run(lambda: render_report(runtime.analytics(), study, report_format))
    return Response(body, media_type=REPORT_TYPES[report_format], headers={
        "Content-Disposition": f'attachment; filename="chargeiq-infrastructure.{report_format}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    })

