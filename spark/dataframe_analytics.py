"""Native Spark DataFrame rollups over the Phase 4 analytical schema."""

from pyspark.sql import Window, functions as F

DURATIONS = ("connection", "charging", "idle")
MEAN_TYPE = "decimal(30,12)"


def energy_metrics():
    return [
        F.count("*").alias("sessions"),
        F.sum("energy_kwh").alias("total_energy_kwh"),
        F.avg("energy_kwh").cast(MEAN_TYPE).alias("average_energy_kwh"),
    ]


def duration_columns(sessions):
    connection = F.col("connection_duration_seconds")
    charging = F.col("charging_duration_seconds")
    idle = F.col("idle_duration_seconds")
    return sessions.select(
        "station_id",
        F.when(connection >= 0, connection).alias("connection_seconds"),
        F.when(charging >= 0, charging).alias("charging_seconds"),
        F.when((connection >= 0) & (charging >= 0) & (charging <= connection)
               & (idle == connection - charging), idle).alias("idle_seconds"),
    )


def station_duration(sessions):
    counts_and_totals = []
    averages = []
    for metric in DURATIONS:
        seconds = F.col(f"{metric}_seconds")
        counts_and_totals.extend((
            F.count(seconds).alias(f"valid_{metric}_count"),
            F.coalesce(F.sum(seconds), F.lit(0)).alias(f"{metric}_total_seconds"),
        ))
        averages.append(F.avg(seconds.cast("decimal(31,12)")).cast(MEAN_TYPE)
                        .alias(f"average_{metric}_seconds"))
    return duration_columns(sessions).groupBy("station_id").agg(
        F.count("*").alias("sessions"), *counts_and_totals, *averages,
    )


def station_rankings(station_energy):
    return station_energy.select(
        "station_id", "sessions", "total_energy_kwh",
        F.dense_rank().over(Window.orderBy(F.desc("total_energy_kwh"))).alias("energy_rank"),
        F.dense_rank().over(Window.orderBy(F.desc("sessions"))).alias("session_rank"),
    )


def daily_moving_average(daily):
    bounds = daily.agg(F.min("start_date").alias("first_day"), F.max("start_date").alias("last_day"))
    calendar = bounds.select(F.explode(F.sequence("first_day", "last_day")).alias("calendar_date"))
    observed = daily.select(F.col("start_date").alias("calendar_date"), "sessions", "total_energy_kwh")
    window = Window.orderBy("calendar_date").rowsBetween(-6, 0)
    return calendar.join(observed, "calendar_date", "left").select(
        "*",
        F.count("*").over(window).alias("calendar_days_in_window"),
        F.count("sessions").over(window).alias("observed_days_in_window"),
        (F.count("*").over(window) - F.count("sessions").over(window)).alias("unobserved_days_in_window"),
        F.avg(F.col("sessions").cast("decimal(24,12)")).over(window).cast(MEAN_TYPE)
        .alias("average_sessions_per_observed_day"),
        F.avg("total_energy_kwh").over(window).cast(MEAN_TYPE).alias("average_kwh_per_observed_day"),
    )


def analytics(sessions):
    station_energy = sessions.groupBy("station_id").agg(*energy_metrics())
    duration = station_duration(sessions)
    daily = sessions.groupBy("start_date").agg(*energy_metrics())
    weekpart = (sessions.withColumn("day_type", F.when(F.col("is_weekend"), "weekend").otherwise("weekday"))
                .groupBy("day_type").agg(*energy_metrics(), F.countDistinct("start_date").alias("observed_days")))
    days = F.col("observed_days").cast("decimal(8,0)")
    return {
        "overall": sessions.agg(
            *energy_metrics(), F.countDistinct("station_id").alias("distinct_station_ids"),
            F.countDistinct("charging_port_id").alias("distinct_ports"),
            F.min("start_date").alias("first_start_date"), F.max("start_date").alias("last_start_date"),
        ),
        "station_energy": station_energy,
        "daily_demand": daily,
        "hourly_patterns": sessions.groupBy(F.col("hour_of_day").alias("start_hour")).agg(*energy_metrics()),
        "station_duration": duration,
        "monthly_trends": sessions.groupBy("year", "month").agg(
            *energy_metrics(), F.countDistinct("station_id").alias("active_stations")),
        "yearly_trends": sessions.groupBy("year").agg(
            *energy_metrics(), F.countDistinct("station_id").alias("active_stations")),
        "weekpart_comparison": weekpart.select(
            "*", (F.col("sessions").cast("decimal(24,12)") / days).cast(MEAN_TYPE)
            .alias("sessions_per_observed_day"),
            (F.col("total_energy_kwh").cast("decimal(26,12)") / days).cast(MEAN_TYPE)
            .alias("kwh_per_observed_day"),
        ),
        "technology": sessions.groupBy("port_type", "plug_type").agg(
            F.count("*").alias("sessions"), F.sum("energy_kwh").alias("total_energy_kwh")),
        "station_rankings": station_rankings(station_energy),
        "station_summary": station_energy.join(duration.drop("sessions"), "station_id"),
        "daily_moving_average": daily_moving_average(daily),
    }
