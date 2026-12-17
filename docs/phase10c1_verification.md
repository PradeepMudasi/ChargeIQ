# ChargeIQ Phase 10C.1 offline audit

**210 tests passed, zero failures and zero skips.** The 37 versioned HTTP operations remain available across 36 paths. The audited baseline was `d03b80c`. All 20 serving datasets verified. Live AFDC/NLR and ORS request counts were both **zero**.

The main integration constraint is the four-worker limit. All single-client measurements succeeded. With 20 clients sending synchronized bursts, the six worker-backed workloads returned 503 on 65.6–80% of requests. The service deliberately rejects excess work. Clients should limit overlapping requests and handle `server_busy` separately from missing data. [Performance results](phase10c1_performance.md) · [Frontend contracts](frontend_api.md)

## Automated tests and workflow checks

| Scope | Passed | Elapsed |
| --- | ---: | ---: |
| Existing analytical, transport, decision-support and serving suites | 166 | Included in full run |
| Phase 10B API tests | 26 | Included in full run |
| Phase 10C.1 regression and integration tests | 18 | Included in full run |
| **Combined unittest discovery** | **210** | **232.360 s** |
| Separate clean-environment backend run, included above | 44 | 15.168 s |

The full run used Python 3.10.11 with the backend dependencies and the existing PySpark environment. Spark used `local[2]` and two default partitions for synthetic tests. The command `python -B -m unittest discover -s tests -p 'test_*.py' -v` exited with code 0. The clean run used `test_backend*.py`. Published-data integration tests ran in both.

- Drive's synthetic low-range trip selected stations 101 and 102. Its validated road legs measured 122, 112 and 121 km. Total modeled consumption was 60.35 kWh, with 25.35 kWh added to the battery. Every leg retained at least 10% reserve. The constrained run used one simulated NLR and three simulated ORS attempts. A repeat used only the cache. Text discovery, details, geocoding, corridor search and provider failures also ran through HTTP handlers.
- Intelligence's 3,444 distinct daily rows reconciled across pages to 259,411 sessions and 2,216,493.714656 kWh. One station's monthly sessions and energy summed to its directory record. The 13 historical sites accounted for 247,139 sessions and 2,117,013.781450 kWh. Both recommended forecasts for 2020-01-01 matched the Phase 8 CSV, and both actual values matched the daily observations. Forecast and occupancy responses retained their distinct data kinds.
- The historical network hour beginning 2019-10-01 at midnight Pacific had 1,020 occupied port-seconds, or 0.283333 average occupied ports. Concurrent occupancy, overview, provenance and reconciliation requests agreed on the serving generation. The existing reconciler verified 2,377,235,029 network port-seconds and a peak of 45 occupied ports.
- Phase 9C scenario output matched the validated study. A custom study changed utilization to 55%, added eight ports to 55 assumed existing ports, and returned 63 modeled ports. The observed 2019 baseline still reported 65 distinct ports. The JSON report matched the simulation and customized ranking responses. Tests covered utilization-constrained service, incremental operating-margin payback, PDF output, JSON assumptions and CSV formula escaping.
- Engineering verified all 40 benchmark trials, 12 summary groups, 24 forecast metric rows, two cutoff forecasts, five recorded revenue groups and published quality counts. Spark optimization results matched the recorded cache median and omitted raw execution plans and job identifiers.

## Security and resilience findings

| Check | Observed behavior and remediation |
| --- | --- |
| Numeric overflow | A 401-digit integer in a complete inline vehicle caused an unhandled overflow and HTTP 500. The domain adapter now converts overflow to a validation error with HTTP 422. |
| Malformed and ambiguous JSON | Duplicate fields silently selected the last value. The bounded body check now rejects duplicate names, nonstandard numeric constants, invalid encoding and excessive JSON nesting with a structured 422. Exact 64 KiB input passed. Chunked overflow and excessive request targets produced 413 and 414. |
| Snapshot integrity | Deep nesting could cause HTTP 500. The snapshot reader now reports corrupt JSON. Manifest checks also reject boolean versions and missing or malformed coverage metadata. Missing and incompatible snapshots return 503 while liveness and battery calculations remain usable. Missing and checksum-corrupted datasets were tested in temporary copies. |
| Query and path handling | SQL-like text remained a bound equality value. Invalid sort identifiers, unknown fields, invalid dates and bounds were rejected. Traversal attempts and arbitrary report or asset names failed. Report output stays in memory with fixed filenames. |
| CORS and privacy | Same-origin default, explicit origins, rejected lookalikes, rejected unauthorized headers, and response headers on oversized requests were checked. Credential markers stayed out of readiness and errors. Unexpected exceptions logged only the type. A Uvicorn smoke check found neither submitted query nor location markers in server output. |
| Provider protections | Disabled startup constructed no provider clients. Injected retries counted toward budgets, expired budgets stopped before the opener, and simulated timeouts returned 504. Malformed responses containing a test key returned sanitized 502 errors. Partial route and insufficient-evidence outcomes retain operation-specific detail. |
| Concurrent work | The existing serialized DuckDB connection passed concurrent reads. A stalled job returned 504 and retained its worker slot until completion. Saturation returned structured 503 and the health endpoint remained responsive. |

The audit covered local API contracts, fixtures and the supplied publications. The service has no authentication layer. CORS controls browser access, and per-operation provider budgets do not impose a user-wide quota. Retain the default loopback binding for this offline setup.

## Performance and offline reproduction

The Windows loopback benchmark issued 6,300 timed HTTP requests at 1, 5, 10 and 20 clients. Launch to health took 1,061.455 ms. First readiness took 162.072 ms. Single-client warm medians were 4.378 ms for overview, 18.139 ms for network occupancy and 14.710 ms for rankings. Server peak working set reached 105.29 MiB. All 3,372 non-200 responses were controlled busy rejections. The detailed table reports medians, p95, success and total throughput, error rates and sampled working sets. These results apply to the local burst workload. [Benchmark methodology and measurements](phase10c1_performance.md)

A clean virtual environment installed all 26 pinned backend packages from a wheelhouse using `--no-index`. Installed versions matched the pins and `pip check` passed. Building the legacy FPDF wheel required the isolated PEP 517 build path. The Windows instructions now include that step. The clean test environment cleared distributed-engine variables. A snapshot-only test blocked external socket connections, DNS and subprocess launches, with loopback reserved for Windows asyncio. Historical queries, rankings and all three downloads worked with an empty reports directory. Spark optimization and cross-publication reconciliation correctly reported unavailable inputs. [Windows setup](fastapi_backend.md)

The documented launch command served readiness, the schema and local Swagger assets over loopback. Swagger UI now uses three allowlisted files from pinned `swagger-ui-py` and disables remote schema validation. The former `/redoc` route redirects to `/docs`. Verification covered the generated HTML, asset responses, and schema through HTTP. Browser rendering was outside this check.

## Windows shutdown investigation

The full run reproduced `ERROR: Access denied` after unittest printed `OK`. A separate minimal local Spark process completed `SparkSession.stop()` and then invoked PySpark's registered interpreter-exit callback in `pyspark/java_gateway.py`. Instrumenting the callback's process launch showed the Windows gateway-tree cleanup command `taskkill` returning 1 with that message under the sandbox account. The same probe run as the workspace owner returned 0. The backend-only run completed cleanly. Spark tests also emitted Python socket resource warnings. Neither the test assertions nor backend startup failed. The sandbox cleanup restriction remains.

## Integrity, scope and next approval

The pre-run and post-run SHA-256 maps matched for all 263 files under `data/`, `output/` and `outputs/`. They also matched the Phase 10B baseline. The serving content ID remained `cee5505392db786152e944aeb7297d0796c50cf9255904bdf0fbbe1d3de998c2`. A separate read-only HDFS audit verified the nine earlier publications covering 261 files and the 38 Phase 9A files, whose aggregate fingerprint was `049fa16ec03cc17aa3251a83b10327415edd3fe8c82a636c94ee66030c5ce847`.

The proposed live procedure uses a shared ceiling of two NLR and three ORS attempts. It remains pending approval. Genuine registry coordinate fields, corridor sampling, waypoint segments and real-data feasibility remain unverified in this phase. [Five-attempt procedure](phase10c1_live_verification.md)

Updated `backend/app.py`, `backend/schemas.py`, `backend/requirements.txt`, `serving/snapshot.py` and `docs/fastapi_backend.md`. Added `tests/test_backend_audit.py`, `benchmarks/backend_http.py`, `docs/frontend_api.md`, `docs/phase10c1_performance.md`, `docs/phase10c1_live_verification.md` and this report. Work stopped at Phase 10C.1 without deployment, frontend implementation, model retraining, commits or pushes.
