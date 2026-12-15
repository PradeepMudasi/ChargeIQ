# ChargeIQ Phase 7 benchmark methodology

## Run

Run from the repository root in Windows PowerShell using the owner of the private ChargeIQ HDFS directories and the existing Hive metastore.

```powershell
.\benchmarks\run_benchmarks.ps1
```

The default schedule runs one warm-up per engine at 50,000 sessions, then three measured trials for each engine and size. `-Trials 1` or `-Trials 2` runs a shorter sweep. The coordinator runs all trials sequentially, rotates engine order by dataset and trial, and writes completed and failed trial rows as it goes. It stops on a failure so a potentially unfinished YARN workload cannot overlap the next trial. Run the Spark analytics and synthetic Spark tests outside the benchmark window.

## Comparable input and result

The canonical data is the Phase 4 Parquet dataset. Its CSV counterpart has 49 positional fields, doubled quotes, quoted commas and empty null fields. Phase 7 uses a smaller compatible record layout with the same sessions. It verifies unique processed session keys and orders by the existing `session_id`, deterministically taking the first 50,000, the first 100,000, and all 259,411. The subsets are nested and draw from the whole historical range. Only the two workload fields are written to benchmark inputs.

| Field | Type and encoding |
| --- | --- |
| `station_id` | String with exactly 64 lowercase hexadecimal characters containing the existing hashed station identifier |
| `energy_kwh` | Nonnegative `DECIMAL(24,12)` serialized in plain decimal notation with twelve fractional digits |

Every input is headerless UTF-8 CSV with a single comma, zero null fields, and no field requiring quotes or multiline parsing. All four engines read the same four part files per size under `/chargeiq/benchmarks/phase7_inputs/{50000,100000,259411}`. Selection and the projected row multiset are reproducible. Spark part filenames can vary between preparation runs. Subset preparation checks every projected record with multiplicity and stores the expected station aggregates independently of any timed engine trial.

The workload groups by station identifier to return exactly `station_id, session_count, total_delivered_energy_kwh` as three headerless TSV fields. The count is an integer and the sum is a fixed-point decimal. Streaming and Spark RDD aggregate integer pico-kWh. Hive and Spark DataFrame use native decimal sums. Validation compares all station keys, counts and energy totals exactly, and checks the total input count and number of output station groups.

## Controls and timing

| Engine | Workload and execution |
| --- | --- |
| Hadoop Streaming | Hadoop 3.3.6 Streaming on YARN, with a Python mapper, combiner and reducer, and one reducer |
| Hive | Hive 4.0.1 CLI using the configured MapReduce engine on YARN, with one reducer and CSV TextFile external tables |
| Spark RDD | Spark 3.5.9 `local[4]` with Python pair RDDs, `reduceByKey` and one output partition |
| Spark DataFrame | Spark 3.5.9 `local[4]` with the native CSV reader, decimal aggregation, eight configured SQL shuffle partitions and AQE, coalesced to one output part |

Spark uses a 3 GiB driver heap. YARN is configured for 4,096 MiB and four vcores on the single NodeManager. Configured MapReduce containers use 512 MiB each for mapper, reducer and application master, with 384 MiB JVM heaps. The trial CSV records task counts where the engines report them. SQL metadata is created once outside the measured interval. Temporary Hive external tables are verified with `external.table.purge=false` and dropped during cleanup. [Hadoop 3.3.6 Streaming](https://hadoop.apache.org/docs/r3.3.6/hadoop-streaming/HadoopStreaming.html) · [Hive external table DDL](https://hive.apache.org/docs/latest/language/languagemanual-ddl/#external-tables)

The primary clock starts immediately before launching a fresh engine client, includes JVM and session startup, executes the query or job, writes the result to HDFS and ends after the same coordinator reads and validates the materialized groups. The read-back interval includes an HDFS `_SUCCESS` marker check for Streaming and Spark. For Hive, the CLI confirms that the MapReduce job finished. The CSV also includes client-only wall time through engine exit. Client-only times and engine-reported job times have different boundaries from the primary result. Input preparation, Hive table setup, initial integrity checks, teardown and report writing sit outside the primary timer. Subsequent clients start fresh, while filesystem, operating system and daemon caches can remain warm. The benchmark uses no cache flushing or system restart.

The primary summary reports the median, minimum and maximum wall time and median of per-trial records per second. Warm-ups and failures have their own rows and are excluded from these statistics. The reused-session Spark experiments in the [analytics report](spark_analytics.md) measure scans, cache setup and repeated queries separately. Both per-trial and aggregate benchmark reports use actual logical input bytes from the shared files.

## Completed run

All 36 measured trials and all four warm-ups passed exact station-level validation. The benchmark inputs measured 4,065,772 bytes for 50,000 records, 8,131,801 bytes for 100,000 records and 21,094,497 bytes for 259,411 records. The three sizes returned 76, 79 and 83 station groups respectively. All Streaming and Hive trials recorded four mappers and one reducer.

| Sessions | Engine | Trials | Median seconds | Min seconds | Max seconds | Records/s |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 50,000 | Hadoop Streaming | 3 | 27.042 | 26.979 | 27.861 | 1,849 |
| 50,000 | Hive on MapReduce | 3 | 45.106 | 44.257 | 45.827 | 1,109 |
| 50,000 | Spark RDD | 3 | 12.151 | 12.099 | 12.277 | 4,115 |
| 50,000 | Spark DataFrame | 3 | 11.925 | 11.800 | 13.414 | 4,193 |
| 100,000 | Hadoop Streaming | 3 | 26.713 | 25.692 | 27.762 | 3,744 |
| 100,000 | Hive on MapReduce | 3 | 45.131 | 44.199 | 45.738 | 2,216 |
| 100,000 | Spark RDD | 3 | 12.194 | 11.960 | 12.803 | 8,201 |
| 100,000 | Spark DataFrame | 3 | 11.782 | 11.764 | 12.158 | 8,487 |
| 259,411 | Hadoop Streaming | 3 | 27.768 | 27.746 | 28.225 | 9,342 |
| 259,411 | Hive on MapReduce | 3 | 45.416 | 44.063 | 48.000 | 5,712 |
| 259,411 | Spark RDD | 3 | 12.219 | 12.216 | 12.738 | 21,230 |
| 259,411 | Spark DataFrame | 3 | 11.861 | 11.800 | 12.067 | 21,871 |

Median wall times varied little as input grew from 50,000 to 259,411 records. That is consistent with substantial fixed overhead at the tested sizes. Protected data and benchmark input checksums matched before and after the sweep. See `outputs/benchmark_results.csv` for individual runs, `outputs/benchmark_report.json` for configurations and verification, and `outputs/benchmark_report.txt` for the summary.

## Reruns and scope

The benchmark folder has an HDFS run lock. Each run stages data and trial outputs in a unique directory, replaces only its published Phase 7 inputs and removes temporary trial data after completing read-back and verification. Protected file checksums cover the raw, processed CSV and Parquet, rejected, MapReduce and Hive data. The runner also compares the benchmark CSV checksums before and after the trials. It uses the existing Hadoop and Hive configuration files without editing them.

The run measures 50,000, 100,000 and 259,411 real sessions on a single Windows laptop. Process startup, file layout, scheduler overhead and caches influence elapsed time at these sizes. The results characterize this configuration and workload. Physical multi-node scalability and synthetic expansion are outside this experiment.
