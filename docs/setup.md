# Setup and historical reproduction

Use **Path A** for the application demonstration. Use **Path B** to reproduce the historical data processing that produced the local serving snapshot. The application runtime and the processing environment have different prerequisites.

## Path A · Application demonstration on Windows

### Runtime files

| Item | Fresh clone | Role |
| --- | --- | --- |
| Python, frontend source, dependency specifications, sample study, tests, and cinematic files | Tracked | Build the application and run the supplied offline itinerary. The browser build is generated locally. |
| `outputs/serving/manifest.json` and `outputs/serving/snapshots/<generation>/` | Ignored, generated | Required for the historical archive, analytics, provenance, rankings, simulation, and report downloads. Transfer only the manifest and its one active generation from an approved source, or export them with Path B. |
| Nine `outputs/` engineering inputs listed below | Ignored, generated | Required for the separate Spark experiment and cross-publication reconciliation panels. |
| `frontend/dist/`, `frontend/node_modules/`, Python environments, and downloaded packages | Ignored or external | Build or install using the pinned requirements and npm lockfile. |
| Raw session CSV, private HDFS data and models, provider credentials | External, ignored, or outside Git | The demonstration does not require these files. Keep them out of the delivery bundle. |

The validated generation is `cee5505392db786152e944aeb7297d0796c50cf9255904bdf0fbbe1d3de998c2`. Its 20 payloads and manifest total **5,578,187 bytes**. Keep the generation directory name intact and preserve the relative paths in the manifest. An approved transfer needs the original byte contents for validation. Do not copy old generations or the complete `outputs/` folder.

The smallest useful handoff is the manifest and active generation. The optional nine-file sidecar is **335,781 bytes** for this publication.

| Local Engineering feature | Additional files under `outputs/` |
| --- | --- |
| Spark format, caching and partition experiments | `spark_analytics_report.json` |
| Cross-publication reconciliation | `hive_report.json`, `mapreduce_report.json`, `advanced_analytics_report.json`, `forecasting_report.json`, `forecast_model_comparison.csv`, `benchmark_results.csv`, `benchmark_report.json`, `preprocessing_report.json` |

No downloadable snapshot is included. An owner-approved private handoff is the demonstrated way to use the existing generation without reproducing the pipeline. Review the package before sharing it beyond its approved audience. It contains aggregate evidence and source-derived station and site descriptors. All nine sidecars are optional for the core demonstration. FastAPI reports missing source inputs in readiness and the affected Engineering endpoints return an error until the reports are available. [Serving contract](analytical_serving.md) · [Engineering inputs](fastapi_backend.md#engineering-inputs-and-verification)

### Install, verify and start

Use Python **3.10.11**, Node.js **24** (verified with 24.16.0 and npm 11.13.0), and Windows PowerShell. Use Chrome for the existing Playwright suite. From the repository root in the backend terminal:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -B -m serving status --verify
$env:CHARGEIQ_ENABLE_PROVIDERS = '0'
.\.venv\Scripts\python.exe -m backend --host 127.0.0.1 --port 8000
```

The snapshot check should list 20 verified datasets for the published generation. A bare clone reports `missing_snapshot`. The backend can still start for process health and snapshot-independent vehicle operations. To install offline, supply the Python wheelhouse matching Windows and Python 3.10 and use `pip install --no-index --find-links <wheelhouse> -r backend/requirements.txt`. For npm, warm an authorized cache for the locked dependency set in advance, then use `npm.cmd ci --offline --cache <cache-directory> --no-audit --no-fund`. The verified isolated setup used existing local caches for both installs.

In the frontend terminal, start at the repository root:

```powershell
Set-Location frontend
npm.cmd ci
Remove-Item Env:VITE_API_BASE_URL -ErrorAction SilentlyContinue
$env:VITE_MAP_STYLE_URL = '/__chargeiq_offline__.json'
npm.cmd run build
npm.cmd run preview
```

Open `http://127.0.0.1:4173`. The intentionally unavailable same-origin style URL directs the map hook to the bundled Natural Earth atlas, including on reload. It requires no external tiles and has no street detail. The default Vite proxy uses loopback port 8000, so no CORS setting is needed for these commands. For an isolated backend on a different port, set `VITE_API_BASE_URL` before building and allow the exact preview origin via `CHARGEIQ_CORS_ORIGINS` before starting the backend. The final delivery exercised this variant on ports 4184 and 8002. [Frontend configuration](../frontend/README.md) · [Demo guide](demo_guide.md)

```powershell
$api = 'http://127.0.0.1:8000/api/v1'
Invoke-RestMethod "$api/health"
Invoke-RestMethod "$api/ready"
Invoke-RestMethod "$api/intelligence/overview"
```

Readiness should show `status: ready`, the expected content ID, and `enabled: false` for both providers. You can view local OpenAPI at `http://127.0.0.1:8000/openapi.json` and the bundled Swagger UI at `http://127.0.0.1:8000/docs`. If an old frontend override persists, inspect your own ignored frontend environment files for `VITE_API_BASE_URL` and rebuild after removing the override. The default Vite proxy supports both development and production preview.

### Configuration boundary

| Setting | Default or use |
| --- | --- |
| `CHARGEIQ_SNAPSHOT_ROOT` | Defaults to `outputs/serving`. Override for a local snapshot installed elsewhere. |
| `CHARGEIQ_REPORTS_ROOT` | Defaults to `outputs`. Override for a separate directory holding the local sidecars. When overriding the snapshot root, set the reports root separately if needed. |
| `CHARGEIQ_ENABLE_PROVIDERS` | Unset or `0` leaves provider clients disabled. The backend only enables provider operations when set to `1` or `true` and the corresponding keys are configured. |
| `CHARGEIQ_CORS_ORIGINS` | Comma-separated explicit origins for a cross-origin browser setup. The same-origin Vite proxy works with the default empty setting. |
| `NLR_API_KEY`, `ORS_API_KEY` | Blank in root [configuration example](../.env.example). The server reads these from the process environment or the ignored root `.env`. Leave them unset for the offline demonstration. |
| `VITE_API_BASE_URL`, `VITE_MAP_STYLE_URL` | Public build-time frontend settings. The optional [frontend example](../frontend/.env.example) records the local choices. |

Use the archived station view, vehicle calculator, and recorded itinerary for the demo. The recorded itinerary opens without a provider call and uses a schematic because road and station geometry were omitted from the retained evidence. With providers disabled, explicit external registry searches, geocoding, and new route submissions report the disabled state. [API contract](frontend_api.md) · [Offline itinerary evidence](charging_stop_planning.md)

## Path B · Full historical pipeline

These are the repository's Windows execution entry points and the parameters recorded for the validated run. They were inspected for this delivery. This phase did not start the data-processing services, regenerate the dataset, repeat engine benchmarks, or refit models. Linux, macOS, and a fresh cluster installation are outside the verified setup.

### Source acquisition and privacy

1. Obtain the full **ChargePoint Data CY20Q4.csv** from the City of Palo Alto's **Electric Vehicle Charging Station Usage (July 2011–Dec 2020)** dataset. The city page distinguishes the full attached CSV from the portal export capped at 10,000 records. If the attachment is unavailable, use an approved original copy and check it against the published hash before running. The delivery audit did not download a new copy. [City data source and instructions](https://data.paloalto.gov/datasets/194693/electric-vehicle-charging-station-usage-july-2011-dec-2020/)
2. Save it as `data/raw/EVChargingStationUsage.csv`. The verified input is **85,445,823 bytes** and **259,415 records**, with SHA-256 `e65f5f5d3861cdd6bf3da2de97aabe590d7708e001db1532202eec52081ba82c`. Check it with `Get-FileHash -Algorithm SHA256 data/raw/EVChargingStationUsage.csv`. If a later download differs, establish its provenance before treating it as equivalent.
3. Run with the account that owns the private `/chargeiq` HDFS namespace. Raw records can include driver- and device-level identifiers. The ingestion script checks filesystem permissions and verifies the uploaded file. The raw CSV, archives, private HDFS records, models and logs stay out of Git. [Processed fields](processed_data_dictionary.md) · [Advanced data dictionary](advanced_data_dictionary.md)

### Historical environment

| Component | Verified setup |
| --- | --- |
| Host and language | Single Windows host, PowerShell, Python 3.10.11, Java 8. Set `JAVA_HOME`, `HADOOP_HOME`, `HADOOP_CONF_DIR`, `SPARK_HOME` and `HIVE_HOME` to your installations. Add Hadoop and Spark launchers to `PATH` and configure PySpark to use your Python interpreter. |
| HDFS | Hadoop 3.3.6 pseudo-distributed with `fs.defaultFS=hdfs://localhost:19000`, one NameNode, one DataNode, replication 1, and owner-only permissions on the project namespace. Configure writable local NameNode and DataNode directories outside the repository. The installed launchers are `start-dfs.cmd` and `start-yarn.cmd` under `%HADOOP_HOME%\sbin`. Use an already provisioned namespace. |
| YARN | One ResourceManager and one NodeManager, `mapreduce.framework.name=yarn`, and `mapreduce_shuffle` auxiliary service. The tested node exposed 4,096 MiB and four vcores. The scheduler's allocation range was 256–4,096 MiB. |
| Hive | Hive 4.0.1 on MapReduce with the configured embedded Derby metastore and a reachable HDFS warehouse at `/user/hive/warehouse`. Use a local writable Derby path and keep the metastore open in one Hive JVM at a time. The runner locates the installed Hive and Hadoop libraries. |
| Spark | Spark 3.5.9, with the bundled Hadoop 3.3.4 client talking to HDFS 3.3.6. Several historical runners use `local[4]`, 3 GiB driver memory, and eight SQL shuffle partitions. Each runner sets its actual job options. |
| Publication | DuckDB 1.4.4 for local snapshot export. Install the pinned serving requirement into the Python environment used by Spark. FPDF is needed for optional PDF reports and the full web API. |

The Hadoop and Hive service configuration was external to Git. The table records the relevant values instead of supplying a cluster installer. On a provisioned instance, use the Windows Hadoop launchers and check `hdfs dfsadmin -safemode get`, `hdfs dfs -ls /`, and `yarn node -list` before running repository jobs. The ingestion script checks that safe mode is off and that at least one DataNode and running NodeManager are visible. [Hive runtime and configuration](hive_warehouse.md#external-table-and-runtime) · [Engine workload environment](benchmark_methodology.md#controls-and-timing)

### Run order and expected outputs

From the repository root in the configured PowerShell environment:

| Order | Existing entry point | Output or dependency |
| --- | --- | --- |
| 1. Source profile | `python -B ingestion/profile_dataset.py` | Writes `outputs/data_quality_report.json` and its text summary. Later validation consumes the local profiling report. |
| 2. Verified ingestion | `.\hadoop\scripts\ingest_data.ps1` | Uploads or verifies `/chargeiq/raw/EVChargingStationUsage.csv` and writes the HDFS ingestion report. |
| 3. Spark preprocessing | `spark-submit.cmd --master 'local[4]' --driver-memory 3g --conf spark.ui.enabled=false spark/preprocessing.py` | Publishes processed Parquet and compatible CSV to HDFS with a separate rejection path. Verifies 259,411 sessions and 114 year/month partitions for the reference input. |
| 4. Hadoop MapReduce analytics | `.\hadoop\scripts\run_mapreduce.ps1` | Publishes verified Streaming aggregates and `outputs/mapreduce_report.json`. |
| 5. Hive analytics | `.\hive\scripts\run_hive.ps1` | Registers the external Parquet table and partitions, compares shared outputs with MapReduce, and writes `outputs/hive_report.json`. |
| 6. Spark analytics | `.\spark\run_analytics.ps1` | Writes validated independent RDD, DataFrame, and SQL tables and the separate Spark optimization report. |
| 7. Forecasting | `.\forecasting\run_forecasting.ps1` | Fits the chronological availability-aware models and writes Phase 8 HDFS results and local forecast publications. |
| 8. Advanced history | `.\advanced\run_advanced.ps1` | Publishes station, occupancy, activity, network, anomaly, and geographical facts. |
| 9. Historical transportation export | `spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false advanced/export_transport_history.py` | Writes `outputs/transport_history.json` from the validated historical facts. No external provider request. |
| 10. Decision-support inputs | `spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false advanced/export_phase9c_inputs.py` | Writes `outputs/phase9c_inputs.json`. The CLI and web application use the tracked example study for hypothetical assumptions. |
| 11. Engine benchmark evidence | `.\benchmarks\run_benchmarks.ps1` | Produces `outputs/benchmark_results.csv` and `outputs/benchmark_report.json` if you lack the validated evidence. Reuse the matching original pair to preserve its published measurements. A fresh run records new timings and may produce a different snapshot content ID. |
| 12. Serving export | `spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false serving/export.py` | Validates the inputs and writes the DuckDB-readable local manifest and active generation. |

The sources are protected and export expects the existing publication contracts. Review each stage's output before continuing. The detailed stage guides record per-engine validation, published names, time semantics, and recovery behavior. [Pipeline and methods index](README.md)

After export, run `python -B -m serving status --verify`, `python -B -m serving query overview`, and `python -B -m serving reconcile` using the pinned DuckDB environment. A successful run with compatible results can have a different snapshot ID if any data or measurements were republished. Then follow Path A. [Serving export and validation](analytical_serving.md)
