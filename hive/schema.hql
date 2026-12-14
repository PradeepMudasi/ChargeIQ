-- Register only metadata over the private, immutable Phase 4 Parquet export.
CREATE DATABASE IF NOT EXISTS chargeiq
COMMENT 'ChargeIQ analytical warehouse'
LOCATION 'hdfs:///chargeiq/analytics/hive_warehouse';

CREATE EXTERNAL TABLE IF NOT EXISTS chargeiq.charging_sessions (
    session_id STRING,
    station_id STRING,
    charging_port_id STRING,
    port_number INT,
    start_local TIMESTAMP,
    start_utc TIMESTAMP,
    end_local TIMESTAMP,
    end_utc TIMESTAMP,
    transaction_local TIMESTAMP,
    transaction_utc TIMESTAMP,
    start_date DATE,
    day_of_month INT,
    day_of_week INT,
    hour_of_day INT,
    is_weekend BOOLEAN,
    connection_duration_seconds BIGINT,
    charging_duration_seconds BIGINT,
    idle_duration_seconds BIGINT,
    timestamp_elapsed_seconds BIGINT,
    energy_kwh DECIMAL(24,12),
    average_charging_power_kw DECIMAL(24,8),
    fee DECIMAL(20,8),
    currency STRING,
    ghg_savings_kg DECIMAL(20,8),
    gasoline_savings_gallons DECIMAL(20,8),
    port_type STRING,
    plug_type STRING,
    latitude DECIMAL(20,8),
    longitude DECIMAL(20,8),
    event_id_reused BOOLEAN,
    event_id_missing BOOLEAN,
    start_zone_unverified BOOLEAN,
    end_missing BOOLEAN,
    end_unverified BOOLEAN,
    end_serial_converted BOOLEAN,
    transaction_missing BOOLEAN,
    transaction_unverified BOOLEAN,
    transaction_serial_converted BOOLEAN,
    transaction_dst_ambiguous BOOLEAN,
    transaction_dst_gap BOOLEAN,
    connection_duration_invalid BOOLEAN,
    charging_duration_invalid BOOLEAN,
    charging_exceeds_connection BOOLEAN,
    end_before_start BOOLEAN,
    elapsed_duration_mismatch BOOLEAN,
    port_type_missing BOOLEAN,
    currency_missing BOOLEAN,
    optional_metric_invalid BOOLEAN
)
COMMENT 'Processed sessions. Local timestamps are Pacific wall times; UTC timestamps are instants.'
PARTITIONED BY (`year` INT, `month` INT)
STORED AS PARQUET
LOCATION 'hdfs:///chargeiq/processed/sessions_parquet'
TBLPROPERTIES (
    'external.table.purge' = 'false',
    'auto.purge' = 'false',
    'discover.partitions' = 'false',
    'parquet.column.index.access' = 'false'
);

DESCRIBE FORMATTED chargeiq.charging_sessions;