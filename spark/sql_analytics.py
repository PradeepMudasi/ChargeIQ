"""Representative Spark SQL rollups over a session-scoped temporary view."""

ENERGY = """
    COUNT(*) AS sessions, SUM(energy_kwh) AS total_energy_kwh,
    CAST(AVG(energy_kwh) AS DECIMAL(30,12)) AS average_energy_kwh
"""
DURATION_CTES = """
    metrics AS (
        SELECT station_id,
               CASE WHEN connection_duration_seconds >= 0 THEN connection_duration_seconds END AS connection,
               CASE WHEN charging_duration_seconds >= 0 THEN charging_duration_seconds END AS charging,
               CASE WHEN connection_duration_seconds >= 0 AND charging_duration_seconds >= 0
                      AND charging_duration_seconds <= connection_duration_seconds
                      AND idle_duration_seconds = connection_duration_seconds - charging_duration_seconds
                    THEN idle_duration_seconds END AS idle
        FROM phase7_sessions
    ),
    durations AS (
        SELECT station_id, COUNT(*) AS sessions,
               COUNT(connection) AS valid_connection_count, COALESCE(SUM(connection), 0) AS connection_total_seconds,
               COUNT(charging) AS valid_charging_count, COALESCE(SUM(charging), 0) AS charging_total_seconds,
               COUNT(idle) AS valid_idle_count, COALESCE(SUM(idle), 0) AS idle_total_seconds,
               CAST(AVG(CAST(connection AS DECIMAL(31,12))) AS DECIMAL(30,12)) AS average_connection_seconds,
               CAST(AVG(CAST(charging AS DECIMAL(31,12))) AS DECIMAL(30,12)) AS average_charging_seconds,
               CAST(AVG(CAST(idle AS DECIMAL(31,12))) AS DECIMAL(30,12)) AS average_idle_seconds
        FROM metrics GROUP BY station_id
    )
"""
STATION = f"SELECT station_id, {ENERGY} FROM phase7_sessions GROUP BY station_id"
DAILY = f"SELECT start_date, {ENERGY} FROM phase7_sessions GROUP BY start_date"
QUERIES = {
    "station_energy": STATION,
    "daily_demand": DAILY,
    "hourly_patterns": f"SELECT hour_of_day AS start_hour, {ENERGY} FROM phase7_sessions GROUP BY hour_of_day",
    "station_duration": f"WITH {DURATION_CTES} SELECT * FROM durations",
    "station_rankings": f"""
        WITH station AS ({STATION})
        SELECT station_id, sessions, total_energy_kwh,
               DENSE_RANK() OVER (ORDER BY total_energy_kwh DESC) AS energy_rank,
               DENSE_RANK() OVER (ORDER BY sessions DESC) AS session_rank
        FROM station
    """,
    "station_summary": f"""
        WITH {DURATION_CTES}, energy AS ({STATION})
        SELECT e.*, d.valid_connection_count, d.connection_total_seconds,
               d.valid_charging_count, d.charging_total_seconds, d.valid_idle_count, d.idle_total_seconds,
               d.average_connection_seconds, d.average_charging_seconds, d.average_idle_seconds
        FROM energy e JOIN durations d ON e.station_id = d.station_id
    """,
    "daily_moving_average": f"""
        WITH daily AS ({DAILY}),
        calendar AS (
            SELECT EXPLODE(SEQUENCE(MIN(start_date), MAX(start_date))) AS calendar_date FROM daily
        )
        SELECT c.calendar_date, d.sessions, d.total_energy_kwh,
               COUNT(*) OVER trailing_days AS calendar_days_in_window,
               COUNT(d.sessions) OVER trailing_days AS observed_days_in_window,
               COUNT(*) OVER trailing_days - COUNT(d.sessions) OVER trailing_days AS unobserved_days_in_window,
               CAST(AVG(CAST(d.sessions AS DECIMAL(24,12))) OVER trailing_days AS DECIMAL(30,12))
                   AS average_sessions_per_observed_day,
               CAST(AVG(d.total_energy_kwh) OVER trailing_days AS DECIMAL(30,12)) AS average_kwh_per_observed_day
        FROM calendar c LEFT JOIN daily d ON c.calendar_date = d.start_date
        WINDOW trailing_days AS (ORDER BY c.calendar_date ROWS BETWEEN 6 PRECEDING AND CURRENT ROW)
    """,
}


def analytics(sessions):
    sessions.createOrReplaceTempView("phase7_sessions")
    return {name: sessions.sparkSession.sql(query) for name, query in QUERIES.items()}
