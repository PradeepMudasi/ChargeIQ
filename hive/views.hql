-- Reusable read-only views. Only the Phase 6 view metadata is created.
CREATE VIEW IF NOT EXISTS chargeiq.v_session_metrics AS
SELECT station_id, charging_port_id, start_date, hour_of_day, `year`, `month`,
       is_weekend, energy_kwh, port_type, plug_type, ghg_savings_kg,
       gasoline_savings_gallons, currency, fee,
       CASE WHEN connection_duration_seconds >= 0 THEN connection_duration_seconds END AS connection_seconds,
       CASE WHEN charging_duration_seconds >= 0 THEN charging_duration_seconds END AS charging_seconds,
       CASE WHEN connection_duration_seconds >= 0 AND charging_duration_seconds >= 0
                 AND charging_duration_seconds <= connection_duration_seconds
                 AND idle_duration_seconds = connection_duration_seconds - charging_duration_seconds
            THEN idle_duration_seconds END AS idle_seconds,
       CASE WHEN currency IS NULL OR trim(currency) = '' THEN 'missing_currency'
            WHEN currency RLIKE '^[A-Z]{3}$' THEN 'recorded_currency'
            ELSE 'invalid_currency' END AS currency_status
FROM chargeiq.charging_sessions;

CREATE VIEW IF NOT EXISTS chargeiq.v_station_metrics AS
SELECT station_id, COUNT(*) AS sessions, SUM(energy_kwh) AS total_energy_kwh,
       CAST(AVG(energy_kwh) AS DECIMAL(30,12)) AS average_energy_kwh,
       COUNT(connection_seconds) AS valid_connection_count,
       COALESCE(SUM(connection_seconds), 0) AS connection_total_seconds,
       COUNT(charging_seconds) AS valid_charging_count,
       COALESCE(SUM(charging_seconds), 0) AS charging_total_seconds,
       COUNT(idle_seconds) AS valid_idle_count,
       COALESCE(SUM(idle_seconds), 0) AS idle_total_seconds,
       CAST(AVG(CAST(connection_seconds AS DECIMAL(24,12))) AS DECIMAL(30,12)) AS average_connection_seconds,
       CAST(AVG(CAST(charging_seconds AS DECIMAL(24,12))) AS DECIMAL(30,12)) AS average_charging_seconds,
       CAST(AVG(CAST(idle_seconds AS DECIMAL(24,12))) AS DECIMAL(30,12)) AS average_idle_seconds
FROM chargeiq.v_session_metrics
GROUP BY station_id;

CREATE VIEW IF NOT EXISTS chargeiq.v_daily_demand AS
SELECT start_date, COUNT(*) AS sessions, SUM(energy_kwh) AS total_energy_kwh,
       CAST(AVG(energy_kwh) AS DECIMAL(30,12)) AS average_energy_kwh
FROM chargeiq.v_session_metrics
GROUP BY start_date;