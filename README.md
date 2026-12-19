# ChargeIQ

ChargeIQ turns a decade of Palo Alto electric-vehicle charging records into an explorable historical archive, a forecasting case study, and an infrastructure planning tool. A React frontend reads a validated local DuckDB snapshot through FastAPI. The offline demonstration includes an archived station explorer, vehicle estimates, and a recorded charging itinerary.

## Why it exists

A charging session contributes several kinds of evidence. Its start time describes demand, its connection interval describes occupancy, and its delivered kWh describes energy use. These measures answer different questions. ChargeIQ makes those differences visible, compares independent implementations of the same aggregation, and shows where the evidence ends when estimating future demand or expansion needs.

## What you can do

| Area | Workspaces |
| --- | --- |
| **ChargeIQ Drive** | Filter archived charging devices and inspect their observed activity in **Station Explorer**. Open the recorded San Francisco–San Jose journey in **Trip Planner**. Calculate range, reserve margin, recharge time, and cost under explicit assumptions in **Vehicle Calculator**. |
| **ChargeIQ Intelligence** | Explore demand, station comparisons, occupancy, network evolution, exceptions, and source-reported sustainability and fees. Compare forecasts with historical outcomes. Change candidate-ranking weights, run hypothetical infrastructure scenarios, and export a configured PDF or CSV. |
| **ChargeIQ Engineering** | Follow the independent engine paths and the external transport boundary in **System Architecture**. Compare verified benchmark trials and Spark experiments. Inspect preprocessing, forecast availability, data quality and snapshot provenance in **Data and Models**. |

![ChargeIQ homepage with the completed charging-station scene and section navigation](docs/assets/screenshots/homepage.webp)

## Architecture and data flow

The historical pipeline prepares and verifies the data. The application reads exported datasets from local disk. During normal application use, FastAPI opens the snapshot with DuckDB and serves it directly. Optional registry, geocoding, and routing calls sit on a separate path behind explicit actions.

```mermaid
flowchart LR
  subgraph historical["Historical processing · Windows and HDFS"]
    raw["City of Palo Alto charging CSV"] --> ingest["Verified HDFS ingestion"]
    ingest --> prep["Spark preprocessing"]
    prep --> parquet["Partitioned Parquet and compatible CSV"]
    parquet --> mr["Hadoop Streaming"]
    parquet --> hive["Hive on MapReduce"]
    parquet --> spark["Spark RDD, DataFrame and SQL"]
    mr --> checks["Cross-engine reconciliation"]
    hive --> checks
    spark --> checks
    spark --> forecasts["Historical Spark ML forecasts"]
    prep --> advanced["Occupancy, geography and historical profiles"]
    spark --> advanced
    advanced --> planning["Transport history and planning evidence"]
    checks --> export["Validated snapshot export"]
    forecasts --> export
    planning --> export
    hive --> export
    trials["Published engine trials"] --> export
  end
  subgraph local["Local application runtime"]
    snapshot["Versioned manifest and 20 dataset files"] --> db["DuckDB"]
    db --> api["FastAPI · /api/v1"]
    publications["Optional local Engineering reports"] --> api
    api --> ui["React and TypeScript frontend"]
  end
  subgraph providers["Optional transport providers · disabled by default"]
    nlr["AFDC / NLR registry"]
    ors["OpenRouteService routing and geocoding"]
  end
  export --> snapshot
  api -. explicit provider operations .-> nlr
  api -. explicit provider operations .-> ors
```

The processing stack uses Python, Hadoop HDFS and YARN, Hive, and PySpark with Spark ML. The local stack uses FastAPI, DuckDB, Pydantic, React, TypeScript, TanStack Query, Vite, MapLibre, Canvas charts, and GSAP.

## Dataset and selected findings

The archive covers **July 29, 2011 through December 31, 2020**, using the Pacific calendar. Preprocessing validates timestamps, retains quality flags, reconciles fixed-point energy, and publishes year/month partitions. The application distinguishes a device record, a device-port pair, and a geographical site.

| Measure | Verified result |
| --- | ---: |
| Raw CSV records | 259,415 |
| Retained charging sessions | 259,411 |
| Delivered energy | 2,216,493.714656 kWh |
| Historical charging devices | 83 |
| Observed device-port pairs | 139 |
| Historical geographical sites | 13 |
| Year/month partitions | 114 |
| Peak simultaneously occupied ports in the archive | 45 |
| Published serving datasets | 20 |

The pipeline removed four exact duplicate records. The archive averaged **1,199.15 kWh and 130.77 sessions per day in 2019**. Mean daily energy fell **54.97%** in 2020 and mean sessions fell **58.01%**. These are historical observations about this network. The energy grouped into an arrival period is the session's full delivered energy. Connected-port occupancy includes connected idle time. [Data dictionary](docs/processed_data_dictionary.md) · [Historical analytics](docs/advanced_analytics.md) · [Reconciliation](docs/phase11c2a_verification.md)

![Network Overview showing the historical session and energy totals with the annual charging chart](docs/assets/screenshots/network-overview.webp)

## Forecasting methodology and results

The daily forecasts use lagged demand, rolling statistics, and calendar features. Spark ML evaluated ridge regression, Random Forest, and Gradient-Boosted Trees alongside persistence, a weekly seasonal baseline, and a seven-day mean. The expanding validation folds scored 2018 and 2019, with each fold fitted on prior eligible labels. Pooled validation MAE selected the model and configuration. Parameters were then refit through 2019 and held fixed during rolling one-day-ahead testing in 2020.

An observation-availability rule keeps unfinished or unreleased historical session contributions out of a forecast's inputs. Completion and transaction times serve as availability proxies. Finalized labels are attached separately for evaluation. The 2020 demand shift is visible in the held-out results.

| 2020 held-out target | Validation-selected model | Model MAE | Weekly seasonal MAE |
| --- | --- | ---: | ---: |
| Delivered energy | Ridge regression | 113.391 kWh | 130.913 kWh |
| Session count | Random Forest | 16.934 sessions | 11.164 sessions |

The energy model reduced MAE by **13.38%**. The selected session model's MAE was **51.68% higher** than the weekly baseline. The seven-day mean achieved **9.772 sessions MAE** on the same held-out dates. Separate historical-cutoff refits estimated **303.507 kWh** and **29.141 sessions** for January 1, 2021. The archive contains no actual for that date. [Forecast design, leakage audit and full scorecard](docs/forecasting_pipeline.md)

![Forecasting workspace showing both held-out model outcomes and historical actuals versus predicted energy](docs/assets/screenshots/forecasting.webp)

## Engine benchmark

All four engines grouped identical inputs by device identifier and returned session counts and exact decimal kWh sums. The full dataset had **259,411** sessions. Timings include fresh client startup, execution, writing to HDFS, and successful read-back with exact validation. The run used a single Windows laptop with pseudo-distributed Hadoop and Hive on YARN, and Spark in `local[4]`. The full sweep covered three data sizes, 36 measured trials, and four warm-ups. The table reports medians of the three full-dataset trials per engine.

| Engine | Full-dataset median |
| --- | ---: |
| Hadoop MapReduce, via Streaming | 27.768 s |
| Hive on MapReduce | 45.416 s |
| Spark RDD | 12.219 s |
| Spark DataFrame | 11.861 s |

For this workload, the Hadoop and Hive medians were approximately **2.34×** and **3.83×** the DataFrame median. Clock boundaries, fixed overhead, and warm system caches matter when interpreting these local results. Production multi-node throughput was outside the experiment. [Benchmark protocol and full results](docs/benchmark_methodology.md)

![Benchmarks workspace showing the comparison chart and full-dataset engine medians](docs/assets/screenshots/benchmarks.webp)

## Run the application

**A fresh clone has the code, cinematic assets, fixtures, and recorded trip.** The 20-dataset analytical snapshot and additional Engineering reports are excluded from Git. Obtain an owner-approved local copy of the required artifacts or recreate them using the historical pipeline. A standalone frontend can show the homepage and recorded trip while those artifacts are unavailable. [Artifact inventory and setup](docs/setup.md)

Use Windows PowerShell, Python 3.10, and Node.js 24. With an authorized snapshot placed under `outputs/serving/`, start the backend from the repository root.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
$env:CHARGEIQ_ENABLE_PROVIDERS = '0'
.\.venv\Scripts\python.exe -m backend --host 127.0.0.1 --port 8000
```

Start the production frontend in a second terminal from the repository root.

```powershell
Set-Location frontend
npm.cmd ci
$env:VITE_MAP_STYLE_URL = '/__chargeiq_offline__.json'
npm.cmd run build
npm.cmd run preview
```

Open `http://127.0.0.1:4173`. The local-only style URL triggers the bundled Natural Earth fallback without requesting an internet basemap. The Vite proxy forwards `/api/v1` to port 8000. Check `http://127.0.0.1:8000/api/v1/ready` for snapshot and provider status. The demonstration runtime needs no Hadoop, Hive, or Spark service. [Windows setup and pipeline reproduction](docs/setup.md) · [Demo walkthrough](docs/demo_guide.md)

## More application views

| View | Evidence |
| --- | --- |
| Station Explorer | [Archived devices and offline basemap](docs/assets/screenshots/station-explorer.webp) |
| Trip Planner | [Recorded one-stop itinerary](docs/assets/screenshots/trip-planner.webp) |
| Infrastructure Planning | [Candidate map and evidence panel](docs/assets/screenshots/infrastructure.webp) |
| System Architecture | [Interactive serving snapshot and connections](docs/assets/screenshots/system-architecture.webp) |

## Repository map

| Directory | Role |
| --- | --- |
| `ingestion/`, `hadoop/`, `hive/`, `spark/` | Source profiling, HDFS ingestion, preprocessing, rollups, and cross-engine validation |
| `forecasting/`, `advanced/` | Availability-aware forecasting, occupancy, site grouping, activity profiles, and historical exports |
| `decision_support/`, `benchmarks/` | Candidate ranking, scenario and report generation, workload comparison, and HTTP tests |
| `serving/`, `backend/` | Snapshot export, local DuckDB queries, and FastAPI routes |
| `transport/`, `frontend/` | Transportation services, React workspaces, cinematic assets, and browser regressions |
| `tests/`, `docs/` | Python tests, technical guides, and verification reports |

The final validation covers **17 functional workspaces**, **37 versioned API operations across 36 paths**, **215 passing Python tests**, and **82 passing frontend tests**. The final delivery reran TypeScript and the production build, verified the versioned OpenAPI count, and exercised the demonstration using an isolated checkout. [Documentation index](docs/README.md) · [Final delivery verification](docs/phase11c2c_verification.md)

## Scope and limitations

- The archive and forecasts describe the historical Palo Alto sample. External registry status describes a listing. Historical occupancy describes connected activity. Neither establishes current port availability or waiting time.
- Candidate rankings are exploratory. Capacity, costs, and emissions are hypothetical and depend on the supplied assumptions. The Site Geography route is a placeholder outside the 17 functional workspaces.
- The performance results describe a local test environment. Physical-device playback and full accessibility conformance remain unverified. The final integration audit verified the exported forecast evidence, while direct access to the upstream serialized HDFS model files was unavailable for independent hashing.

## Data sources and licensing

Charging records are attributed to the City of Palo Alto and the ChargePoint CSV named on the municipal data portal. The offline atlas uses World Atlas TopoJSON derived from Natural Earth. The optional transportation integrations use AFDC/NLR and OpenRouteService. [City of Palo Alto dataset](https://data.paloalto.gov/datasets/194693/electric-vehicle-charging-station-usage-july-2011-dec-2020/) · [World Atlas](https://github.com/topojson/world-atlas) · [Transportation sources and semantics](docs/transport_integration.md)

The repository has no project-level license file. Dependencies and third-party sources retain their own terms. Obtain owner approval for any public distribution of the analytical bundle or existing cinematic assets. Raw sessions and provider credentials are excluded from the repository.
