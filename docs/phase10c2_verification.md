# ChargeIQ final backend readiness

Phase 10C.2 verified the approved live route and added bounded waiting to the FastAPI worker pool. Frontend integration can proceed against the existing 37 operations. [Frontend API reference](frontend_api.md)

## Live provider verification

The December 17 run used the documented San Francisco to San Jose coordinates and compact EV assumptions of 50 kWh usable capacity, 170 Wh/km consumption, 32% starting charge and 10% reserve. It used one shared five-attempt budget, one HTTP attempt per operation, empty provider caches, ten-second socket timeouts and blocked redirects. All five attempts succeeded. There were no retries or geocoding requests. [Approved procedure](phase10c1_live_verification.md)

| Attempt | Provider and operation | Sanitized result |
| ---: | --- | --- |
| 1 | NLR station details | AFDC 397996 returned raw numeric longitude −122.138902 and latitude 37.445516. Both matched normalization. Historical matching returned a moderate-confidence match against the Pacific archive for 2011-07-29 through 2020-12-31. |
| 2 | ORS reference directions | 77,480.9 m, 3,308.4 s and 547 geometry positions. Direct travel fell 2.172 kWh short of the reserve. |
| 3 | NLR two-mile corridor | 2,891 matches, 100 returned and zero duplicate IDs. All 100 had coordinates. The existing proximity, access, status and equipment checks yielded 98 eligible records. The planner retained 20 candidates. |
| 4 | ORS directed matrix | 22 by 22, with zero null cells in either distance or duration. Origin to destination measured 77,480.95 m and 3,308.43 s. The reverse measured 77,626.10 m and 3,375.78 s. |
| 5 | ORS waypoint directions | Two ordered segments measured 1,593.9 m and 75,982.8 m. Durations were 228.3 s and 3,224.1 s. Segment sums matched the 77,576.7 m and 3,452.4 s summary. |

The planner found one modeled feasible stop at AFDC 236309. It reached the stop with 31.458% charge, departed with 35.834% and arrived at the destination at the 10% reserve. The model added 2.188 kWh to the battery in an estimated 141.2 seconds. Cost was unavailable. Corridor truncation, incomplete station metadata, the 20-candidate matrix cap and one validated finalist limit the conclusion to this itinerary. Actual charger availability, access, queues, delivered power and current price remain unverified.

## Concurrent requests

Four worker jobs still run at once. The app admits up to 16 waiting requests and gives each up to 750 ms to start. A full or expired wait produces the structured `503 server_busy` response. The 15-second worker response deadline includes queue time. A timed-out running job retains its slot until the worker exits. A cancelled waiter releases its place. The existing DuckDB connection remains serialized.

All 6,300 timed requests succeeded at 1, 5, 10 and 20 clients. At 20 synchronized clients, all six worker-backed workloads went from 65.6–80% busy responses to 0%. Warm overview median and p95 rose from 20.47 and 28.23 ms to 48.31 and 84.25 ms. Rankings rose from 83.93 and 132.30 ms to 175.24 and 285.24 ms. These latency figures include only successful requests in each phase. Peak working set was 105.53 MiB versus 105.29 MiB in Phase 10C.1.

[Full before and after measurements](phase10c2_performance.md) · [Windows startup](fastapi_backend.md)

## Automated verification and integrity

The backend-only run passed all 47 tests. The three added tests cover admission after release, immediate rejection when the queue is full, expiry without submission and cancellation while waiting. The existing timeout test verifies that a running operation retains its slot after the client receives 504.

The complete unittest suite passed all 213 tests in 228.631 seconds and exited with code 0. PySpark's previously diagnosed Windows gateway cleanup message appeared after the successful test summary.

All 263 local files under `data/`, `output/` and `outputs/` matched the captured and prior Phase 10C.1 SHA-256 hashes. The 299 protected HDFS files are covered by the Phase 10C.1 read-only verification. This phase made no HDFS functionality changes. [Phase 10C.1 audit](phase10c1_verification.md)

The frontend reference covers worker scheduling, busy responses and provider request handling. For interactive pages, start with two to four concurrent analytical reads per frontend instance, deduplicate reads and back off on busy responses. Keep live provider calls tied to user actions. The backend remains configured for local use, and synthetic burst measurements do not establish production capacity.
