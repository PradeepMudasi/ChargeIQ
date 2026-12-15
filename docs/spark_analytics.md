# ChargeIQ Phase 7 Spark analytics

## Run

From the project root in Windows PowerShell, use the account that owns the private ChargeIQ HDFS directories. The runner uses the installed Spark, Python, Java and Hadoop configuration.

```powershell
.\spark\run_analytics.ps1
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_phase7.py
python -B tests/test_mapreduce.py
python -B tests/test_hive_warehouse.py
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_preprocessing.py
```

The analytics run uses Spark 3.5.9 in `local[4]` mode with a 3 GiB driver heap, eight SQL shuffle partitions, Adaptive Query Execution and UTC session time. Spark bundles a Hadoop 3.3.4 client and connects to the existing Hadoop 3.3.6 HDFS cluster. Java 8 and Python 3.10.11 ran on the Windows host. Date, weekday and hour facts come from the processed Pacific calendar columns.

## Inputs and publication

The RDD reads the eight headerless UTF-8 CSV parts using the Phase 4 positional schema and quoting contract. It parses records with `map`, filters empty physical lines, and uses `flatMap` to emit station, date and hour energy keys in one pass. `reduceByKey` rolls up integer pico-kWh and sessions. `aggregateByKey` rolls up station duration counts and seconds. Both reductions merge associative integer tuples. Python rounds RDD means after aggregation using the existing MapReduce reducer formatting. The driver collects bounded group results and per-partition counts. [ChargeIQ processed schema](processed_data_dictionary.md) · [Spark 3.5.9 RDD programming guide](https://dlcdn.apache.org/spark/docs/3.5.9/rdd-programming-guide.html)

The DataFrame and SQL implementations read the partitioned Parquet source. DataFrames use native aggregations, distinct counts, joins and window functions. Spark SQL registers `phase7_sessions` as a temporary view and independently computes the core rollups, rankings, station summary and trailing calendar averages.

The runner writes typed Parquet beneath `hdfs:///chargeiq/analytics/spark/{rdd,dataframe,sql}/<dataset>`. It reads each staged dataset back, verifies its schema and compares every overlapping key and metric before replacing the Spark publication. `/chargeiq/analytics/.phase7-lock` serializes analytics reruns. The private staging directory holds the previous Spark publication during the swap. If the swap fails and cannot be rolled back, preserve the reported staging directory for recovery. Readers should wait for publication to finish.

The audit fingerprints the raw, processed CSV, processed Parquet, rejected, MapReduce and Hive data files before and after execution. It also reads the raw file through HDFS to calculate its full SHA-256. The Spark output contains hashed station asset identifiers, calendar buckets and aggregates. It omits session keys, precise timestamps, coordinates and driver fields.

## Output schema

All counts, duration sums, ranks, year, month and hour use `BIGINT`. Energy totals use `DECIMAL(34,12)`. Averages and per-day rates use `DECIMAL(30,12)`. Dates are `DATE` and station IDs and categories are `STRING`. Output order by rows is unspecified. The first listed grouping field, or the grouping tuple, identifies a row. Each `energy` entry expands to `sessions, total_energy_kwh, average_energy_kwh`.

| Dataset | Engines | Columns in order |
| --- | --- | --- |
| `overall` | DataFrame | energy, distinct_station_ids, distinct_ports, first_start_date, last_start_date |
| `station_energy` | RDD, DataFrame, SQL | station_id, energy |
| `daily_demand` | RDD, DataFrame, SQL | start_date, energy |
| `hourly_patterns` | RDD, DataFrame, SQL | start_hour, energy |
| `station_duration` | RDD, DataFrame, SQL | station_id, sessions, duration fields |
| `monthly_trends` | DataFrame | year, month, energy, active_stations |
| `yearly_trends` | DataFrame | year, energy, active_stations |
| `weekpart_comparison` | DataFrame | day_type, energy, observed_days, sessions_per_observed_day, kwh_per_observed_day |
| `technology` | DataFrame | port_type, plug_type, sessions, total_energy_kwh |
| `station_rankings` | DataFrame, SQL | station_id, sessions, total_energy_kwh, energy_rank, session_rank |
| `station_summary` | DataFrame, SQL | station_id, energy, duration fields |
| `daily_moving_average` | DataFrame, SQL | calendar_date, sessions, total_energy_kwh, calendar_days_in_window, observed_days_in_window, unobserved_days_in_window, average_sessions_per_observed_day, average_kwh_per_observed_day |

The duration fields are `valid_connection_count, connection_total_seconds, valid_charging_count, charging_total_seconds, valid_idle_count, idle_total_seconds, average_connection_seconds, average_charging_seconds, average_idle_seconds`. Each connection or charging metric has its own nonnegative-duration denominator. Idle requires both inputs to be valid, charging to be at most connection time, and the stored idle value to equal the difference. A valid zero contributes to the denominator. A metric with no valid values has zero count and sum and a null average. Technology groups retain null categories.

Hourly and daily energy are attributed to the session start bucket. They measure energy associated with arrivals. Rankings use dense ranks with ties. The moving average uses the current day and preceding six calendar days, bounded by the first observed date. Unobserved days appear in the calendar with null sessions and energy, and means divide by the observed days in the window.

## Reconciliation

All three Spark engines matched 259,411 sessions and 2,216,493.714656 kWh across 83 station energy groups, 3,444 dates, 24 arrival hours and 83 station duration groups. The valid counts were 259,411 for connection, 259,411 for charging and 259,366 for idle. The 45 sessions excluded from idle still contribute their individually valid connection and charging times.

The DataFrame outputs contain 139 ports, 114 monthly groups, 10 yearly groups, two weekday/weekend groups and four technology groups. The historical range is July 29, 2011 through December 31, 2020. The calendar had observations on all 3,444 days. Mean delivered energy was 8.544332023916 kWh per session.

Phase 7 compares the four core rollups directly with the existing MapReduce and Hive TSVs. Every Spark SQL group also matches DataFrame and Hive. The additional DataFrame outputs match Hive at their common grain. Hive's distinct station-name metric comes from the raw profile and has no corresponding column in the processed data. Counts, keys, ranks, date bounds, duration sums and energy totals agree exactly. Decimal means and per-day rates allow an absolute difference up to `0.000000000001` for rounding. The local JSON and text reports contain the per-dataset results and protected-file fingerprints.

## Optimization experiments

- RDD graph construction and actions have separate timers and Spark job groups. The report includes records per input partition, both shuffle partition counts, lineage, and launched and completed tasks for each stage.
- The repeated-query experiment aggregates the same two-column Parquet projection with and without Spark persistence. It calls `count()` to materialize `MEMORY_AND_DISK` and reports that setup separately. Fresh aggregate query instances run each time. The cached physical plan contains `InMemoryTableScan`.
- The format comparison uses the same station count and exact energy sum over the original wide Phase 4 CSV and Parquet. It interleaves three CSV and three Parquet actions. The report records logical file bytes, file counts and physical scan plans. These timings include the scan, aggregation, collection and result validation inside an existing Spark session.
- The partition experiment compares December 2020 predicates on `year` and `month` with equivalent expressions on `start_date`. Both verify 1,021 sessions and 11,026.273000000000 kWh. The partition predicate selects one of 114 monthly Parquet files. The date-expression plan has an empty `PartitionFilters` list.

| Experiment | Measured result |
| --- | --- |
| RDD laziness | Graph construction took 0.039 s and submitted zero jobs. Grouped actions after partition inspection took 14.256 s. |
| RDD partitions | Eight input partitions each held 32,225 to 32,594 records. Each grouped shuffle had four output partitions. |
| CSV vs. Parquet | Median of three actions was 0.445 s over 151,802,666 CSV bytes and 0.316 s over 41,533,383 Parquet bytes. |
| Cached vs. uncached | Materialization took 0.571 s. Median query time was 0.122 s with the cache and 0.308 s without it. |
| December 2020 pruning | The partition predicate used one scan task and took 0.088 s median. The date expression used four scan tasks and took 0.340 s median. |

The scheduler, JVM, operating system and HDFS can remain warm between actions. All work ran on one host, where filesystem caching, file layout and startup costs can dominate brief jobs. The JSON report stores actual physical plans and stage counts for interpreting the timings. [Spark 3.5.9 SQL performance tuning](https://dlcdn.apache.org/spark/docs/3.5.9/sql-performance-tuning.html)
