# ChargeIQ Phase 10B verification

Phase 10B adds 37 HTTP operations across 36 versioned paths. The backend starts with external providers disabled. A clean Windows Python 3.10 virtual environment installed the pinned backend dependencies and passed `pip check`. Uvicorn served the versioned API over loopback using the documented startup entry point.

## Implemented operations

Paths below are relative to `/api/v1`. Swagger UI is available at `/docs` and the OpenAPI schema at `/openapi.json`. [Backend setup and contracts](fastapi_backend.md)

| Area | Methods and paths |
| --- | --- |
| Operations | GET `/health`, `/ready` |
| Drive | GET `/drive/stations/{station_id}`, `/drive/vehicles` |
| Drive | POST `/drive/stations/nearby`, `/drive/geocode`, `/drive/routes`, `/drive/itineraries`, `/drive/vehicle-calculations`, `/drive/station-history` |
| Historical demand and infrastructure | GET `/intelligence/overview`, `/intelligence/demand/daily`, `/intelligence/demand/hourly`, `/intelligence/network/evolution` |
| Stations and geography | GET `/intelligence/stations`, `/intelligence/stations/monthly`, `/intelligence/stations/compare`, `/intelligence/geography/sites` |
| Occupancy and anomalies | GET `/intelligence/occupancy/hourly`, `/intelligence/occupancy/profiles`, `/intelligence/anomalies` |
| Forecasts, sustainability, and fees | GET `/intelligence/forecasts/holdout`, `/intelligence/forecasts/cutoff`, `/intelligence/sustainability`, `/intelligence/revenue` |
| Decision support | GET `/intelligence/infrastructure/baselines`, `/intelligence/infrastructure/rankings` |
| Decision support | POST `/intelligence/infrastructure/rankings`, `/intelligence/infrastructure/simulations`, `/intelligence/infrastructure/reports/{report_format}` |
| Engineering | GET `/engineering/benchmarks/trials`, `/engineering/benchmarks/summary`, `/engineering/spark/optimization`, `/engineering/data-quality`, `/engineering/reconciliation`, `/engineering/ml-evaluation`, `/engineering/provenance` |

## Automated verification

| Suite | Passed | Failures or skips |
| --- | ---: | ---: |
| Existing suites | 166 | 0 |
| Phase 10B API and integration | 26 | 0 |
| **Combined** | **192** | **0** |

The combined unittest discovery run used Spark `local[2]` for the existing Spark tests. It finished in 233.836 seconds with exit code 0. Windows printed an access-denied message after the successful test summary. The 26 API tests also passed separately in the clean backend-only environment, and the 21 Phase 9C tests passed separately after the report refactor.

The API suite exercised every analytical table route, parameter and body bounds, CORS, timeout and worker saturation behavior, concurrent DuckDB reads, and missing or corrupted manifests and datasets. Provider tests covered discovery, registry details, geocoding, routing, partial failures, cached responses, a road-validated charging itinerary, and attempt-budget exhaustion. Download tests verified JSON, CSV, and PDF attachment headers and CSV formula escaping.

- API overview totals matched the validated Hive report at **259,411 sessions** and **2,216,493.714656 kWh**. The 13 site rows matched Phase 9A at **247,139 located sessions** and **2,117,013.781450 kWh**.
- The reconciliation endpoint matched **2,377,235,029** network occupied-port seconds, a **45-port** historical peak, all **24** forecast scorecard rows, both cutoff forecasts, **40** benchmark trials, **12** benchmark summary groups, and **five** historical revenue groups. The API also matched the published Spark cache benchmark median and excluded job metadata.
- The Phase 9C API scenario results matched the validated report field for field. Representative ranked candidates matched, including rank sensitivity. Editing port and utilization assumptions changed modeled service while preserving the observed baseline. The reported payback continued to use incremental operating margin relative to the same scenario without expansion.

## HTTP response latency

Measured after the test runs with one clean Uvicorn process and a persistent loopback HTTP connection. Each warm workload had one warm-up request and 25 timed requests. Times include the full response body. First readiness in that process took **138.293 ms** and verified all 20 datasets. The operating-system file cache remained warm. These measurements describe the verification run.

| Workload | Warm median (ms) | Warm p95 (ms) |
| --- | ---: | ---: |
| Readiness, 20 datasets | 28.913 | 44.769 |
| Historical overview | 4.404 | 5.424 |
| November 2019 daily demand | 6.190 | 7.122 |
| One week of historical network occupancy, limit 168 | 11.970 | 12.614 |
| ML evaluation, 24 rows | 5.302 | 8.815 |
| Infrastructure rankings, 10 rows | 14.400 | 33.610 |
| Phase 9C simulations | 6.090 | 7.564 |
| Decision-support PDF | 41.254 | 59.072 |

## Offline operation and provider requests

The clean application environment omitted Hadoop, Spark, Hive, and Java configuration. The API suite blocked Python outbound connection creation and DNS. Readiness, historical queries, engineering reconciliation, rankings, simulations, and downloads used local files. The loopback smoke test verified that provider geocoding returned 503 in the default disabled configuration. Provider-enabled tests injected mock or fixture openers.

**Live AFDC/NLR requests amounted to 0. Live ORS requests amounted to 0.** Startup and readiness initiated zero provider requests.

## Protected data integrity

- Raw SHA-256 comparisons covered **263 local files**, including five under `data/`, one under `output/`, and 257 under `outputs/`. The comparison included the snapshot manifest, its active payloads, and previous output files. All hashes matched.
- The read-only HDFS checksum audit matched the published Phase 1–8 catalog for **nine datasets and 261 files**. The **38** Phase 9A publication files matched the recorded fingerprint `049fa16ec03cc17aa3251a83b10327415edd3fe8c82a636c94ee66030c5ce847`.
- The verified Phase 10A serving generation retained content ID `cee5505392db786152e944aeb7297d0796c50cf9255904bdf0fbbe1d3de998c2`. Readiness reported all **20 datasets** verified.

## Remaining limitations

- External Drive behavior was verified with fixtures. Live charger availability is unavailable. The registry describes station listings, and occupancy describes historical connection activity.
- Spark optimization and reconciliation require the corresponding validated local reports alongside the snapshot. An open process stays on its selected snapshot generation until restart.
- The API is configured for local use by default and has no authentication layer. The default Swagger UI requires CDN assets. The OpenAPI JSON remains available offline.
- A 504 bounds the HTTP wait. An already-running local operation keeps its worker slot until it returns. Provider attempts also have upstream socket and attempt limits.

## Files created or modified

- Added `backend/__init__.py`, `backend/__main__.py`, `backend/app.py`, `backend/runtime.py`, `backend/schemas.py`, `backend/drive.py`, `backend/analytics.py`, `backend/decisions.py`, `backend/engineering.py`, and `backend/requirements.txt`.
- Added `tests/test_backend.py`, `docs/fastapi_backend.md`, and `docs/phase10b_verification.md`.
- Updated `decision_support/reports.py` and `decision_support/pdf.py` to share report assembly and rendering between the existing CLI and in-memory HTTP downloads.
- Phase 10B ended at backend implementation and verification. No commits or pushes were made.

