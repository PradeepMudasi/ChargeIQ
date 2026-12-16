# ChargeIQ Phase 10A analytical serving

## Setup and startup

DuckDB 1.4.4 is the only serving dependency. Install the pinned wheel from a local wheel directory for offline setup. Then export once from the repository root in the existing Hadoop/Spark environment, as the owner of the private HDFS publications. Hive and the forecast models do not run during the export.

```powershell
python -m pip install --no-index --find-links <local-wheel-directory> -r serving/requirements.txt
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false serving/export.py
python -B -m serving status --verify
python -B -m serving query overview
```

In the verification workspace the approved DuckDB wheel was installed into `outputs/phase10a-checks/duckdb-deps`. Use `$env:PYTHONPATH = (Resolve-Path outputs/phase10a-checks/duckdb-deps).Path` in that workspace when using that installation. A virtual environment with DuckDB installed does not need this setting.

The runtime reads `outputs/serving/manifest.json` and its active local generation. Copy the manifest and that generation to an offline machine, along with the ChargeIQ Python code and installed DuckDB wheel. Use `--root` before the command to select another serving directory. Hadoop, Hive, Spark, the original reports, and internet access are unnecessary for the operational query commands. The `reconcile` command additionally uses the previous local reports, and `measure` uses optional `psutil` for process memory readings.

## CLI

```powershell
python -B -m serving query daily_demand --date-from 2019-10-01 --date-to 2019-10-31 --limit 31
python -B -m serving query stations --filter geo_eligible=true --sort total_energy_kwh --descending --limit 10
python -B -m serving query sites --bounds -122.19 37.41 -122.10 37.49
python -B -m serving query activity_profiles --filter scope=network --filter season=all --limit 24
python -B -m serving query forecast_metrics --filter evaluation=test
python -B -m serving query benchmark_summary --filter engine=hive
python -B -m serving rankings --limit 5
python -B -m serving simulate decision_support/example_study.json
python -B -m serving reconcile
python -B -m serving measure --cold-runs 5 --warm-runs 25
```

`query` accepts named equality filters with typed values, inclusive ISO date endpoints on date-indexed tables, and west/south/east/north bounds on location tables. Use `field=null` to filter nullable values. Sorting accepts known scalar fields. The declared dataset key breaks ties and nulls sort last. The response carries a page of at most 500 rows and a next offset when another permitted page exists. Offsets are limited to 100,000. Decimal outputs use JSON strings to preserve precision. No command accepts SQL or a user-supplied Parquet path.

`station-history <file>` reads a caller-supplied AFDC EV station object to match and return historical intelligence. This makes no provider request and labels the input as external registry data. `rankings --study <file>` uses the Phase 9C scoring configuration. `simulate <file>` uses its hypothetical scenario inputs.

## Datasets and reusable interfaces

| Application area | Dataset keys and intended use |
| --- | --- |
| ChargeIQ Drive | `transport_history` and `sites` serve historical location evidence. The transportation service uses the same catalog with caller-supplied cache or fixture clients. A local snapshot carries no live AFDC or route inventory. |
| Intelligence demand and geography | `overview`, `daily_demand`, `hourly_arrivals`, `stations`, and `sites` serve totals, arrivals, and archival infrastructure. |
| Intelligence activity | `occupancy_hourly`, `activity_profiles`, `station_monthly`, `network_evolution`, and `anomalies` expose the previously validated historical series. |
| Intelligence forecasts and sustainability | `forecast_predictions`, `forecast_cutoff`, `forecast_metrics`, `sustainability`, and `revenue` expose historical evaluation, model results, source-reported environmental estimates, and recorded fees. Revenue retains currency label and missing-fee coverage. |
| Infrastructure decisions | `decision_inputs` holds Phase 9C evidence and baselines. Rankings are exploratory historical assessments. Simulations are hypothetical. |
| Engineering | `benchmark_trials`, `benchmark_summary`, `data_quality`, and manifest provenance expose published workload measurements and quality counts. |

Use `serving.engine.AnalyticalService` as a Python context manager. Methods `query`, `status`, `rankings`, `simulate`, and `station_history` return structured data suitable for future handlers. `transportation(nlr, ors)` binds the existing transportation service to the local catalog and the supplied clients. The adapter does not construct network clients. An offline caller should supply fixture-backed or cache-only clients. Historical occupancy describes past verified connection intervals, including idle connected time. Registry operational status describes the listing lifecycle and offers no real-time availability.

## Publication and integrity

The exporter projects allowlisted columns from validated Spark, forecasting, and Phase 9A Parquet. It projects Hive sustainability and revenue, Phase 7 Hadoop/Hive/Spark benchmarks, and selected quality counts from existing validated local reports. There are no raw sessions, driver records, device-port identifiers, logs, job IDs, credentials, or trained model artifacts in the serving snapshot. Historical station IDs are opaque infrastructure identifiers needed to link aggregates.

DuckDB writes sorted Zstandard Parquet in a single writer, eliminating Spark per-run file metadata from serving checksums. A generation is content-addressed. The manifest records contract version, per-dataset schema, row count, source location, archive or date coverage, size, checksum and UTC export time. Identical exports reuse the same generation. New generations publish by atomically replacing the manifest. Existing readers keep their generation, and repeated snapshots of different content may retain older generations.

Runtime first access verifies file length, SHA-256, physical schema and row count. It checks file metadata again on reuse. `status` reports individual file checksum results, and `status --verify` also performs schema validation. Missing, corrupted and unsupported snapshots yield structured error codes. Use `--max-age-hours` to enforce an optional snapshot age limit. The archival observation dates do not impose an automatic age limit. Export again when validated sources are republished. DuckDB allows local reads only inside the selected generation and disables automatic extension installation and loading.

Measurement reports fresh-service and reused-service latency separately. A fresh service includes manifest and dataset validation. The operating-system file cache is not flushed. Working set and peak memory readings describe the measurement process, including Python and DuckDB. No service-level performance target is implied.
