# Phase 11C.2A — Final end-to-end integration audit

## Executive summary

All 17 functional workspaces were exercised in Chrome against the local FastAPI backend and the published 20-dataset snapshot. The audit confirmed the reference totals, benchmark measurements, and held-out forecasting errors. It corrected one Station Explorer defect where distinct archived devices shared an identical result label. The approved homepage navigation and cinematic transitions passed regression checks, and both System Architecture diagrams retained their animated dotted arrows.

The audit used the repository's Python 3.10 environment and the production frontend on port 4173. The existing providers-disabled API on port 8000 served browser traffic through Vite's local proxy. A fresh instance launched on port 8001 returned the same snapshot ID and reconciliation results. Live external requests totaled zero.

## Workspace results

| Workspace | Local integration result |
| --- | --- |
| Station Explorer | Loaded the 82 geographically eligible records from the 83-device directory. Checked text search, a genuine empty result, distinct IDs for duplicate names, and the selected device's exact profile request. The 4,895-session Rinconada Library device showed 49,160.7 kWh from a published 49,160.664140000000 kWh. The weekday/hour inspector matched the returned arrivals profile. Registry search returned the actual providers-disabled 503. Registry success, details, ambiguity, equipment filters, and basemap failure also ran with controlled fixtures. |
| Trip Planner | Loaded the local vehicle presets, rejected an invalid longitude before submission, and sent valid coordinates in longitude–latitude order. FastAPI returned the providers-disabled 503 and the UI displayed the corresponding error. With the browser offline, the recorded San Francisco–San Jose itinerary opened as a schematic with stop AFDC 236309, 77.6 km displayed from 77,576.7 m, a 32% start, a 10% destination reserve, and unknown cost. Controlled fixtures covered successful routes, infeasibility, partial data, cancellation, and multiple stops. [Recorded evidence](phase10c2_verification.md) |
| Vehicle Calculator | Real responses for the Compact EV showed 205.9 km above reserve, 37.5% arrival charge for 125 km, and an unknown charging price. At 300 km the UI showed a 16 kWh reserve shortfall and a $2.00 recharge estimate with the configured rate. The shortfall is a floating-point calculation and the recharge estimate uses the selected target charge. The Touring EV transferred its 78 kWh capacity to Trip Planner. |
| Network Overview | Overview, hourly totals, site count, and the detailed reconciliation agreed. The summary rounded energy to two decimals, and the provenance disclosure showed all six published fractional digits. The loading, network error, and retry test recovered to the real backend. |
| Demand Analytics | Daily, monthly, yearly, metric, device, and inclusive date-range controls worked. The full daily trend fetched seven pages at offsets 0 through 3,000 in increments of 500, ending with 3,444 distinct dates and 259,411 sessions. The chart inspector matched the final API bucket of 26 sessions on December 31, 2020. A future date range returned the empty state. |
| Station Analytics | The directory expanded from 12 to 24 records, comparison used stable device IDs and published duration profiles, and the selected record opened in Station Explorer. A nonmatching search produced the empty state. |
| Occupancy | The historical peak was 45 occupied ports. Seasonal and device selections, keyboard cell inspection, sparse coverage, and Pacific date windows behaved as expected. Archived occupancy includes connected idle time. |
| Forecasting | Both recommended-model MAEs matched the held-out results. Target and model selection, residual plots, separate validation and held-out tables, and the January 1, 2021 historical cutoff worked through the snapshot. The held-out session model underperformed its seasonal baseline, as shown in the workspace. |
| Network Evolution | The 2019 and 2020 comparisons and monthly filters returned the archived period series. Chart and table checks used the same selected period and units. |
| Anomaly Detection | Spike and drop selections and date filters returned historical observations with their earlier same-weekday reference. A deliberately failed read showed the error and recovered on retry. |
| Sustainability & Recorded Economics | Energy, source-estimated environmental savings, missing coverage, and fees by currency matched the publication. Currency groups remained separate. The legacy fees route opened the same workspace. |
| Infrastructure Planning | Candidate selection synchronized between the local map and table. Changing the weights reranked candidates through the backend. Ranking evidence and the applied weight cases agreed with the response, and retry recovered from a deliberately failed read. |
| Scenario Simulator | Input validation and duplicate-submit controls worked. The reference simulation and an edited study reconciled to backend estimates. Observed baseline evidence stayed distinct from modeled capacity, economics, and emissions. Separate checks covered negative margin and unavailable incremental payback. |
| Reports | The last applied ranking and submitted scenario assumptions carried into real PDF and CSV downloads. Verified the PDF signature and extracted text, CSV header and numeric fields, filenames, and the error state. In the customized study the report used 56 existing ports and the specified demand weight. |
| System Architecture | Keyboard selection exposed the independent engine paths and provenance. Provider flags came from local readiness. Selected dotted paths used the existing `en-flow` animation in both diagrams under normal motion and honored reduced motion. |
| Benchmarks | All 12 engine/size medians matched the publication. Engine filters, size, units, warm-ups, and trial inspection worked. Spark experiment results and historical HTTP admission measurements retained separate labels. Controlled loading, error, retry, and empty state checks passed. |
| Data and Models | The quality audit, reconciliation, forecast timeline and leakage example, physical schema, and searchable provenance were served from the verified snapshot and its published evidence. All 20 dataset entries appeared in the provenance view. |

Site Geography remains a placeholder outside the 17 functional workspaces. Its published site count is included in the Network Overview, and geographical data is exercised in the Station Explorer and Infrastructure Planning workspaces.

## Numerical reconciliation

| Reference | Authoritative value | Display verified |
| --- | --- | --- |
| Raw records | 259,415 | Data and Models displays 259,415. The preprocessing report and data-quality endpoint agree. |
| Retained sessions | 259,411 | Overview and Data and Models display 259,411. Reconciliation confirmed four exact duplicates removed and zero rejected sessions. |
| Delivered energy | `2216493.714656000000` kWh, a fixed-point decimal | Overview displays 2,216,493.71 kWh. The provenance disclosure and Data and Models show 2,216,493.714656 kWh. |
| Historical devices | 83 | Overview and Data and Models display 83. The map limits its archive results to the 82 geographically eligible devices. |
| Observed device-port pairs | 139 | Overview and Data and Models display 139. This is an archive-wide observation count. |
| Geographical sites | 13 | Overview and Data and Models display 13. The site table has 13 rows. |
| Historical peak occupied ports | 45 | Occupancy displays 45. The figure is a peak simultaneous observation. |
| Published snapshot | 20 datasets | Readiness and the provenance inventory show 20. |
| Benchmark trials | 36 measured plus 4 warm-ups | The Benchmarks counts distinguish both categories. The reconciliation accounted for all 40 published trials. |
| Full-dataset Spark DataFrame median | `11.860868100000062` s for 259,411 inputs | Benchmarks displays 11.861 s to three decimal places. |
| Held-out energy forecast MAE | `113.39076307002249` kWh, Ridge Linear Regression | Forecasting displays 113.391 kWh to three decimal places. |
| Held-out session forecast MAE | `16.933988334038954` sessions, Random Forest | Forecasting displays 16.934 sessions to three decimal places. |

The raw CSV count returned 259,415 records. A separate fixed-point sum over all 3,444 served daily groups yielded 259,411 sessions and 2,216,493.714656 kWh. Local reconciliation also matched 24 forecast metric rows, 4,392 held-out predictions across 366 days, both cutoff rows, five revenue groups, and 12 benchmark summary groups. Provenance distinguishes historical observations, modeled vehicle and forecast results, hypothetical infrastructure scenarios, source-estimated sustainability, and external registry listings. Recorded itinerary and fixture-driven displays retain their source and availability qualifications. [Serving publication and reconciliation](../outputs/phase10a_verification_report.md) · [Forecast evaluation methodology](forecasting_pipeline.md) · [Benchmark methodology](benchmark_methodology.md)

## Defect corrected

Station Explorer rendered two different devices named **PALO ALTO CA / RINCONADA LIB 1** with the same visible and accessible button label. The results now append the short device identifier for repeated names, using the same 12-character format as Station Analytics. The regression verifies both distinct result labels, selection of the intended ID, the exact API filter, and the resulting historical details. No architectural change was required.

## Validation

| Check | Outcome |
| --- | --- |
| Full Python suite | 215 passed, zero failures or skips. Used the existing local Spark environment with `local[2]` and two default partitions. PySpark emitted socket resource warnings and the known Windows gateway-cleanup access-denied message after unittest reported `OK`. The command exited with code 0. |
| Full frontend regression suite | 79 passed, including the four opt-in recording tests and three real-API Drive checks. |
| TypeScript and Vite production build | Passed. Vite reported the existing large-bundle warning for MapLibre and its related assets. |
| Independent browser integration probe | All 17 workspaces returned representative local HTTP 200 responses. Across the probe there were 35 successful local API responses and zero uncaught page errors. Verified both dotted-arrow animations, full Demand pagination, and Station Analytics' expandable directory. |

Logs, downloads, the browser request ledger, captures, and before/after SHA-256 inventories are in the [ignored audit folder](../frontend/verification/phase11c2a/). Existing capture tests also use the ignored `frontend/verification/` directory.

## External request accounting

| Provider or class | Live requests | Audit treatment |
| --- | ---: | --- |
| AFDC/NLR | 0 | Disabled in FastAPI. Real local search returned 503. Successful registry behavior used controlled fixtures and published historical evidence. |
| OpenRouteService | 0 | Disabled in FastAPI. Real local itinerary submission returned 503. Successful itinerary behavior used controlled fixtures and the saved Phase 10C.2 example. |
| External geocoding | 0 | Offline city suggestions and explicit coordinates were exercised with providers disabled. |
| External basemap | 0 | Browser interception blocked off-origin traffic or supplied controlled style and tile fixtures. The independent probe blocked two attempts to load the street style before transmission and made zero provider-route calls. |

The focused Drive suite submitted one registry search and one itinerary request to localhost. Both terminated at FastAPI's providers-disabled check. No credentials were included in logs or evidence.

## Data and artifact integrity

- SHA-256 inventories matched all 235 checked local files before and after validation. The inventory covered `data/` (5 files), `output/` (1), `outputs/` (207), `forecasting/` (9, excluding caches), and `frontend/public/` (13). It includes the raw archive, forecast comparison and predictions, historical reports, manifest, and active dataset payloads.
- FastAPI verified the hashes and contracts of all 20 datasets in snapshot `cee5505392db786152e944aeb7297d0796c50cf9255904bdf0fbbe1d3de998c2`. A separately started instance opened the same generation and returned identical reconciliation. A direct check matched all 20 active payloads and seven distinct local source checksums to the manifest, including the published forecast cutoff, metrics, and predictions.
- The published forecast report records reload verification of six held-out models and two cutoff models from the original run. This phase triggered no model training or historical regeneration. [Published forecasting report](../outputs/forecasting_report.json)

## Remaining limits

- This audit establishes local and fixture-based behavior. Current registry listings, current road routing, live geocoding, and street-tile delivery were outside the audit, under the zero-live-request constraint.
- The byte-level integrity of the upstream serialized Spark models remains unverified. The local HDFS service was stopped, and Windows denied direct access to the storage directories even outside the workspace sandbox.

## Exact tracked files modified

- `frontend/src/workspaces/stations/StationExplorer.tsx`
- `frontend/tests/local-drive-integration.spec.ts`
- `docs/phase11c2a_verification.md`

No commits or pushes were made.
