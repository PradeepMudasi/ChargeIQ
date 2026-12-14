# ChargeIQ Hadoop MapReduce pipeline

Phase 5 reads the eight UTF-8, headerless `part-*.csv` files beneath `hdfs:///chargeiq/processed/sessions_csv`. The positional schema comes from the [Phase 4 data dictionary](processed_data_dictionary.md) and is stored in [sessions_csv_schema.json](../hadoop/mapreduce/sessions_csv_schema.json). The runner checks the schema, byte size, and part count against the Phase 4 report. HDFS checksums verify the input parts before the jobs, after the jobs, and after reference validation.

## Jobs and output schema

All outputs are headerless UTF-8 TSV under `/chargeiq/analytics/mapreduce`. The columns below are listed in file order. Each directory has one sorted reducer part and a Hadoop `_SUCCESS` marker.

| Directory | Output columns in order |
| --- | --- |
| `station_energy` | `station_id`, `session_count`, `total_energy_kwh`, `average_session_energy_kwh` |
| `daily_demand` | `start_date`, `session_count`, `total_energy_kwh`, `average_session_energy_kwh` |
| `hourly_patterns` | `start_hour`, `session_arrivals`, `total_energy_kwh`, `average_session_energy_kwh` |
| `station_duration` | `station_id`, `session_count`, `valid_connection_count`, `connection_total_seconds`, `valid_charging_count`, `charging_total_seconds`, `valid_idle_count`, `idle_total_seconds`, `average_connection_seconds`, `average_charging_seconds`, `average_idle_seconds` |

Station keys are Phase 4's deterministic hashed asset identifiers. The output omits session keys, event IDs, asset codes, and driver identifiers. Date keys are Pacific dates in `YYYY-MM-DD` format. Hour keys are zero-padded Pacific local start-hour buckets from `00` through `23`, pooled across dates. Daily and hourly energy attribute the full session's delivered kWh to its start date or hour. Charging sessions may span other intervals, so the results describe energy associated with arrivals and supply no metered interval-load measurements.

For duration analytics, reported connection and charging times each contribute when their own value is a valid nonnegative duration, including zero. An invalid relationship between the two durations leaves their individual denominators intact. Idle contributes only when both durations are valid, charging does not exceed connection time, and the idle value equals their difference. Timestamp discrepancies stay in separate counters. An absent metric contributes zero to its sum and denominator, and an average is blank when its denominator is zero.

## Mapper, shuffle, combiner and reducer

The Python mapper reads a single physical UTF-8 line per record with the standard library CSV parser. It honors doubled quotes, commas inside quoted fields, and empty fields. It checks the verified field count and essential grouping values. It increments named Hadoop counters for malformed or skipped records and duration-quality conditions without emitting source rows or values to logs. The runner checks that input, map-output, and mapper counters reconcile before publishing.

Intermediate lines start with the group key followed by a tab. The remaining fields are nonnegative integers separated by tabs.

| Job | Intermediate fields after key |
| --- | --- |
| Station, daily, hourly | `session_count`, `energy_units` |
| Duration | `session_count`, `valid_connection_count`, `connection_seconds`, `valid_charging_count`, `charging_seconds`, `valid_idle_count`, `idle_seconds` |

One energy unit equals 10⁻¹² kWh, matching the Phase 4 decimal scale. Hadoop sorts and groups the keys and can invoke the combiner on mapper data. The combiner adds like fields and emits the same intermediate types. The reducer adds the grouped values in streaming order and calculates averages only from final totals. Totals reconcile exactly in fixed-point units. Averages use twelve decimal places with half-even rounding. The reports record actual combiner counters observed in YARN. [Hadoop Streaming 3.3.6](https://hadoop.apache.org/docs/r3.3.6/hadoop-streaming/HadoopStreaming.html)

The independent verifier streams the original analytical CSV from HDFS, derives dates and hours from the Pacific wall timestamp, and aggregates every group with standard-library Decimal arithmetic. It compares each Hadoop output key, count, sum, metric denominator, and rounded mean. Its in-memory state is proportional to the number of aggregate keys.

## Run and verify

From the repository root, run these commands in PowerShell. Use the account that owns the private ChargeIQ HDFS paths for the Hadoop run.

```powershell
python -B tests/test_mapreduce.py
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_preprocessing.py
.\hadoop\scripts\run_mapreduce.ps1
```

The runner discovers the Streaming JAR in `HADOOP_HOME/share/hadoop/tools/lib`. It checks Python 3.10 and a running YARN NodeManager, resolves a space-free executable path for Streaming, and passes Python task code through Hadoop's distributed cache. It launches Hadoop's `RunJar` entry point directly with Java and checks the process exit code, MapReduce completion line, YARN state, output parts, and `_SUCCESS`. The project run uses the existing Hadoop and YARN configuration. Windows PowerShell 5.1 preserves a top-level JSON array as one pipeline object, so the schema is read directly before making the positional comparison.

The optional `-PythonPath` and `-PreprocessingReport` parameters select the task interpreter and the Phase 4 report. The runner uses a private HDFS staging directory and a lock. It validates all four staged outputs before replacing the four named final directories. If publishing fails, it attempts to restore the previous outputs. A forced interruption or incomplete rollback can leave recovery data in the staging area. Consumers should wait for the successful run because HDFS publishes each directory with a separate rename.

The smoke test shipped a small Python program and fed `alpha, beta, alpha` as three input lines. It confirmed Python 3.10 in both task types and produced `alpha = 2` and `beta = 1`. YARN finished application `application_1797273083942_0001` and MapReduce job `job_1797273083942_0001` successfully with two launched map tasks and one reducer. YARN measured 19.851 seconds, and Hadoop reported three map input records and two reduce output records. The synthetic input and output were removed afterward.

The pipeline uses one DataNode and one NodeManager on a Windows laptop. Task execution is through YARN on that host. Timing includes local contention and YARN startup overhead. The CSV contract assumes one physical line per record, as verified by Phase 4. Hadoop simple authentication and the existing private ChargeIQ HDFS permissions govern access. The audit reports are written to `outputs/mapreduce_report.json` and `outputs/mapreduce_report.txt`.

## Initial full run

All four jobs finished with YARN state FINISHED and final state SUCCEEDED. The audit reports contain the latest run and the full counters.

| Job | YARN application | MapReduce job | Maps / reducers launched | YARN seconds | Map input records | Reduce output records | HDFS bytes |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| station_energy | application_1797273083942_0002 | job_1797273083942_0002 | 8 / 1 | 22.398 | 259,411 | 83 | 8,525 |
| daily_demand | application_1797273083942_0003 | job_1797273083942_0003 | 8 / 1 | 23.340 | 259,411 | 3,444 | 160,656 |
| hourly_patterns | application_1797273083942_0004 | job_1797273083942_0004 | 8 / 1 | 22.229 | 259,411 | 24 | 1,031 |
| station_duration | application_1797273083942_0005 | job_1797273083942_0005 | 8 / 1 | 23.874 | 259,411 | 83 | 13,270 |

All four jobs reconciled to 259,411 sessions. The three energy aggregations each totaled 2,216,493.714656 kWh with zero tolerance. The hourly keys covered 0 through 23. All 259,411 connection durations and 259,411 charging durations contributed to their own metrics. Idle used 259,366 sessions. The 45 charging-over-connection rows and 431 elapsed-duration discrepancies were accounted for in Hadoop counters. No mapper input was skipped.

All nine Streaming tests and all eight prior preprocessing tests passed.

## Rerun verification

The full rerun submitted `job_1797273083942_0006`, `job_1797273083942_0007`, `job_1797273083942_0008`, `job_1797273083942_0009`. All four jobs succeeded and passed the independent grouped validation again. The published reducer parts matched the initial run byte for byte by HDFS checksum. The raw CSV SHA-256 matched the Phase 4 report, and all processed CSV part checksums matched across the job and validation boundaries.
