-- @query station_rankings
INSERT OVERWRITE DIRECTORY '{{STAGE}}/station_rankings'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT station_id, sessions, total_energy_kwh,
       DENSE_RANK() OVER (ORDER BY total_energy_kwh DESC) AS energy_rank,
       DENSE_RANK() OVER (ORDER BY sessions DESC) AS session_rank
FROM chargeiq.v_station_metrics;

-- @query station_summary
WITH energy AS (
    SELECT station_id, sessions, total_energy_kwh, average_energy_kwh
    FROM chargeiq.v_station_metrics
), durations AS (
    SELECT station_id, valid_connection_count, connection_total_seconds,
           valid_charging_count, charging_total_seconds, valid_idle_count, idle_total_seconds,
           average_connection_seconds, average_charging_seconds, average_idle_seconds
    FROM chargeiq.v_station_metrics
)
INSERT OVERWRITE DIRECTORY '{{STAGE}}/station_summary'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT e.station_id, e.sessions, e.total_energy_kwh, e.average_energy_kwh,
       d.valid_connection_count, d.connection_total_seconds,
       d.valid_charging_count, d.charging_total_seconds, d.valid_idle_count, d.idle_total_seconds,
       d.average_connection_seconds, d.average_charging_seconds, d.average_idle_seconds
FROM energy e
JOIN durations d ON e.station_id = d.station_id;

-- @query daily_moving_average
WITH bounds AS (
    SELECT MIN(start_date) AS first_day, MAX(start_date) AS last_day
    FROM chargeiq.v_daily_demand
), calendar AS (
    SELECT date_add(b.first_day, days.day_offset) AS calendar_date
    FROM bounds b
    LATERAL VIEW posexplode(
        split(concat(repeat('x,', datediff(b.last_day, b.first_day)), 'x'), ',')
    ) days AS day_offset, token
), calendar_and_demand AS (
    SELECT calendar_date, CAST(NULL AS BIGINT) AS sessions,
           CAST(NULL AS DECIMAL(34,12)) AS total_energy_kwh
    FROM calendar
    UNION ALL
    SELECT start_date, sessions, total_energy_kwh
    FROM chargeiq.v_daily_demand
), observed AS (
    SELECT calendar_date, MAX(sessions) AS sessions, MAX(total_energy_kwh) AS total_energy_kwh
    FROM calendar_and_demand
    GROUP BY calendar_date
)
INSERT OVERWRITE DIRECTORY '{{STAGE}}/daily_moving_average'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t' STORED AS TEXTFILE
SELECT calendar_date, sessions, total_energy_kwh,
       COUNT(*) OVER trailing_days AS calendar_days_in_window,
       COUNT(sessions) OVER trailing_days AS observed_days_in_window,
       COUNT(*) OVER trailing_days - COUNT(sessions) OVER trailing_days AS unobserved_days_in_window,
       CAST(AVG(CAST(sessions AS DECIMAL(24,12))) OVER trailing_days AS DECIMAL(30,12)),
       CAST(AVG(total_energy_kwh) OVER trailing_days AS DECIMAL(30,12))
FROM observed
WINDOW trailing_days AS (ORDER BY calendar_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW);