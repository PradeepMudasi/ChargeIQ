"""ChargeIQ FastAPI application factory."""

import asyncio
from contextlib import asynccontextmanager
from importlib.metadata import distribution
import json

from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException

from serving.snapshot import ServingError

from .analytics import engineering, intelligence
from .decisions import router as decisions
from .drive import router as drive
from .engineering import RECONCILIATION_SOURCES, spark_results
from .runtime import ApiError, LOG, Runtime, Settings
from .schemas import Error, ErrorResponse, Health, Readiness


def failure(status, code, message, *, dataset=None, details=None, headers=None):
    body = ErrorResponse(error=Error(code=code, message=message, dataset=dataset, details=details))
    return JSONResponse(body.model_dump(exclude_none=True), status_code=status, headers=headers)


class ApiCORS(CORSMiddleware):
    def preflight_response(self, request_headers):
        response = super().preflight_response(request_headers)
        if response.status_code == 400:
            headers = {key: value for key, value in response.headers.items()
                       if key not in {"content-type", "content-length"}}
            return failure(400, "cors_preflight_denied", "This cross-origin request is not permitted.", headers=headers)
        return response


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return fields


def invalid_constant(_value):
    raise ValueError("Invalid JSON number")


class RequestLimits:
    """Cap request targets and bodies before FastAPI parses user input."""

    def __init__(self, app, settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if len(scope.get("raw_path", b"")) + len(scope["query_string"]) > 8192:
            await failure(414, "request_target_too_long", "The request target is too long.")(scope, receive, send)
            return
        headers = Headers(scope=scope)
        lengths = headers.getlist("content-length")
        limit = self.settings.body_bytes
        if lengths:
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
                await failure(400, "invalid_content_length", "Content-Length must be a single byte count.")(
                    scope, receive, send)
                return
            digits = lengths[0].lstrip("0") or "0"
            if len(digits) > len(str(limit)) or int(digits) > limit:
                await failure(413, "request_too_large", "The request body exceeds the configured limit.")(
                    scope, receive, send)
                return
        chunks = bytearray()
        deadline = asyncio.get_running_loop().time() + self.settings.body_seconds
        try:
            while True:
                remaining = deadline - asyncio.get_running_loop().time()
                message = await asyncio.wait_for(receive(), timeout=max(0, remaining))
                if message["type"] == "http.disconnect":
                    return
                chunk = message.get("body", b"")
                if len(chunks) + len(chunk) > limit:
                    await failure(413, "request_too_large", "The request body exceeds the configured limit.")(
                        scope, receive, send)
                    return
                chunks.extend(chunk)
                if not message.get("more_body", False):
                    break
        except asyncio.TimeoutError:
            await failure(408, "request_body_timeout", "The request body did not arrive in time.")(
                scope, receive, send)
            return
        if chunks and scope["method"] in {"POST", "PUT", "PATCH"}:
            media_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if media_type != "application/json" and not (
                    media_type.startswith("application/") and media_type.endswith("+json")):
                await failure(415, "unsupported_media_type", "Send a JSON request body.")(scope, receive, send)
                return
            try:
                # The default JSON decoder silently accepts repeated names and NaN.
                json.loads(chunks, object_pairs_hook=unique_fields, parse_constant=invalid_constant)
            except (ValueError, RecursionError):
                await failure(422, "invalid_json", "Send valid JSON with unique object fields.")(scope, receive, send)
                return
        replayed = False

        async def replay():
            nonlocal replayed
            if replayed:
                return await receive()
            replayed = True
            return {"type": "http.request", "body": bytes(chunks), "more_body": False}

        started = False

        async def track(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                if scope["path"].startswith("/api/v1/drive/"):
                    message["headers"] = [*message.get("headers", ()), (b"cache-control", b"no-store")]
            await send(message)

        try:
            await self.app(scope, replay, track)
        except Exception as exc:
            # Exception text and request targets can contain credentials, addresses or local paths.
            LOG.error("request_failed exception_type=%s", type(exc).__name__)
            if not started:
                await failure(500, "internal_error", "The API could not complete the request.")(scope, receive, send)


def readiness(runtime):
    status, error = None, None
    try:
        status = runtime.analytics().status(verify=True)
    except ServingError as exc:
        error = exc.as_dict()

    datasets = {} if status is None else status["datasets"]

    def verified(*names):
        return all(datasets.get(name, {}).get("status") == "verified" for name in names)

    try:
        spark_results(runtime.settings.reports_root)
        spark_state = "available"
    except ServingError as exc:
        spark_state = exc.code
    sources_present = all((runtime.settings.reports_root / name).is_file() for name in RECONCILIATION_SOURCES)
    providers = {name: {"configured": configured, "enabled": name in runtime.clients}
                 for name, configured in runtime.configured.items()}
    enabled = runtime.clients.keys()
    capabilities = {
        "vehicle_calculations": True,
        "historical_station_matching": verified("transport_history"),
        "registry_discovery": "nlr" in enabled,
        "geocoding_and_routing": "ors" in enabled,
        "charging_itineraries": {"nlr", "ors"} <= enabled,
        "historical_analytics": verified("overview", "daily_demand", "stations", "sites", "occupancy_hourly",
                                         "activity_profiles", "network_evolution", "station_monthly",
                                         "hourly_arrivals", "anomalies", "sustainability", "revenue"),
        "historical_forecasts": verified("forecast_predictions", "forecast_cutoff", "forecast_metrics"),
        "infrastructure_decisions": verified("decision_inputs"),
        "decision_report_downloads": verified("decision_inputs", "transport_history", "sustainability",
                                              "forecast_metrics"),
        "engineering_metrics": verified("benchmark_trials", "benchmark_summary", "data_quality", "forecast_metrics"),
        "spark_optimization": spark_state == "available",
        "reconciliation_inputs_present": sources_present,
    }
    state = "unavailable" if status is None else status["status"]
    return Readiness(status=state, snapshot=status, error=error, providers=providers,
                     capabilities=capabilities, engineering_publications={
                         "spark_optimization": spark_state,
                         "reconciliation": "sources_present" if sources_present else "missing_dataset",
                     })


def create_app(settings=None, *, providers=None):
    settings = Settings.from_env() if settings is None else settings

    @asynccontextmanager
    async def lifespan(app):
        runtime = Runtime(settings, providers)
        app.state.runtime = runtime
        try:
            yield
        finally:
            await asyncio.to_thread(runtime.close)

    app = FastAPI(
        title="ChargeIQ API", version="1.0.0", lifespan=lifespan,
        docs_url=None, redoc_url=None,
        description="Offline archive analytics, historical model forecasts, hypothetical infrastructure studies, "
                    "and optional external transportation services. Occupancy measures historical connections. "
                    "External registry status describes station listings. Live charger availability is unavailable.",
    )

    @app.get("/docs", include_in_schema=False)
    async def docs():
        return get_swagger_ui_html(
            openapi_url=app.openapi_url, title="ChargeIQ API - Swagger UI",
            swagger_js_url="/docs/swagger-ui-bundle.js", swagger_css_url="/docs/swagger-ui.css",
            swagger_favicon_url="/docs/favicon-32x32.png", swagger_ui_parameters={"validatorUrl": None},
        )

    @app.get("/redoc", include_in_schema=False)
    async def docs_redirect():
        return RedirectResponse("/docs")

    @app.get("/docs/{asset}", include_in_schema=False)
    async def docs_asset(asset: str):
        if asset not in {"swagger-ui-bundle.js", "swagger-ui.css", "favicon-32x32.png"}:
            raise HTTPException(404)
        path = distribution("swagger-ui-py").locate_file("swagger_ui/static") / asset
        return FileResponse(path, headers={"X-Content-Type-Options": "nosniff"})

    @app.exception_handler(ApiError)
    async def api_error(_request, exc):
        return failure(exc.status, exc.code, exc.message, dataset=exc.dataset, details=exc.details)

    @app.exception_handler(ServingError)
    async def serving_error(_request, exc):
        status = {"invalid_query": 422, "unknown_dataset": 404, "reconciliation_failed": 409}.get(exc.code, 503)
        return failure(status, exc.code, str(exc), dataset=exc.dataset)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request, exc):
        return failure(422, "validation_error", "The request fields did not pass validation.",
                       details={"issues": [item["type"] for item in exc.errors()][:20]})

    @app.exception_handler(HTTPException)
    async def http_error(_request, exc):
        return failure(exc.status_code, f"http_{exc.status_code}", "The requested operation is unavailable.",
                       headers=exc.headers)

    api = APIRouter(prefix="/api/v1", responses={
        status: {"model": ErrorResponse} for status in (400, 404, 408, 409, 413, 414, 415, 422, 500, 502, 503, 504)
    })

    @api.get("/health", tags=["Operations"], response_model=Health)
    async def health():
        return Health()

    @api.get("/ready", tags=["Operations"], response_model=Readiness,
             responses={503: {"model": Readiness | ErrorResponse,
                              "description": "Serving snapshot unavailable or API workers busy"}})
    async def ready(request: Request, response: Response):
        runtime = request.app.state.runtime
        result = await runtime.run(readiness, runtime)
        if result.status != "ready":
            response.status_code = 503
        return result

    for router in (drive, intelligence, decisions, engineering):
        api.include_router(router)
    app.include_router(api)
    app.add_middleware(RequestLimits, settings=settings)
    if settings.cors_origins:
        app.add_middleware(ApiCORS, allow_origins=list(settings.cors_origins),
                           allow_methods=["GET", "POST"], allow_headers=["Content-Type"],
                           expose_headers=["Content-Disposition"], allow_credentials=False, max_age=600)
    return app


app = create_app()

