# ChargeIQ Hive warehouse

## External table and runtime

The warehouse uses Apache Hive 4.0.1 with Hive-on-MapReduce through YARN on the existing single-node Windows installation. Its metastore is the existing embedded Apache Derby database at `C:/Hive/metastore_db`, using `org.apache.derby.jdbc.EmbeddedDriver`. The configured Hive warehouse is `/user/hive/warehouse`. ChargeIQ database metadata is scoped to `chargeiq`, with its own database location at `/chargeiq/analytics/hive_warehouse`.

`chargeiq.charging_sessions` is an external Parquet table over `hdfs:///chargeiq/processed/sessions_parquet`. It adds no managed copy of the processed dataset. Both purge properties are false and the runner checks the table type, location, fields, and purge setting before using it. `MSCK REPAIR TABLE ... ADD PARTITIONS` registers directories with paths of the form `year=YYYY/month=M`. The reader verifies those partitions against HDFS and the Phase 4 report. [Hive external tables and partition metadata](https://hive.apache.org/docs/latest/language/managed-vs--external-tables/)

All 114 Parquet footers had the same physical schema and contained 259,411 rows. Calendar dates use Parquet DATE. Delivered energy uses DECIMAL(24,12). Hive maps Spark's local TIMESTAMP(MICROS, false) and UTC INT96 columns to TIMESTAMP. The client and YARN task JVMs use UTC with explicit Parquet timestamp conversion settings. A partition-level probe compares Hive counts, decimal sums, calendar values, and UTC boundaries with the Phase 4 CSV. Use `start_local` as Pacific wall time and `start_utc` as a UTC instant.

The Phase 4 table retains the hashed station key and does not contain station names. The overall output includes the verified Phase 2 distinct station-name aggregate, with that provenance in the column name. Phase 4 removed exact copies and rejected no rows, so deduplication does not change the distinct-name count. No names or driver identifiers enter the Hive warehouse.

## Queries and output contract

Each query writes headerless UTF-8 TSV under `/chargeiq/analytics/hive/<result>`. Read all non-hidden files within a result directory with the positional schema below and use `\N` as the null marker. Timestamps are kept in the external source table; aggregate dates serialize as `YYYY-MM-DD`. The report includes each output's ordered field names and logical types.

- **Basic statistics and trends.** Overall totals, station energy and durations, daily and hourly demand, monthly and yearly trends, observed weekday/weekend comparison, and equipment breakdown use Hive grouping. The technology query uses `HAVING` to require at least one reported energy reading per group. Hourly energy attributes each session's entire kWh to its Pacific start hour, so the output represents energy associated with arrivals.
- **Duration rules.** A valid reported connection or charging duration contributes independently. Idle requires both valid reported durations, charging at most equal to connection, and the expected difference. Timestamp discrepancies do not exclude the session from reported-duration metrics.
- **Environmental estimates and revenue.** GHG and gasoline values come from the source and carry reported and missing counts. Fee totals use nonnegative recorded fees with a three-letter uppercase currency label, grouped by the recorded label. Missing and malformed labels receive separate coverage groups and null comparable totals. The query performs no exchange-rate conversion or currency inference.
- **Advanced analysis.** Reusable views expose cleaned measures, station metrics, and observed daily demand. Station rankings use two `DENSE_RANK` windows and preserve ties. A station summary joins pre-aggregated energy and duration CTEs with one row per station. A full calendar spans the earliest through latest observed day and is combined with daily demand through a calendar union followed by grouping. The trailing seven-calendar-day windows expose observed and unobserved day counts. Absent dates retain null demand, and averages divide only by the observed days in the window. Initial windows are clipped to coverage.
- **Partition plans.** The workflow executes `DESCRIBE FORMATTED`, `SHOW PARTITIONS`, plain `EXPLAIN`, and `EXPLAIN DEPENDENCY` for the unrestricted aggregation and December 2020 filter. Dependency plans establish the input partition counts. The reports capture query execution and compilation timings as applicable. This compares scan scope, with runtime benchmarking reserved for Phase 7. [Hive EXPLAIN and dependency plans](https://hive.apache.org/docs/latest/language/languagemanual-explain/)

## Reproduction

Run these commands from the project root. Use the Hadoop owner account for the Hive run. The workflow uses the existing Hive and Hadoop configuration files and the Phase 2, Phase 4, and Phase 5 local reports.

```powershell
python -B tests/test_hive_warehouse.py
python -B tests/test_mapreduce.py
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_preprocessing.py
.\hive\scripts\run_hive.ps1
```

The Hive CLI smoke query evaluates `6 * 7`. The run checks native JVM exit status and Hive's reported job completion, captures timings and query and job identifiers, validates staged output, and then publishes it. It fingerprints raw, processed Parquet and CSV, and the four MapReduce result parts before and after. The Python validator compares every key and metric for the four overlap queries. Integers and energy totals match exactly. Averages allow an absolute difference of at most 10⁻¹² for the engines' last-digit rounding rules.

An HDFS lock prevents overlapping Phase 6 writes. The runner stages output under a unique private ChargeIQ path and replaces the 14 allowlisted directories only after validation. HDFS renames each directory individually. A failed publish attempts to roll back to the prior directories, and a failed rollback retains private recovery data and the lock. Read published results after successful completion.

The client explicitly uses YARN and disables automatic local mode to avoid a Windows local-staging permission error. It disables Hive's session result cache because Hive redirected multi-insert directory output into the cache with the default enabled. The workflow adds UTC to the map and reduce JVM options while preserving existing heap settings, preventing the Windows worker time zone from shifting the INT96 UTC readings. Automatic map joins are disabled for this session to avoid the Windows-incompatible local map task. These settings apply only to this Hive run. The embedded Derby metastore is available to one Hive JVM at a time. The reports record actual timings for this single-node deployment.

## TSV positional schemas

In the table, `i` denotes an integer, `d` a decimal, `t` an ISO date, `s` a string, and `h` a hexadecimal hashed station key.
| Directory | Positional fields |
| --- | --- |
| overall | `sessions:i`, `total_energy_kwh:d`, `average_energy_kwh:d`, `distinct_station_ids:i`, `distinct_station_names_from_raw_profile:i`, `distinct_ports:i`, `first_start_date:t`, `last_start_date:t` |
| station_energy | `station_id:h`, `sessions:i`, `total_energy_kwh:d`, `average_energy_kwh:d` |
| daily_demand | `start_date:t`, `sessions:i`, `total_energy_kwh:d`, `average_energy_kwh:d` |
| hourly_patterns | `start_hour:i`, `sessions:i`, `total_energy_kwh:d`, `average_energy_kwh:d` |
| station_duration | `station_id:h`, `sessions:i`, `valid_connection_count:i`, `connection_total_seconds:i`, `valid_charging_count:i`, `charging_total_seconds:i`, `valid_idle_count:i`, `idle_total_seconds:i`, `average_connection_seconds:d`, `average_charging_seconds:d`, `average_idle_seconds:d` |
| monthly_trends | `year:i`, `month:i`, `sessions:i`, `total_energy_kwh:d`, `average_energy_kwh:d`, `active_stations:i` |
| yearly_trends | `year:i`, `sessions:i`, `total_energy_kwh:d`, `average_energy_kwh:d`, `active_stations:i` |
| weekpart_comparison | `day_type:s`, `sessions:i`, `total_energy_kwh:d`, `average_energy_kwh:d`, `observed_days:i`, `sessions_per_observed_day:d`, `kwh_per_observed_day:d` |
| technology | `port_type:s`, `plug_type:s`, `sessions:i`, `total_energy_kwh:d` |
| environmental_impact | `sessions:i`, `reported_ghg_rows:i`, `missing_ghg_rows:i`, `reported_ghg_savings_kg:d`, `reported_gasoline_rows:i`, `missing_gasoline_rows:i`, `reported_gasoline_savings_gallons:d` |
| revenue | `currency_status:s`, `currency:s`, `sessions:i`, `fee_rows:i`, `missing_fee_rows:i`, `comparable_fee_rows:i`, `comparable_fee_total:d` |
| station_rankings | `station_id:h`, `sessions:i`, `total_energy_kwh:d`, `energy_rank:i`, `session_rank:i` |
| station_summary | `station_id:h`, `sessions:i`, `total_energy_kwh:d`, `average_energy_kwh:d`, `valid_connection_count:i`, `connection_total_seconds:i`, `valid_charging_count:i`, `charging_total_seconds:i`, `valid_idle_count:i`, `idle_total_seconds:i`, `average_connection_seconds:d`, `average_charging_seconds:d`, `average_idle_seconds:d` |
| daily_moving_average | `calendar_date:t`, `sessions:i`, `total_energy_kwh:d`, `calendar_days_in_window:i`, `observed_days_in_window:i`, `unobserved_days_in_window:i`, `average_sessions_per_observed_day:d`, `average_kwh_per_observed_day:d` |

## Verified execution

The completed run took 851.438 seconds including metadata, queries, verification, and publication. Hive reported 259,411 sessions and 2,216,493.714656 kWh. Every overlapping MapReduce group matched. The raw HDFS CSV SHA-256 also matched the Phase 4 source hash. All 10 Hive tests, 9 MapReduce tests, and 8 preprocessing tests passed.

| Hive output | Rows | HDFS bytes |
| --- | ---: | ---: |
| overall | 1 | 75 |
| station_energy | 83 | 8,525 |
| daily_demand | 3,444 | 160,656 |
| hourly_patterns | 24 | 1,021 |
| station_duration | 83 | 13,270 |
| monthly_trends | 114 | 5,493 |
| yearly_trends | 10 | 480 |
| weekpart_comparison | 2 | 175 |
| technology | 4 | 143 |
| environmental_impact | 1 | 57 |
| revenue | 5 | 221 |
| station_rankings | 83 | 7,744 |
| station_summary | 83 | 16,042 |
| daily_moving_average | 3,444 | 245,216 |

| Hive operation | Hive seconds | MapReduce jobs |
| --- | ---: | --- |
| repair | 0.389 | None |
| partitions | 0.040 | None |
| explain_all | 0.464 | None |
| explain_filtered | 0.376 | None |
| dependencies_all | 0.150 | None |
| dependencies_filtered | 0.121 | None |
| type_probe | 31.546 | job_1797273083942_0040 |
| daily_moving_average | 162.381 | job_1797273083942_0041, job_1797273083942_0042, job_1797273083942_0043, job_1797273083942_0044, job_1797273083942_0045 |
| overall | 34.606 | job_1797273083942_0046 |
| station_rollup | 35.703 | job_1797273083942_0047 |
| daily_demand | 34.462 | job_1797273083942_0048 |
| core_rollups | 230.515 | job_1797273083942_0049, job_1797273083942_0050, job_1797273083942_0051, job_1797273083942_0052, job_1797273083942_0053, job_1797273083942_0054, job_1797273083942_0055 |
| station_rankings | 98.071 | job_1797273083942_0056, job_1797273083942_0057, job_1797273083942_0058 |
| station_summary | 107.043 | job_1797273083942_0059, job_1797273083942_0060, job_1797273083942_0061 |

The JSON report lists Hive query IDs and YARN application IDs where Hive emitted them.
