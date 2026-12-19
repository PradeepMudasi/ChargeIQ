# Phase 11C.2C · Final documentation and project delivery

## Delivery summary

The repository now has a root project README, a two-path setup guide, a documentation index, a timed demonstration guide, and eight production screenshots. The application source, analytical calculations, and existing cinematic files were preserved. The delivery was verified from an isolated extraction of commit `c32bbef` and from the existing workspace.

The tracked source can be installed and built independently. For the full data demonstration, a reviewer still needs an authorized snapshot handoff or the historical reproduction environment. No public bundle or release was created.

| Deliverable | Location |
| --- | --- |
| Portfolio README with Mermaid architecture and evidence | [Project README](../README.md) |
| Application setup, artifacts, and historical reproduction | [Setup guide](setup.md) |
| Technical navigation and evidence index | [Documentation index](README.md) |
| Three-minute and extended demo scripts | [Demonstration guide](demo_guide.md) |
| Eight 1440 × 900 production captures | [Screenshot inventory](assets/screenshots/README.md) |
| Frontend startup and optional local-only settings | [Frontend README](../frontend/README.md) · [Frontend environment example](../frontend/.env.example) |

## Verified project statistics

| Item | Result | Verification |
| --- | ---: | --- |
| Raw CSV records | 259,415 | Preprocessing and original ingestion reports. The local source hash matched the recorded SHA-256. |
| Retained sessions | 259,411 | Preprocessing, live overview, and live reconciliation |
| Delivered energy | 2,216,493.714656 kWh | Fixed-point value in the local overview and reconciliation |
| Devices, observed device-port pairs, geographical sites | 83 / 139 / 13 | Overview and published site evidence |
| Historical peak occupied ports | 45 | Live reconciliation |
| Year/month partitions | 114 | Counted the calendar partitions recorded in the preprocessing read-back |
| Analytical datasets | 20 | Verified manifest entries and active payload hashes, and checked FastAPI readiness |
| Versioned API surface | 37 operations across 36 paths | Counted HTTP methods on `/api/v1/` paths in the running application's OpenAPI. Static documentation and unversioned routes were excluded. |
| Functional frontend workspaces | 17 | Route inventory, Phase 11C.2A integration and Phase 11C.2B browser matrix |
| Full regression results | 215 Python / 82 frontend | Reused the latest verified suites because application source was unchanged. |

The full-input medians matched the Benchmark API and the published benchmark report. They were **27.768 s Hadoop Streaming**, **45.416 s Hive on MapReduce**, **12.219 s Spark RDD**, and **11.861 s Spark DataFrame**. The first two medians were **2.34×** and **3.83×** the latter for the tested Windows workload. The original run recorded 36 measured trials and four warm-ups.

The live model-evaluation endpoint matched the published held-out MAEs. Energy was **113.391 kWh** for ridge regression and **130.913 kWh** for weekly seasonal naive. Sessions were **16.934** for the selected Random Forest and **11.164** for weekly seasonal naive. The seven-day mean was **9.772 sessions** on the same test dates. The cutoff API returned **303.507 kWh** and **29.141 sessions** when rounded to three decimals for January 1, 2021. [Engine benchmark methodology](benchmark_methodology.md) · [Forecast scorecard](forecasting_pipeline.md) · [Integration suite](phase11c2a_verification.md) · [Frontend suite](phase11c2b_verification.md)

## Fresh-checkout and artifact verification

1. Extracted the 238 tracked source files with `git archive` into an ignored working directory. The isolated source had no provider `.env`, input CSV, generated reports or manifest.
2. Created a new Python 3.10 environment, installed the pinned backend dependencies from existing local wheels, and ran `pip check` successfully. Installed 114 frontend packages using `npm ci --offline` and the existing package cache. The isolated and working-tree production builds both passed TypeScript and Vite. The existing large-chunk warning remains.
3. In the bare extraction, `python -B -m serving status --verify` returned `missing_snapshot`. With only the authorized local manifest and active generation copied in, the command verified all 20 datasets. The bundle totals **5,578,187 bytes**. It contains no raw CSV, upstream model bundle, or provider credentials.
4. Started the isolated FastAPI process on port 8002, with providers disabled. Readiness and the core Overview and Engineering provenance routes returned HTTP 200. Spark optimization and cross-publication reconciliation each returned 503 until their nine supporting reports were installed. Both then returned HTTP 200. These reports add **335,781 bytes** in the tested publication.
5. Started the isolated production preview on port 4184 with an explicit API origin and the same-origin offline style override. The preview demonstrated the complete local handoff from a fresh source extraction. The standard same-origin proxy on port 4173 was also exercised against the existing backend on port 8000.

The two verified local handoff sizes are **5,578,187 bytes** for core analytics and **5,913,968 bytes** including the full Engineering evidence. Each has a distinct file inventory in the setup guide. Historical reproduction instructions were traced to the checked-in entry points and the prior successful processing reports. Provisioning a new Hadoop/Hive installation, downloading a new data copy, and executing the full historical regeneration procedure were outside this delivery.

## Final demonstration and artifacts

Chrome exercised Home, Station Explorer's offline atlas and 82 geographically eligible results, the recorded itinerary, the real vehicle estimate, historical network totals, both forecast results, the infrastructure candidate atlas, custom rankings, scenario settings, actual PDF and CSV downloads, Architecture provenance, and the full-dataset benchmark. The final isolated run recorded **24 successful local API responses**, zero unexpected API responses, and zero page errors. It attempted no external provider or basemap calls. The same-origin local-only build also completed that walkthrough. With all API requests blocked, a separate browser check still opened Home and the recorded trip without a planning request. A preliminary run against the default profile blocked three off-origin street-style attempts before transmission. The screenshot set was recaptured using the isolated local-only build.

The eight WebPs total **722,984 bytes**. Captures use consistent dimensions, loaded workspace states, and authorized local data. The archive view shows public-site labels and abbreviated device keys. Raw user field values, credentials, browser controls, machine paths and source records were excluded. Temporary browser output, test logs and dependencies remain under ignored paths. The portfolio images and their documentation are intentional additions under `docs/assets/screenshots/`.

## Repository, security and documentation audit

- All 238 baseline tracked paths were present. The tracked-text scan found zero candidates for private keys, common access token patterns, embedded URL credentials, or provider-key assignments. This is a current-tree pattern scan. Git history and the ignored key file contents were outside the scan. The tracked environment examples contain placeholder values or public configuration only.
- The root Git rules ignore `.env`, environment overrides, data inputs, virtual environments and generated publications. The frontend rules ignore builds, modules, traces, and verification outputs. The proposed documentation shots and frontend environment example are eligible for Git tracking. The delivered working tree contains no staged changes.
- No user-specific absolute path was required for application startup. Historical documentation cites external Hadoop and Hive installation paths for provenance. Pipeline scripts resolve the project and use environment variables for installed tools. Vite's default proxy uses loopback port 8000 and supports an explicit alternate API origin.
- The prior frontend README called Calculator a placeholder and linked a browser route as a repository file. The new guide reflects the actual workspace and removes that broken relative link. **Site Geography** remains the known development placeholder and is excluded from the 17-workspace count. Other historical reports remain available as evidence.
- The link audit resolved 147 repository references and found 113 references to ignored evidence available in the authorized workspace. It found zero unresolved relative file references or checked Markdown anchors in that workspace. The screenshot set was also visually inspected. The documentation index identifies the ignored references as local evidence, which a bare clone does not include.
- The tracked cinematic bundle includes the approved homepage MP4, delivery WebPs and four large source PNGs. All 276 protected files matched the prior phase's SHA-256 inventory. This phase added no demonstration video, runtime media, raw archive, third-party dataset, or dependency upgrade.

The municipal dataset page identifies the full CSV, and the upstream World Atlas repository documents the origin of the offline atlas. These sources were consulted as public documentation. No raw records were downloaded in this phase. The repository does not contain a project-wide license or a complete rights record for the cinematic artwork. [City dataset source](https://data.paloalto.gov/datasets/194693/electric-vehicle-charging-station-usage-july-2011-dec-2020/) · [World Atlas and its license](https://github.com/topojson/world-atlas)

## External request accounting

| Traffic | Result |
| --- | --- |
| Live AFDC/NLR and OpenRouteService | 0 |
| Live external geocoding | 0 |
| Live external basemap requests | 0 |
| Browser attempts to street-style host | 3 blocked by the preliminary browser harness. Zero attempts in the final local-only demo profile. |
| Dependency acquisition | Isolated installation used the existing offline npm cache and Python wheelhouse. |

Both demonstration backends reported disabled providers. Browser captures, figures, machine-readable request ledgers, dependency logs, and the clean extraction are in the local ignored `frontend/verification/phase11c2c/` folder.

## Limits and owner decisions

- Deliver the analytical handoff privately only after the owner checks recipient rights, source-derived facility metadata and the nine optional sidecars. Obtain explicit approval before any public snapshot release, project license choice, or public redistribution of cinematic artwork and screenshots based on it. No external publication was requested or performed.
- Palo Alto observations cover 2011–2020. The held-out evaluation and January 2021 cutoff are historical. Registry listing status and observed occupancy provide neither live availability nor a live waiting-time estimate.
- Infrastructure rankings are exploratory and economics and emissions depend on the assumptions supplied. The benchmark represents the tested local environment. No physical-device playback or full accessibility conformance verification was added in this phase.
- The published forecast evidence was verified from the local snapshot. The final integration audit could not independently hash the upstream serialized Spark model files on HDFS.

## Exact file changes

| Change | Paths |
| --- | --- |
| Added project and solution guides | `README.md`, `docs/README.md`, `docs/setup.md`, `docs/demo_guide.md`, `docs/phase11c2c_verification.md` |
| Added frontend example | `frontend/.env.example` |
| Added screenshot notes | `docs/assets/screenshots/README.md` |
| Added eight screenshot assets | `docs/assets/screenshots/homepage.webp`, `docs/assets/screenshots/station-explorer.webp`, `docs/assets/screenshots/trip-planner.webp`, `docs/assets/screenshots/network-overview.webp`, `docs/assets/screenshots/forecasting.webp`, `docs/assets/screenshots/infrastructure.webp`, `docs/assets/screenshots/system-architecture.webp`, `docs/assets/screenshots/benchmarks.webp` |
| Updated | `frontend/README.md` |
| Removed | None |

No commits, pushes, releases, or deployments were performed.
