# Phase 11B.3 Engineering Workspaces

The Engineering section contains three interactive views. Each uses the existing typed API client, archive query cache, analytical chart and table components, and reduced-motion support. The historical run and verification evidence is separate from live archive responses.

| Workspace | Functionality | Live endpoints relative to `/api/v1` |
| --- | --- | --- |
| System architecture | Selectable historical and transportation diagrams, independent analytics branches, directional inputs and outputs, validation edges, formats, versions, and publication counts | `/engineering/provenance`, `/ready` |
| Benchmarks | Dataset-size and engine controls, median wall time, median records per second, reference speedups, individual trial inspection, Spark experiments, and historical HTTP workload and concurrency selection | `/engineering/benchmarks/summary`, `/engineering/benchmarks/trials`, `/engineering/spark/optimization` |
| Data and models | Interactive data lifecycle, quality flags, cross-engine reconciliation, ML training and evaluation timeline, origin-availability example, and searchable snapshot datasets and checksums | `/engineering/data-quality`, `/engineering/reconciliation`, `/engineering/ml-evaluation`, `/engineering/provenance`, `/intelligence/overview`, `/intelligence/forecasts/cutoff` |

The architecture separates the single-node, pseudo-distributed Hadoop and local Spark development runs from the DuckDB and FastAPI serving runtime. Hadoop Streaming, Hive MapReduce, and Spark independently process the cleaned publications. Phase 8 uses the reconciled Spark daily targets and completion-gated session history. Phase 9A uses the cleaned facts and restricted raw station metadata. Transportation diagrams distinguish historical matching from provider-dependent routing and station discovery. [Processing contract](processed_data_dictionary.md) · [Forecasting](forecasting_pipeline.md) · [Historical analytics](advanced_analytics.md) · [Serving architecture](analytical_serving.md) · [Transportation](transport_integration.md)

## Numerical reconciliation

The 40 served benchmark trials matched the existing CSV. The verified inventory contains 36 measured trials and four warm-ups. The twelve published median wall times below are in seconds.

| Records | Hadoop Streaming | Hive MapReduce | Spark RDD | Spark DataFrame |
| ---: | ---: | ---: | ---: | ---: |
| 50,000 | 27.042 | 45.106 | 12.151 | 11.925 |
| 100,000 | 26.713 | 45.131 | 12.194 | 11.782 |
| 259,411 | 27.768 | 45.416 | 12.219 | 11.861 |

With the full-size Spark DataFrame run as the reference, the elapsed-time ratios were **2.34×** versus Hadoop Streaming and **3.83×** versus Hive MapReduce. These measurements describe the same end-to-end station aggregation workload on a single machine. The wall timer includes client startup, execution, output materialization, and the coordinator’s validated read-back. [Benchmark methodology](benchmark_methodology.md)

Spark measurements reproduced **445.468 ms CSV vs. 316.247 ms Parquet**, **307.516 ms uncached vs. 121.640 ms cached**, and **571.440 ms one-time cache materialization**. The December 2020 partition predicate selected one of 114 source partition files and took **87.841 ms median**, versus **339.606 ms** for the expression predicate. These are reused-session experiments. The HTTP lab separately shows historical loopback results. In the 20-client Overview burst, busy responses fell from **80% to 0%** while successful p95 rose from **28.23 ms to 84.25 ms** under bounded admission. [Spark optimization](spark_analytics.md) · [HTTP performance](phase10c2_performance.md)

| Data evidence | Verified value |
| --- | ---: |
| Original CSV records | 259,415 |
| Exact duplicates removed | 4 |
| Retained sessions | 259,411 |
| Rejected sessions | 0 |
| Retained delivered energy | 2,216,493.714656 kWh |
| Historical device records | 83 |
| Observed device-port pairs | 139 |
| Historical geographical sites | 13 |
| Year/month partitions | 114 |
| Serving datasets | 20 |
| Serving payload bytes | 5,564,710 |
| Phase 10A manifest bytes | 13,477 |
| Published size including the manifest | 5,578,187 bytes |

The zero rejection count coexists with 236,588 retained rows carrying quality flags, including 2,498 with flags beyond event-ID reuse. The duplicate and quality figures come from the preprocessing report and live serving reconciliation. The manifest-inclusive total uses the recorded Phase 10A manifest size only when the active content ID matches that verified generation. [Preprocessing report](../outputs/preprocessing_report.txt) · [Serving verification](../outputs/phase10a_verification_report.md)

The corrected Phase 8 example shows 232.641 kWh visible at the January 1, 2021 origin versus 315.425 kWh in the finalized December 31 label. Three sessions were still open. For sessions, Random Forest’s 11.880 validation MAE beat the seasonal baseline’s 16.110. On the held-out year those MAEs were 16.934 and 11.164 respectively. Reported completions and transaction times act as availability proxies because the dataset has no independently verified ingestion timestamps. [Phase 8 methods and audit](forecasting_pipeline.md)

## Evidence and limits

- Benchmarks describe this published workload on one machine. Spark actions within a reused session, DuckDB service times, and loopback HTTP bursts keep separate measurement boundaries.
- The workspaces use static evidence only for fields absent from the serving API. These include Phase 4 timestamp and issue counts, Phase 8 leakage audit examples, the manifest byte count, measured serving and admission results, and explicitly labeled historical test milestones.
- The mobile architecture presents stages and selectable direct connections at readable sizes. The desktop schematic displays directional links and highlights the selected component’s connections.
- Engineering reads the validated local API. No Hadoop, Hive, or Spark jobs, model refits, new benchmark runs, external geocoding, or live AFDC, NLR, or ORS requests were needed.

## Changed files and verification

- `frontend/src/workspaces/engineering/` contains the three views, Engineering shell and styles, typed queries, and allowlisted historical evidence.
- `frontend/src/App.tsx` and `frontend/src/routes.ts` activate the Engineering workspaces. `frontend/tests/engineering.spec.ts` verifies them against the live archive and captures the visual evidence. The cinematic route regression checks that the scene is removed in Engineering and map workspaces and restored on return home.
- Backend code and validated publications were unchanged. No Python regression run was required.

The frontend suite passed all 70 tests across two runs. The full suite passed 67 tests, including eight new Engineering tests and the Drive and Intelligence regressions. The three opt-in prior-phase recording tests passed separately, and their previously generated recordings were restored and checksum-verified.

TypeScript and the Vite production build passed. The lazy Architecture, Benchmarks, and Data and models JavaScript chunks measured 14.92, 16.15, and 18.76 kB minified. Vite retained the large-chunk warning for the existing 1,105.18 kB minified MapLibre bundle. Six desktop and mobile screenshots and the Engineering interaction recording were captured.

## Reproducing the frontend run

With providers-disabled FastAPI running on port 8000, run the following from `frontend`.

```powershell
npm.cmd run build
$env:CHARGEIQ_TEST_LIVE_INTELLIGENCE = '1'
$env:CHARGEIQ_CAPTURE_ENGINEERING = '1'
npm.cmd test -- --workers=2
```

The six desktop and mobile captures and the interaction recording are in [frontend/verification/phase11b3](../frontend/verification/phase11b3).
