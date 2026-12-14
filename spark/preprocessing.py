"""Build and validate ChargeIQ analytical sessions from the private HDFS CSV."""

import json
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from pyspark import StorageLevel
from pyspark.sql import SparkSession, Window, functions as F

ROOT = Path(__file__).resolve().parents[1]
RAW = "hdfs:///chargeiq/raw/EVChargingStationUsage.csv"
TARGETS = {
    "parquet": "/chargeiq/processed/sessions_parquet",
    "csv": "/chargeiq/processed/sessions_csv",
    "rejected": "/chargeiq/rejected/sessions",
}
HEADER = (
    "Station Name,MAC Address,Org Name,Start Date,Start Time Zone,End Date,End Time Zone,"
    "Transaction Date (Pacific Time),Total Duration (hh:mm:ss),Charging Time (hh:mm:ss),"
    "Energy (kWh),GHG Savings (kg),Gasoline Savings (gallons),Port Type,Port Number,"
    "Plug Type,EVSE ID,Address 1,City,State/Province,Postal Code,Country,Latitude,Longitude,"
    "Currency,Fee,Ended By,Plug In Event Id,Driver Postal Code,User ID,County,System S/N,Model Number"
)
FIELDS = (
    "station_name mac_address org_name start_date start_time_zone end_date end_time_zone "
    "transaction_date total_duration charging_time energy ghg_savings gasoline_savings port_type "
    "port_number plug_type evse_id address city state_province postal_code country latitude longitude "
    "currency fee ended_by event_id driver_postal_code user_id county system_serial model_number"
).split()
CSV_SCHEMA = ", ".join(f"{name} STRING" for name in FIELDS)
CSV_FIELD = r'(?:"(?:[^"]++|"")*"|[^",\r\n]*)'
RECORD = rf"^(?:{CSV_FIELD},){{{len(FIELDS)-1}}}{CSV_FIELD}$"
PACIFIC = "America/Los_Angeles"
CALENDAR = r"^[0-9]{1,2}/[0-9]{1,2}/[0-9]{4} [0-9]{1,2}:[0-9]{2}$"
SERIAL = r"^[0-9]{5}\.[0-9]{4,5}$"
EXCEL_EPOCH = -2209161600  # 1899-12-30, for modern serials after the Excel fictitious leap day.
TOLERANCE = 60
ENERGY_TYPE = "decimal(24,12)"
CSV_OPTIONS = {
    "header": "false",
    "encoding": "UTF-8",
    "quote": '"',
    "escape": '"',
    "nullValue": "",
    "timestampFormat": "yyyy-MM-dd'T'HH:mm:ss'Z'",
    "timestampNTZFormat": "yyyy-MM-dd'T'HH:mm:ss",
}
FLAGS = (
    "event_id_reused", "event_id_missing", "start_zone_unverified",
    "end_missing", "end_unverified", "end_serial_converted",
    "transaction_missing", "transaction_unverified", "transaction_serial_converted",
    "transaction_dst_ambiguous", "transaction_dst_gap", "connection_duration_invalid",
    "charging_duration_invalid", "charging_exceeds_connection", "end_before_start",
    "elapsed_duration_mismatch", "port_type_missing", "currency_missing", "optional_metric_invalid",
)
FEATURES = (
    "session_id station_id charging_port_id port_number start_local start_utc end_local end_utc "
    "transaction_local transaction_utc start_date year month day_of_month day_of_week hour_of_day "
    "is_weekend connection_duration_seconds charging_duration_seconds idle_duration_seconds "
    "timestamp_elapsed_seconds energy_kwh average_charging_power_kw fee currency ghg_savings_kg "
    "gasoline_savings_gallons port_type plug_type latitude longitude"
).split()
REJECTED_COLUMNS = ["malformed_csv", "invalid_start_date", "invalid_energy", "invalid_station_or_port"]
# Successful serial conversions are provenance flags, separate from quality issue counts.
ISSUE_FLAGS = [name for name in FLAGS if not name.endswith("_converted")]


def read_source(spark, path):
    # The profiled source has one physical line per record. Track split and row indexes
    # so only the first physical line is treated as the header.
    lines = spark.read.text(path).withColumns({
        "_block": F.input_file_block_start(), "_index": F.monotonically_increasing_id(),
    })
    header = (F.col("_block") == 0) & (F.pmod("_index", F.lit(1 << 33)) == 0)
    headers = lines.where(header).select(
        (F.regexp_replace("value", "^\ufeff", "") == HEADER).alias("matches")
    ).take(2)
    if len(headers) != 1 or not headers[0].matches:
        raise ValueError("Expected one CSV file with the exact ChargeIQ header and UTF-8 encoding.")
    valid = F.col("value").rlike(RECORD) & ~F.col("value").contains("\ufffd")
    return lines.where(~header).select(
        (~valid).alias("malformed_csv"),
        F.when(valid, F.from_csv("value", CSV_SCHEMA, {
            "mode": "PERMISSIVE", "quote": '"', "escape": '"', "multiLine": "false",
        })).alias("parsed"),
    ).select("malformed_csv", "parsed.*")


def digest(*values):
    return F.sha2(F.to_json(F.struct(*[value.alias(f"value_{i}") for i, value in enumerate(values)])), 256)


def clean_text(name):
    trimmed = F.regexp_replace(F.col(name), r"(?U)^\s+|\s+$", "")
    return F.when(trimmed != "", trimmed)


def prepare(raw):
    # Only the temporary duplicate fingerprint sees the private input columns.
    # Malformed lines have no comparable parsed fields and each stays accounted for.
    fingerprint = F.when(~F.col("malformed_csv"), digest(
        *[F.coalesce(F.col(name), F.lit("")) for name in FIELDS]
    ))
    private = {"address", "postal_code", "driver_postal_code", "user_id", "evse_id", "system_serial",
               "model_number", "org_name", "ended_by", "county", "city", "state_province", "country",
               "station_name"}
    return raw.select("malformed_csv", fingerprint.alias("_duplicate_fingerprint"),
                      *[clean_text(name).alias(name) for name in FIELDS if name not in private])


def energy_columns(df):
    value = F.expr(f"try_cast(energy AS {ENERGY_TYPE})")
    floating = F.expr("try_cast(energy AS DOUBLE)")
    status = (F.when(F.col("energy").isNull(), "missing")
              .when(F.isnan(floating) | (F.abs(floating) == float("inf")), "non_finite")
              .when(floating < 0, "negative")
              .when(value.isNull() | ((value == 0) & (floating > 0)), "invalid")
              .otherwise("valid"))
    return df.withColumns({"_energy_status": status, "energy_kwh": F.when(status == "valid", value)})


def deduplicate(rows):
    return rows.where(~F.col("malformed_csv")).dropDuplicates(["_duplicate_fingerprint"]).unionByName(
        rows.where(F.col("malformed_csv"))
    ).drop("_duplicate_fingerprint")


def calendar(name):
    return F.when(F.col(name).rlike(CALENDAR),
                  F.try_to_timestamp(F.col(name), F.lit("M/d/yyyy H:mm")))


def serial_time(name):
    return F.when(F.col(name).rlike(SERIAL), F.timestamp_seconds(
        F.round(F.expr(f"try_cast({name} AS DECIMAL(12,5))") * 86400).cast("long") + EXCEL_EPOCH
    ))


def verified_pacific(wall, offset_seconds):
    candidate = F.timestamp_seconds(F.unix_seconds(wall) + offset_seconds)
    return F.when(F.from_utc_timestamp(candidate, PACIFIC) == wall, candidate)


def labelled_utc(wall, zone):
    label = F.col(zone)
    return (F.when(label == "UTC", wall)
            .when(label == "PST", verified_pacific(wall, 8 * 3600))
            .when(label == "PDT", verified_pacific(wall, 7 * 3600)))


def local_wall(wall, instant, zone):
    return F.when(F.col(zone) == "UTC", F.from_utc_timestamp(instant, PACIFIC)).otherwise(wall)


def duration(name):
    field = F.col(name)
    hours = F.expr(f"try_cast(split({name}, ':')[0] AS BIGINT)")
    minutes = F.substring(field, -5, 2).cast("long")
    seconds = F.substring(field, -2, 2).cast("long")
    return F.when(field.rlike(r"^[0-9]{1,12}:[0-5][0-9]:[0-5][0-9]$"), hours * 3600 + minutes * 60 + seconds)


def optional_decimal(name):
    return F.expr(f"try_cast({name} AS DECIMAL(20,8))")


def session_candidates(rows):
    columns = {
        "_start_wall": calendar("start_date"), "_end_wall": calendar("end_date"),
        "_tx_wall": calendar("transaction_date"), "_end_serial": serial_time("end_date"),
        "_tx_serial": serial_time("transaction_date"),
        "_port": F.when(F.col("port_number").rlike(r"^[0-9]+$"),
                        F.expr("try_cast(port_number AS INT)")),
        "connection_duration_seconds": duration("total_duration"),
        "charging_duration_seconds": duration("charging_time"),
        "fee_value": optional_decimal("fee"), "ghg_savings_kg": optional_decimal("ghg_savings"),
        "gasoline_savings_gallons": optional_decimal("gasoline_savings"),
        "_lat": optional_decimal("latitude"), "_lon": optional_decimal("longitude"),
    }
    df = rows.withColumns(columns).withColumns({
        "start_utc": labelled_utc(F.col("_start_wall"), "start_time_zone"),
        "_end_calendar_utc": labelled_utc(F.col("_end_wall"), "end_time_zone"),
        "_end_serial_utc": labelled_utc(F.col("_end_serial"), "end_time_zone"),
        "_tx_standard": verified_pacific(F.coalesce("_tx_wall", "_tx_serial"), 8 * 3600),
        "_tx_daylight": verified_pacific(F.coalesce("_tx_wall", "_tx_serial"), 7 * 3600),
        "station_id": F.when(F.col("mac_address").isNotNull(), digest(
            F.lit("chargeiq-station-v1"), F.upper("mac_address"))),
    })
    serial_elapsed = F.unix_seconds("_end_serial_utc") - F.unix_seconds("start_utc")
    df = df.withColumns({
        "_end_serial_ok": F.coalesce((serial_elapsed >= 0) &
            (F.abs(serial_elapsed - F.col("connection_duration_seconds")) <= TOLERANCE), F.lit(False)),
        "charging_port_id": F.when(F.col("station_id").isNotNull() & (F.col("_port") > 0), digest(
            F.lit("chargeiq-port-v1"), F.col("station_id"), F.col("_port"))),
        "_tx_single_offset": F.col("_tx_standard").isNotNull() != F.col("_tx_daylight").isNotNull(),
    })
    end = F.coalesce("_end_calendar_utc", F.when(F.col("_end_serial_ok"), F.col("_end_serial_utc")))
    tx_candidate = F.coalesce("_tx_standard", "_tx_daylight")
    tx_verified = F.col("_end_serial_ok") & (
        F.abs(F.unix_seconds(tx_candidate) - F.unix_seconds(end)) <= TOLERANCE
    )
    start_local = local_wall(F.col("_start_wall"), F.col("start_utc"), "start_time_zone")
    end_local = local_wall(F.coalesce("_end_wall", F.when(F.col("_end_serial_ok"), F.col("_end_serial"))),
                           end, "end_time_zone")
    tx_ok = F.col("_tx_single_offset") & (F.col("_tx_wall").isNotNull() | tx_verified)
    df = df.withColumns({
        "start_local": start_local.cast("timestamp_ntz"),
        "end_local": end_local.cast("timestamp_ntz"), "end_utc": end,
        "transaction_local": F.when(
            tx_ok, F.coalesce("_tx_wall", "_tx_serial")
        ).cast("timestamp_ntz"),
        "transaction_utc": F.when(tx_ok, tx_candidate),
        "invalid_start_date": ~F.col("malformed_csv") & F.col("_start_wall").isNull(),
        "invalid_energy": ~F.col("malformed_csv") & F.col("energy_kwh").isNull(),
        "invalid_station_or_port": ~F.col("malformed_csv") & F.col("charging_port_id").isNull(),
    })
    return df.withColumn("session_id", digest(
        F.lit("chargeiq-session-v1"), F.col("charging_port_id"), F.col("start_local"),
        F.coalesce(F.col("start_utc").cast("string"), F.col("start_time_zone")),
        F.col("end_local"), F.coalesce(F.col("end_utc").cast("string"), F.col("end_time_zone")),
        F.col("connection_duration_seconds"), F.col("charging_duration_seconds"), F.col("energy_kwh"),
    ))


def rejected_condition():
    return F.col("malformed_csv") | F.col("invalid_start_date") | F.col("invalid_energy") | F.col("invalid_station_or_port")


def engineer(df):
    by_event = Window.partitionBy("event_id")
    local = F.col("start_local")
    connection = F.col("connection_duration_seconds")
    charging = F.col("charging_duration_seconds")
    elapsed = F.unix_seconds("end_utc") - F.unix_seconds("start_utc")
    latitude = F.when(F.col("_lat").between(-90, 90), F.col("_lat"))
    longitude = F.when(F.col("_lon").between(-180, 180), F.col("_lon"))
    iso_weekday = F.weekday(local) + 1
    flags = {
        "event_id_reused": F.col("event_id").isNotNull() & (F.count("*").over(by_event) > 1),
        "event_id_missing": F.col("event_id").isNull(),
        "start_zone_unverified": F.col("start_utc").isNull(),
        "end_missing": F.col("end_date").isNull(),
        "end_unverified": F.col("end_date").isNotNull() & F.col("end_utc").isNull(),
        "end_serial_converted": F.col("_end_serial_ok"),
        "transaction_missing": F.col("transaction_date").isNull(),
        "transaction_unverified": F.col("transaction_date").isNotNull() & F.col("transaction_utc").isNull(),
        "transaction_serial_converted": F.col("_tx_serial").isNotNull() & F.col("transaction_utc").isNotNull(),
        "transaction_dst_ambiguous": F.col("_tx_wall").isNotNull() &
            F.col("_tx_standard").isNotNull() & F.col("_tx_daylight").isNotNull(),
        "transaction_dst_gap": F.col("_tx_wall").isNotNull() &
            F.col("_tx_standard").isNull() & F.col("_tx_daylight").isNull(),
        "connection_duration_invalid": connection.isNull(),
        "charging_duration_invalid": charging.isNull(),
        "charging_exceeds_connection": charging > connection,
        "end_before_start": elapsed < 0,
        "elapsed_duration_mismatch": F.abs(elapsed - connection) > TOLERANCE,
        "port_type_missing": F.col("port_type").isNull(),
        "currency_missing": F.col("currency").isNull(),
        "optional_metric_invalid": (
            (F.col("fee").isNotNull() & F.col("fee_value").isNull()) |
            (F.col("ghg_savings").isNotNull() & F.col("ghg_savings_kg").isNull()) |
            (F.col("gasoline_savings").isNotNull() & F.col("gasoline_savings_gallons").isNull()) |
            (F.col("latitude").isNotNull() & latitude.isNull()) |
            (F.col("longitude").isNotNull() & longitude.isNull())
        ),
    }
    return df.withColumns({
        "port_number": F.col("_port"), "start_date": F.to_date(local),
        "year": F.year(local), "month": F.month(local), "day_of_month": F.dayofmonth(local),
        "day_of_week": iso_weekday, "hour_of_day": F.hour(local), "is_weekend": iso_weekday >= 6,
        "idle_duration_seconds": F.when(charging <= connection, connection - charging),
        "timestamp_elapsed_seconds": elapsed,
        "average_charging_power_kw": F.when((charging > 0) & (charging <= connection),
            F.round(F.col("energy_kwh") * 3600 / charging, 8).cast("decimal(24,8)")),
        "fee": F.col("fee_value"), "currency": F.upper("currency"),
        "latitude": latitude, "longitude": longitude,
        **{name: F.coalesce(value, F.lit(False)) for name, value in flags.items()},
    }).select(*FEATURES, *FLAGS)


def energy_stats(df):
    row = df.agg(F.count("*").alias("rows"), F.count("energy_kwh").alias("rows_with_valid_energy"),
                 F.coalesce(F.sum("energy_kwh"), F.lit(0)).alias("energy_kwh")).first()
    return row.asDict()


def flag_counts(df, names):
    return df.agg(*[F.count(F.when(F.col(name), True)).alias(name) for name in names]).first().asDict()


def event_stats(df):
    by_id = df.where(F.col("event_id").isNotNull() & ~F.col("malformed_csv")).groupBy("event_id").agg(
        F.count("*").alias("rows"), F.countDistinct("charging_port_id").alias("ports"),
        F.countDistinct("session_id").alias("session_keys"),
    )
    return by_id.agg(
        F.count("*").alias("distinct_ids"),
        F.count(F.when(F.col("rows") > 1, True)).alias("repeated_ids"),
        F.count(F.when(F.col("ports") > 1, True)).alias("ids_spanning_ports"),
        F.count(F.when(F.col("session_keys") > 1, True)).alias("ids_spanning_session_keys"),
    ).first().asDict()


def raw_integrity(spark, fs, path):
    status = fs.getFileStatus(path)
    stream = fs.open(path)
    try:
        sha = spark._jvm.org.apache.commons.codec.digest.DigestUtils.sha256Hex(stream)
    finally:
        stream.close()
    return {"bytes": status.getLen(), "modification_time_epoch_ms": status.getModificationTime(),
            "sha256": sha}


def validate_outputs(spark, outputs, processed, rejected_count, fs, path_type):
    order = FEATURES + list(FLAGS)
    parquet = spark.read.parquet(outputs["parquet"])
    if set(parquet.columns) != set(order) or len(parquet.columns) != len(order):
        raise ValueError("Parquet read-back contains unexpected columns.")
    parquet = parquet.select(*order)
    csv_record = rf"^(?:{CSV_FIELD},){{{len(order)-1}}}{CSV_FIELD}$"
    if spark.read.text(outputs["csv"]).where(~F.col("value").rlike(csv_record)).limit(1).count():
        raise ValueError("CSV contains a record with an unexpected field count.")
    expected_types = [(field.name, field.dataType) for field in processed.schema]
    if [(field.name, field.dataType) for field in parquet.schema] != expected_types:
        raise ValueError("Parquet read-back schema differs from the analytical schema.")
    csv = spark.read.schema(processed.schema).options(**CSV_OPTIONS, mode="FAILFAST").csv(outputs["csv"])
    # Full outer join verifies loss, duplication, and every value through row digests.
    def keyed(frame, name):
        return frame.select("session_id", digest(*[F.col(col) for col in order]).alias(name))

    comparison = keyed(parquet, "parquet_digest").join(keyed(csv, "csv_digest"), "session_id", "full")
    if comparison.where(~F.col("parquet_digest").eqNullSafe(F.col("csv_digest"))).limit(1).count():
        raise ValueError("CSV and Parquet read-back content differs.")
    roundtrip = parquet.agg(F.count("*").alias("rows"), F.countDistinct("session_id").alias("ids"),
                            F.min("start_date").alias("first"), F.max("start_date").alias("last")).first()
    if csv.count() != roundtrip.rows or roundtrip.rows != roundtrip.ids:
        raise ValueError("CSV and Parquet read-back count or key uniqueness failed.")
    rejects = spark.read.parquet(outputs["rejected"])
    if rejects.columns != REJECTED_COLUMNS or rejects.count() != rejected_count:
        raise ValueError("Rejected read-back schema or count failed.")

    partitions = []
    for year in fs.listStatus(path_type(outputs["parquet"])):
        if year.isDirectory():
            year_value = int(year.getPath().getName().removeprefix("year="))
            for month in fs.listStatus(year.getPath()):
                if month.isDirectory():
                    month_value = int(month.getPath().getName().removeprefix("month="))
                    partitions.append((year_value, month_value))
    data_months = {(row.year, row.month) for row in parquet.select("year", "month").distinct().collect()}
    if set(partitions) != data_months or len(partitions) != len(data_months):
        raise ValueError("Year/month partition directories differ from the analytical data.")
    return {"rows": roundtrip.rows, "distinct_session_ids": roundtrip.ids,
            "first_start_date": str(roundtrip.first), "last_start_date": str(roundtrip.last),
            "calendar_partitions": [f"{year:04d}-{month:02d}" for year, month in sorted(partitions)],
            "csv_matches_parquet": True, "rejected_readable": True, "privacy_schema_verified": True}


def publish(fs, path_type, staging, outputs):
    backups = {}
    installed = []
    try:
        for name, target in TARGETS.items():
            target_path = path_type(target)
            if fs.exists(target_path):
                if not fs.getFileStatus(target_path).isDirectory():
                    raise ValueError("A Phase 4 target exists and is not a directory.")
                backup = path_type(f"{staging}/previous-{name}")
                if not fs.rename(target_path, backup):
                    raise OSError("Unable to move the prior Phase 4 output into staging.")
                backups[name] = backup
            if not fs.rename(path_type(outputs[name]), target_path):
                raise OSError("Unable to publish a validated Phase 4 output.")
            installed.append(name)
    except Exception:
        # Leave recoverable backups in private staging if HDFS itself fails during rollback.
        recovered = True
        for name in reversed(installed):
            recovered = fs.rename(path_type(TARGETS[name]), path_type(outputs[name])) and recovered
        for name, backup in backups.items():
            recovered = fs.rename(backup, path_type(TARGETS[name])) and recovered
        if not recovered:
            raise RuntimeError(f"Publication rollback incomplete. Prior data may be in {staging}.")
        raise


def run(spark):
    started = perf_counter()
    jvm = spark._jvm
    path_type = jvm.org.apache.hadoop.fs.Path
    raw_path = path_type(RAW)
    fs = raw_path.getFileSystem(spark._jsc.hadoopConfiguration())
    owner = jvm.org.apache.hadoop.security.UserGroupInformation.getCurrentUser().getShortUserName()
    for directory in ("/chargeiq", "/chargeiq/processed", "/chargeiq/rejected"):
        status = fs.getFileStatus(path_type(directory))
        if not status.isDirectory() or status.getOwner() != owner or status.getPermission().toShort() & 0o077:
            raise PermissionError("Run as the owner of the private ChargeIQ HDFS directories.")
    lock = path_type("/chargeiq/.phase4.lock")
    fs.create(lock, False).close()
    staging = f"/chargeiq/.phase4-{uuid4().hex}"
    outputs = {name: f"{staging}/{name}" for name in TARGETS}
    success = False
    try:
        fs.mkdirs(path_type(staging), jvm.org.apache.hadoop.fs.permission.FsPermission("700"))
        before = raw_integrity(spark, fs, raw_path)
        prior = ROOT / "outputs" / "hdfs_ingestion_report.json"
        phase3_hash = json.loads(prior.read_text(encoding="utf-8-sig"))["source"]["sha256"] if prior.exists() else None
        if phase3_hash and before["sha256"] != phase3_hash:
            raise ValueError("Raw HDFS SHA-256 disagrees with the Phase 3 report.")

        source = energy_columns(prepare(read_source(spark, RAW))).persist(StorageLevel.MEMORY_AND_DISK)
        input_stats = energy_stats(source)
        input_quality = {
            row["_energy_status"]: row["count"]
            for row in source.groupBy("_energy_status").count().collect()
        }
        zone_counts = {}
        for field in ("start_time_zone", "end_time_zone"):
            label = F.when(F.col(field).isin("PST", "PDT", "UTC"), F.col(field)).otherwise(
                F.when(F.col(field).isNull(), "missing").otherwise("unrecognized"))
            zone_counts[field] = {row["label"]: row["count"]
                                  for row in source.select(label.alias("label")).groupBy("label").count().collect()}
        candidates = session_candidates(deduplicate(source)).persist(StorageLevel.MEMORY_AND_DISK)
        unique_stats = energy_stats(candidates)
        source.unpersist()
        print(f"Read {input_stats['rows']:,} rows; removed {input_stats['rows'] - unique_stats['rows']:,} exact duplicates.",
              flush=True)

        rejected = candidates.where(rejected_condition())
        retained = candidates.where(~rejected_condition())
        rejected_stats = energy_stats(rejected)
        reject_flags = flag_counts(rejected, REJECTED_COLUMNS)
        events = event_stats(candidates)
        processed = engineer(retained).persist(StorageLevel.MEMORY_AND_DISK)
        output_stats = energy_stats(processed)
        if unique_stats["rows"] != output_stats["rows"] + rejected_stats["rows"] or (
            unique_stats["energy_kwh"] != output_stats["energy_kwh"] + rejected_stats["energy_kwh"]
        ):
            raise ValueError("Record or valid energy reconciliation failed.")
        if processed.select("session_id").distinct().count() != output_stats["rows"]:
            raise ValueError("The non-personal session key collided. Review before publishing.")

        quality = flag_counts(processed, FLAGS)
        flag_totals = processed.agg(
            F.count(F.when(F.greatest(*[F.col(name) for name in ISSUE_FLAGS]), True)).alias("all_issues"),
            F.count(F.when(F.greatest(*[F.col(name) for name in ISSUE_FLAGS if name != "event_id_reused"]),
                           True)).alias("other_issues"),
        ).first()
        timestamp_counts = processed.agg(
            *[F.count(name).alias(name) for name in
              ("start_local", "start_utc", "end_local", "end_utc", "transaction_local", "transaction_utc")],
            F.countDistinct("station_id").alias("station_keys"),
            F.countDistinct("charging_port_id").alias("port_keys"),
        ).first().asDict()
        serial_counts = candidates.agg(
            F.count("_end_serial").alias("numeric_end_rows"),
            F.count("_tx_serial").alias("numeric_transaction_rows"),
            F.count(F.when(F.col("_end_serial_ok"), True)).alias("end_corroborated_by_elapsed"),
            F.count(F.when(F.col("_tx_serial").isNotNull() & F.col("transaction_utc").isNotNull(), True))
             .alias("transaction_corroborated_by_end"),
        ).first().asDict()
        print(f"Writing {output_stats['rows']:,} retained and {rejected_stats['rows']:,} sanitized rejected rows.",
              flush=True)
        processed.repartition(24, "year", "month").write.partitionBy("year", "month").parquet(outputs["parquet"])
        processed.repartition(8, "session_id").write.options(**CSV_OPTIONS).csv(outputs["csv"])
        rejected.select(*REJECTED_COLUMNS).write.parquet(outputs["rejected"])
        validation = validate_outputs(spark, outputs, processed, rejected_stats["rows"], fs, path_type)
        if validation["rows"] != output_stats["rows"]:
            raise ValueError("The published row count differs from the processed row count.")
        after = raw_integrity(spark, fs, raw_path)
        if before != after:
            raise ValueError("The original HDFS input changed during preprocessing.")
        storage = {}
        for name, output in outputs.items():
            summary = fs.getContentSummary(path_type(output))
            storage[name] = {
                "path": f"hdfs://{TARGETS[name]}", "logical_bytes": summary.getLength(),
                "hdfs_storage_bytes": summary.getSpaceConsumed(),
                "data_files": summary.getFileCount() - int(fs.exists(path_type(f"{output}/_SUCCESS"))),
            }
        publish(fs, path_type, staging, outputs)
        success = True
        return {
            "status": "verified",
            "execution": {"spark_version": spark.version, "master": spark.sparkContext.master,
                          "pipeline_seconds": round(perf_counter() - started, 3)},
            "input": {"path": RAW, **before, "sha256_verified_after": before == after,
                      "matched_phase3_sha256": phase3_hash == before["sha256"] if phase3_hash else None},
            "records": {"input": input_stats["rows"], "exact_duplicates_removed": input_stats["rows"] - unique_stats["rows"],
                        "after_deduplication": unique_stats["rows"], "processed": output_stats["rows"],
                        "rejected": rejected_stats["rows"], "retained_with_quality_issues": flag_totals.all_issues,
                        "retained_with_issues_other_than_event_id_reuse": flag_totals.other_issues,
                        "reconciled": True},
            "event_id_investigation_after_deduplication": events,
            "energy": {"input": input_stats, "after_deduplication": unique_stats, "processed": output_stats,
                       "rejected": rejected_stats, "input_validation_counts": input_quality,
                       "valid_kwh_in_removed_duplicates": input_stats["energy_kwh"] - unique_stats["energy_kwh"],
                       "reconciled": True},
            "timestamps_and_asset_counts": timestamp_counts,
            "source_time_zone_counts": zone_counts,
            "numeric_timestamp_evidence": serial_counts,
            "retained_flags": quality, "rejected_flags": reject_flags, "readback": validation,
            "hdfs_outputs": storage, "processed_schema": dict(processed.dtypes),
            "csv_header": False, "csv_column_order": processed.columns,
            "rejected_schema": dict.fromkeys(REJECTED_COLUMNS, "boolean"),
        }
    finally:
        # Clean unpublished work unless a failed rollback still holds an older output.
        try:
            if fs.exists(path_type(staging)):
                has_backups = any(fs.exists(path_type(f"{staging}/previous-{key}")) for key in TARGETS)
                if success or not has_backups:
                    fs.delete(path_type(staging), True)
        finally:
            fs.delete(lock, False)


def write_reports(report):
    destination = ROOT / "outputs"
    destination.mkdir(exist_ok=True)
    normalized = json.loads(json.dumps(report, default=str))

    def text_lines(values, depth=0):
        for label, value in values.items():
            prefix = "  " * depth + label.replace("_", " ")
            if isinstance(value, dict):
                yield prefix
                yield from text_lines(value, depth + 1)
            elif isinstance(value, list):
                yield f"{prefix}: {', '.join(map(str, value))}"
            else:
                yield f"{prefix}: {value}"

    contents = {
        "preprocessing_report.json": json.dumps(normalized, indent=2) + "\n",
        "preprocessing_report.txt": "ChargeIQ Spark preprocessing report\n\n" + "\n".join(text_lines(normalized)) + "\n",
    }
    for filename, content in contents.items():
        target = destination / filename
        temp = destination / f".{filename}.{uuid4().hex}"
        try:
            temp.write_text(content, encoding="utf-8")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)


def spark_session(name):
    return (SparkSession.builder.appName(name)
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.legacy.timeParserPolicy", "CORRECTED")
            .config("spark.sql.csv.parser.columnPruning.enabled", "false")
            .config("spark.sql.shuffle.partitions", "24")
            .getOrCreate())


def main():
    spark = spark_session("ChargeIQ preprocessing")
    spark.sparkContext.setLogLevel("ERROR")
    try:
        report = run(spark)
        write_reports(report)
        print("Verified all Phase 4 outputs and wrote both reports.", flush=True)
    finally:
        spark.stop()


if __name__ == "__main__":
    main()