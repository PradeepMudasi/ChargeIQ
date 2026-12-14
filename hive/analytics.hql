-- The runner validates the staging prefix and exact destination allowlist.
-- @query overall
INSERT OVERWRITE DIRECTORY '{{STAGE}}/overall'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT COUNT(*) AS sessions, SUM(energy_kwh) AS total_energy_kwh,
       CAST(AVG(energy_kwh) AS DECIMAL(30,12)) AS average_energy_kwh,
       COUNT(DISTINCT station_id) AS distinct_station_ids,
       CAST({{RAW_STATION_NAMES}} AS BIGINT) AS distinct_station_names_from_raw_profile,
       COUNT(DISTINCT charging_port_id) AS distinct_ports,
       MIN(start_date) AS first_start_date, MAX(start_date) AS last_start_date
FROM chargeiq.v_session_metrics;

-- @query station_rollup
FROM chargeiq.v_station_metrics s
INSERT OVERWRITE DIRECTORY '{{STAGE}}/station_energy'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT s.station_id, s.sessions, s.total_energy_kwh, s.average_energy_kwh
INSERT OVERWRITE DIRECTORY '{{STAGE}}/station_duration'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT s.station_id, s.sessions, s.valid_connection_count, s.connection_total_seconds,
       s.valid_charging_count, s.charging_total_seconds, s.valid_idle_count, s.idle_total_seconds,
       s.average_connection_seconds, s.average_charging_seconds, s.average_idle_seconds;

-- @query daily_demand
INSERT OVERWRITE DIRECTORY '{{STAGE}}/daily_demand'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT start_date, sessions, total_energy_kwh, average_energy_kwh
FROM chargeiq.v_daily_demand;

-- @query core_rollups
FROM chargeiq.v_session_metrics s
INSERT OVERWRITE DIRECTORY '{{STAGE}}/hourly_patterns'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT s.hour_of_day, COUNT(*), SUM(s.energy_kwh), CAST(AVG(s.energy_kwh) AS DECIMAL(30,12))
GROUP BY s.hour_of_day
INSERT OVERWRITE DIRECTORY '{{STAGE}}/monthly_trends'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT s.`year`, s.`month`, COUNT(*), SUM(s.energy_kwh),
       CAST(AVG(s.energy_kwh) AS DECIMAL(30,12)), COUNT(DISTINCT s.station_id)
GROUP BY s.`year`, s.`month`
INSERT OVERWRITE DIRECTORY '{{STAGE}}/yearly_trends'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT s.`year`, COUNT(*), SUM(s.energy_kwh),
       CAST(AVG(s.energy_kwh) AS DECIMAL(30,12)), COUNT(DISTINCT s.station_id)
GROUP BY s.`year`
INSERT OVERWRITE DIRECTORY '{{STAGE}}/weekpart_comparison'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT CASE WHEN s.is_weekend THEN 'weekend' ELSE 'weekday' END,
       COUNT(*), SUM(s.energy_kwh), CAST(AVG(s.energy_kwh) AS DECIMAL(30,12)),
       COUNT(DISTINCT s.start_date),
       CAST(CAST(COUNT(*) AS DECIMAL(30,12)) / COUNT(DISTINCT s.start_date) AS DECIMAL(30,12)),
       CAST(SUM(s.energy_kwh) / COUNT(DISTINCT s.start_date) AS DECIMAL(30,12))
GROUP BY s.is_weekend
INSERT OVERWRITE DIRECTORY '{{STAGE}}/technology'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT s.port_type, s.plug_type, COUNT(*), SUM(s.energy_kwh)
GROUP BY s.port_type, s.plug_type
HAVING COUNT(s.energy_kwh) > 0
INSERT OVERWRITE DIRECTORY '{{STAGE}}/environmental_impact'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT COUNT(*), COUNT(s.ghg_savings_kg), COUNT(*) - COUNT(s.ghg_savings_kg), SUM(s.ghg_savings_kg),
       COUNT(s.gasoline_savings_gallons), COUNT(*) - COUNT(s.gasoline_savings_gallons),
       SUM(s.gasoline_savings_gallons)
INSERT OVERWRITE DIRECTORY '{{STAGE}}/revenue'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT s.currency_status, CASE WHEN s.currency_status = 'recorded_currency' THEN s.currency END,
       COUNT(*), COUNT(s.fee), COUNT(*) - COUNT(s.fee),
       COUNT(CASE WHEN s.currency_status = 'recorded_currency' AND s.fee >= 0 THEN s.fee END),
       SUM(CASE WHEN s.currency_status = 'recorded_currency' AND s.fee >= 0 THEN s.fee END)
GROUP BY s.currency_status, CASE WHEN s.currency_status = 'recorded_currency' THEN s.currency END;