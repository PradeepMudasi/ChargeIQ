# ChargeIQ processed data dictionary

## Inputs and outputs

The Spark job reads `hdfs:///chargeiq/raw/EVChargingStationUsage.csv` with a fixed 33-column string schema and verifies the header. It applies typed parsing after trimming whitespace and treating empty fields as null. The input contract is UTF-8, comma-delimited, and one physical line per record, as verified for this export. Quoted commas and doubled quotes are supported. Incorrect field counts, broken quoting, and invalid UTF-8 replacement characters are routed to the sanitized rejection output. An export containing embedded physical line breaks inside quoted fields requires a multiline ingestion strategy. [Spark CSV options](https://spark.apache.org/docs/3.5.8/sql-data-sources-csv.html)

| HDFS output | Format and contract |
| --- | --- |
| `hdfs:///chargeiq/processed/sessions_parquet` | Parquet with Hive-style `year=YYYY/month=M` directory partitions. Both partition values come from Pacific local start time. |
| `hdfs:///chargeiq/processed/sessions_csv` | UTF-8 CSV with **no header in any part file**. Read `part-*.csv` with a CSV parser supporting commas inside quotes and doubled quotes. The table and flags below give the positional order. The JSON report also includes `csv_column_order`. Nulls are empty fields. Local timestamps use `yyyy-MM-dd'T'HH:mm:ss`, UTC instants append `Z`, and dates use `yyyy-MM-dd`. |
| `hdfs:///chargeiq/rejected/sessions` | Parquet with four Boolean rejection columns. One row per rejected record. The rejection table below defines the order. |

The job stages writes beneath the private ChargeIQ HDFS root. It verifies record counts, energy reconciliation, schema, session-key uniqueness, the Parquet partition layout, and full-row consistency between CSV and Parquet before publishing. Reruns replace the three named output directories. Spark may generate different part filenames and row order on each run. A ChargeIQ HDFS lock prevents overlapping runs, and the publisher restores previous output on handled rename failures. Readers should consume outputs after a run completes because HDFS renames the directories individually. A forcibly interrupted run may require the HDFS owner to inspect the private staging area and lock before restarting.

## Cleaning and timestamp decisions

- Exact deduplication compares all 33 parsed fields before trimming, using a temporary SHA-256 fingerprint. CSV quote syntax is independent of the parsed field value. Extra copies contribute a separate row count and energy total. Repeated source event IDs were investigated across port and session keys and are retained as a flag. The source event ID itself is omitted.
- `station_id` is a namespaced SHA-256 of the trimmed, uppercased station hardware code. `charging_port_id` adds the positive integer port number. `session_id` combines port, start and end times and their offset information, reported durations, and kWh. Adding these session attributes resolves collisions at the station-port-start-minute grain. The job checks for collisions before publication. Correcting those source attributes can change a session key.
- Calendar fields are based on Pacific local start time. Calendar timestamps use month/day/year and a 24-hour clock. Explicit PST and PDT labels yield UTC only when the corresponding offset round-trips through the historical `America/Los_Angeles` rules. UTC-labelled source times are already instants and are rendered in Pacific time for local features. A parseable calendar start or end wall time is preserved when its UTC offset cannot be verified. Transaction timestamps take Pacific time from the source column contract. A daylight-saving fold with two possible offsets or a gap with zero valid offsets leaves its standardized fields null. [Spark UTC conversion](https://spark.apache.org/docs/3.5.8/api/python/reference/pyspark.sql/api/pyspark.sql.functions.to_utc_timestamp.html)
- Modern numeric timestamps are tested as Excel 1900 serial days with epoch 1899-12-30 and rounded to the nearest second. A numeric end time is accepted only when its labelled UTC conversion yields a nonnegative difference from the valid start within 60 seconds of the reported connection duration. A numeric transaction time needs a unique Pacific offset and agreement within 60 seconds with the corroborated numeric end time. Session evidence supports the inferred epoch without independent source-system confirmation. Uncorroborated serials and missing timestamps remain null.
- Durations use nonnegative integer seconds with minutes and seconds in 00–59. Hours can exceed 23. Idle time and session-average charging power require a valid connection/charging duration relationship, and power also requires positive charging time. The `average_charging_power_kw` feature describes energy averaged over recorded charging time, with no instantaneous electrical measurements available. Disagreements over 60 seconds with a verified timestamp elapsed time are flagged. The reported duration is preserved.
- Energy uses fixed-point decimal arithmetic. Reconciliation includes all nonnegative, finite, representable energy from structurally readable rows and separately accounts for valid energy removed by deduplication or rejected with other critical errors. Malformed records and invalid energy do not contribute to the valid-energy total. Zero energy is valid.
- Optional analytical fields remain null when missing. Equipment IDs, model numbers, other source-only fields, and driver information are excluded from both analytical formats. Only Boolean rejection reasons are written for rejected rows. The outputs retain precise station coordinates and timestamps, so ChargeIQ HDFS access restrictions continue to apply.

## Analytical schema

The following tables are in CSV order. Parquet may place partition columns at the end when read by Spark.

| Column | Spark type | Definition |
| --- | --- | --- |
| `session_id` | string | Deterministic session key. |
| `station_id` | string | Deterministic hardware-based station key. |
| `charging_port_id` | string | Deterministic station-port key. |
| `port_number` | int | Positive port number at the station. |
| `start_local` | timestamp_ntz | Pacific start wall time. |
| `start_utc` | timestamp | Verified start instant in UTC. |
| `end_local` | timestamp_ntz | Pacific end wall time. |
| `end_utc` | timestamp | Verified end instant in UTC. |
| `transaction_local` | timestamp_ntz | Unambiguous and verified Pacific transaction time. |
| `transaction_utc` | timestamp | Verified transaction instant in UTC. |
| `start_date` | date | Pacific calendar start date. |
| `year` | int | Pacific start year and Parquet partition level. |
| `month` | int | Pacific start month from 1 to 12 and Parquet partition level. |
| `day_of_month` | int | Pacific calendar day from 1 to 31. |
| `day_of_week` | int | ISO weekday from Monday 1 through Sunday 7. |
| `hour_of_day` | int | Pacific start hour from 0 to 23. |
| `is_weekend` | boolean | Pacific start date falls on Saturday or Sunday. |
| `connection_duration_seconds` | bigint | Parsed reported connection duration in seconds. |
| `charging_duration_seconds` | bigint | Parsed reported charging duration in seconds. |
| `idle_duration_seconds` | bigint | Connection minus charging seconds when charging is at most connection time. |
| `timestamp_elapsed_seconds` | bigint | Signed end minus start in seconds using verified UTC instants. |
| `energy_kwh` | decimal(24,12) | Valid delivered energy in kWh. |
| `average_charging_power_kw` | decimal(24,8) | Energy times 3,600 divided by valid, positive charging seconds. |
| `fee` | decimal(20,8) | Recorded fee amount in the supplied currency. |
| `currency` | string | Uppercased source currency label. |
| `ghg_savings_kg` | decimal(20,8) | Source greenhouse gas savings estimate in kilograms. |
| `gasoline_savings_gallons` | decimal(20,8) | Source gasoline savings estimate in gallons. |
| `port_type` | string | Trimmed source port type. |
| `plug_type` | string | Trimmed source plug type. |
| `latitude` | decimal(20,8) | Station latitude in decimal degrees, in the valid range −90 to 90. |
| `longitude` | decimal(20,8) | Station longitude in decimal degrees, in the valid range −180 to 180. |

### Retained flags

Each column below is Boolean. Flags can overlap. Serial conversion flags describe provenance and are excluded from the count of retained sessions with quality issues. Event reuse is an informational flag and is shown both in the overall count and separately from other issues.

| Column | Meaning when true |
| --- | --- |
| `event_id_reused` | Another retained, nonduplicate session shared the source event ID. |
| `event_id_missing` | The source event ID was blank. |
| `start_zone_unverified` | A start wall time was parsed but the supplied zone could not establish a verified UTC instant. |
| `end_missing` | The source end timestamp was blank. |
| `end_unverified` | A nonblank end value could not establish a verified UTC instant. |
| `end_serial_converted` | The numeric end value was corroborated by start and reported duration. |
| `transaction_missing` | The source transaction timestamp was blank. |
| `transaction_unverified` | A nonblank transaction value could not establish a verified UTC instant. |
| `transaction_serial_converted` | A numeric transaction value was corroborated by the verified numeric end. |
| `transaction_dst_ambiguous` | The calendar transaction wall time has two valid Pacific UTC offsets. |
| `transaction_dst_gap` | The calendar transaction wall time has no valid Pacific UTC offset. |
| `connection_duration_invalid` | The connection duration was missing or could not be parsed as a nonnegative duration. |
| `charging_duration_invalid` | The charging duration was missing or could not be parsed as a nonnegative duration. |
| `charging_exceeds_connection` | Both durations parsed and charging time exceeds connection time. |
| `end_before_start` | Both instants were verified and the end precedes the start. |
| `elapsed_duration_mismatch` | Verified elapsed time differs from the reported connection duration by more than 60 seconds. |
| `port_type_missing` | The optional port type is null. |
| `currency_missing` | The optional currency is null. |
| `optional_metric_invalid` | A supplied fee, savings estimate, or coordinate could not be used as a numeric value in range. |

### Rejected flags

| Column | Reason when true |
| --- | --- |
| `malformed_csv` | The physical row could not be interpreted under the input CSV contract. |
| `invalid_start_date` | A structurally readable row lacks a parseable start wall time. |
| `invalid_energy` | A structurally readable row has missing, negative, non-finite, or unrepresentable energy. |
| `invalid_station_or_port` | A structurally readable row has no usable station hardware code or positive integer port. |

Duration problems and unverified start offsets leave the session available for analyses supported by its other features. Non-CSV rejection reasons may overlap.

## Running and verifying

From the repository root, run the Spark job as the owner of the private ChargeIQ HDFS directories.

```powershell
spark-submit.cmd --master 'local[4]' --driver-memory 4g --conf spark.ui.enabled=false spark/preprocessing.py
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_preprocessing.py
```

The run used parallel Spark tasks on one Windows host, with HDFS on the same single-node environment. The pipeline collects only aggregate metrics, schema information, and partition labels. The JSON and text reports in `outputs/` record the counts, flags, storage, timing, and before/after raw SHA-256 verification.