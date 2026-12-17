# ChargeIQ FastAPI backend

The FastAPI backend serves Drive, Intelligence, and Engineering under `/api/v1`. It uses the Phase 10A DuckDB serving snapshot, the existing transport services, and the Phase 9C decision-support model. The backend reads the local publications without starting Hadoop, Spark, or Hive.

## Windows startup

Run the following from the ChargeIQ repository root in PowerShell with Python 3.10.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
$env:CHARGEIQ_ENABLE_PROVIDERS = '0'
.\.venv\Scripts\python.exe -m backend --host 127.0.0.1 --port 8000
```

Use another PowerShell window to check the running API.

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/health'
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/ready'
Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/intelligence/overview'
```

Swagger UI is at `http://127.0.0.1:8000/docs`. The OpenAPI schema is at `/openapi.json`. Swagger UI loads its assets from the installed `swagger-ui-py` package and disables remote schema validation. The old `/redoc` URL redirects to the local Swagger UI.

For a disconnected installation, prepare a wheelhouse once on a connected Windows machine using the same Python version and architecture. Isolated builds allow pip to build the pinned FPDF wheel from source.

```powershell
python -m pip wheel --use-pep517 --wheel-dir .venv\wheels -r backend\requirements.txt
```

Copy the wheels to the offline machine alongside the repository and snapshot. After creating the virtual environment, use this installation command with the copied directory.

```powershell
.\.venv\Scripts\python.exe -m pip install --no-index --find-links .venv\wheels -r backend\requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

Copy the Phase 10A manifest and its active generation from `outputs/serving` to run from another machine. For Spark optimization and reconciliation, also copy the validated local reports listed below. Start a new backend process when publishing a new snapshot. An existing reader remains pinned to its opened generation.

| Configuration | Default | Behavior |
| --- | --- | --- |
| `CHARGEIQ_SNAPSHOT_ROOT` | `outputs/serving` | Local serving manifest and immutable generations |
| `CHARGEIQ_REPORTS_ROOT` | `outputs` | Validated publications for optimization and reconciliation |
| `CHARGEIQ_CORS_ORIGINS` | Empty | Comma-separated explicit HTTP(S) origins. For example, `http://localhost:5173` |
| `CHARGEIQ_ENABLE_PROVIDERS` | Disabled | Explicit `1` or `true` enables configured external clients |
| `NLR_API_KEY`, `ORS_API_KEY` | Unset by the backend | Read by the existing transport configuration from the environment or repository `.env` |

Keep the launch command above to disable raw URL access logs. The API logs sanitized error categories. CORS permits GET and POST, allows JSON request headers, exposes the download filename, and omits credentials. The service has no authentication layer. The default binding is loopback.

## Endpoints

All paths in the table are relative to `/api/v1`.

| Area | Method | Paths |
| --- | --- | --- |
| Operations | GET | `/health`, `/ready` |
| Drive registry | POST | `/drive/stations/nearby` |
| Drive registry | GET | `/drive/stations/{station_id}` |
| Drive external services | POST | `/drive/geocode`, `/drive/routes`, `/drive/itineraries` |
| Drive local calculations | GET | `/drive/vehicles` |
| Drive local calculations and historical matching | POST | `/drive/vehicle-calculations`, `/drive/station-history` |
| Intelligence demand | GET | `/intelligence/overview`, `/intelligence/demand/daily`, `/intelligence/demand/hourly` |
| Intelligence stations and geography | GET | `/intelligence/stations`, `/intelligence/stations/monthly`, `/intelligence/stations/compare`, `/intelligence/geography/sites` |
| Intelligence activity | GET | `/intelligence/occupancy/hourly`, `/intelligence/occupancy/profiles`, `/intelligence/network/evolution`, `/intelligence/anomalies` |
| Intelligence model outputs | GET | `/intelligence/forecasts/holdout`, `/intelligence/forecasts/cutoff` |
| Intelligence historical environmental estimates and fees | GET | `/intelligence/sustainability`, `/intelligence/revenue` |
| Infrastructure decision support | GET | `/intelligence/infrastructure/baselines`, `/intelligence/infrastructure/rankings` |
| Infrastructure decision support | POST | `/intelligence/infrastructure/rankings`, `/intelligence/infrastructure/simulations`, `/intelligence/infrastructure/reports/{report_format}` |
| Engineering | GET | `/engineering/benchmarks/trials`, `/engineering/benchmarks/summary`, `/engineering/spark/optimization`, `/engineering/data-quality`, `/engineering/reconciliation`, `/engineering/ml-evaluation`, `/engineering/provenance` |

### Query and request contracts

- Table responses include the dataset name, data kind, snapshot content ID, coverage, rows, and page offsets. The default page size is 50 with a maximum of 500. The maximum offset is 100,000. Decimal measurements are serialized as strings.
- Use repeated `filter=field=value` parameters for up to eight distinct equality filters. Values use the field's type, including `true` and `false` for booleans and `null` for missing data. Dates use inclusive ISO `date_from` and `date_to` on date-indexed tables. Use four repeated `bounds` values in west, south, east, north order on geographic tables. The generated OpenAPI lists each table's sortable fields. The dataset key breaks sort ties.
- Station comparison accepts two to ten repeated `station_id` values. It returns matching archived station summaries and the requested IDs absent from the archive.
- Drive locations accept a place string or a `[longitude, latitude]` pair. Vehicle inputs accept an inline vehicle configuration or the `compact` and `touring` presets. Historical matching accepts a caller-supplied electric AFDC station object using the documented subset of station and equipment fields. This route works offline.
- Request targets are capped at 8 KiB and bodies at 64 KiB, including bodies supplied without Content-Length. Body reads have a five-second deadline. Validation and operational errors return an `error` object with `code`, `message`, and optional `dataset` and `details`. Four worker operations can run per process. Up to 16 requests can wait for a worker for at most 750 ms. A full queue or expired wait returns `503 server_busy`. The 15-second worker response deadline includes queue wait. A running job that times out retains its slot until the underlying work finishes. Access to the local DuckDB connection is serialized.
- Liveness reports process availability. Readiness verifies the local snapshot's manifest, hashes, and dataset contracts. A missing or degraded snapshot returns 503 with per-dataset details when a valid manifest is available. Readiness also reports capability and provider configuration flags, Spark optimization validation, and reconciliation input presence. Provider flags describe local configuration without probing external services.

### Data semantics and providers

Historical occupancy measures past connected-port activity, including connected idle time. Forecast rows identify held-out predictions or a historical cutoff forecast. Recorded fees preserve currency and missing-fee coverage. The infrastructure ranking is an exploratory assessment of archived evidence. Simulation responses label hypothetical outcomes and keep observed port counts, assumed existing ports, and modeled capacity separate. Served demand is constrained by the utilization target. Simple payback uses incremental operating margin relative to the same demand scenario with no added ports. Capacity, scenario, economics, emissions, stress, and ranking assumptions are editable.

Registry discovery, geocoding, routing, and itinerary planning use the existing optional clients. Readiness and startup make zero provider requests. Coordinates-only station discovery needs NLR. A text location also needs ORS. Routes need ORS, with NLR required when a registry corridor is requested. Itinerary planning requires both providers. Each operation can spend at most 12 HTTP attempts in total, with up to four NLR attempts and eight ORS attempts. The production clients use a three-second socket timeout and one attempt per upstream operation. Cached results consume zero attempts. A route can return a partial result when corridor discovery fails. Retained registry status describes the station listing lifecycle. Live charger availability is unavailable.

### Simulation and downloads

```powershell
$base = 'http://127.0.0.1:8000/api/v1/intelligence'
Invoke-RestMethod "$base/demand/daily?date_from=2019-11-01&date_to=2019-11-30&limit=30"
Invoke-RestMethod "$base/infrastructure/baselines"
$study = Get-Content -Raw decision_support\example_study.json
Invoke-RestMethod "$base/infrastructure/simulations" -Method Post -ContentType 'application/json' -Body $study
Invoke-WebRequest "$base/infrastructure/reports/pdf" -Method Post -ContentType 'application/json' -Body $study -OutFile .\chargeiq-infrastructure.pdf
```

Report formats are `json`, `csv`, and `pdf`. Reports use fixed attachment filenames and in-memory rendering. Each format includes scenario assumptions and snapshot provenance. CSV applies the Phase 9C formula escaping rules.

## Engineering inputs and verification

The Spark optimization route reads `spark_analytics_report.json` and exposes CSV/Parquet, cache, and partition-pruning measurements. The reconciliation route uses `hive_report.json`, `mapreduce_report.json`, `advanced_analytics_report.json`, `forecasting_report.json`, `forecast_model_comparison.csv`, `benchmark_results.csv`, `benchmark_report.json`, and `preprocessing_report.json` to compare the snapshot against the validated local publications. The remaining analytical routes and report downloads read only the serving snapshot. Optimization output excludes physical plans, Spark job IDs, and configuration fields.

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -p 'test_backend*.py' -v
```

Run the full suite with the Python interpreter used by the existing Spark/PySpark test environment.

```powershell
python -m pip install -r backend\requirements.txt
python -B -m unittest discover -s tests -p 'test_*.py'
```

The API tests use FastAPI TestClient, socket-free provider fixtures, and local DuckDB. The publication comparisons require the validated snapshot and prior analytical reports. [Frontend integration reference](frontend_api.md) · [Phase 10C.2 readiness report](phase10c2_verification.md)

