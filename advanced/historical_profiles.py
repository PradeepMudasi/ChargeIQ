"""Historical activity profiles and filterable station comparisons."""

from pyspark.sql import Window, functions as F

from dataframe_analytics import DURATIONS, MEAN_TYPE, energy_metrics
from occupancy import local_hour_fields

MIN_PROFILE_DAYS = 12
MIN_RANKED_PERIODS = 8
PROFILE_KEYS = ("entity", "season", "weekday", "hour")


def duration_metrics():
    connection, charging, idle = (F.col(f"{name}_duration_seconds") for name in DURATIONS)
    values = (F.when(connection >= 0, connection), F.when(charging >= 0, charging),
              F.when((connection >= 0) & (charging >= 0) & (charging <= connection)
                     & (idle == connection - charging), idle))
    for name, value in zip(DURATIONS, values):
        yield F.count(value).alias(f"valid_{name}_count")
        yield F.coalesce(F.sum(value), F.lit(0)).alias(f"{name}_total_seconds")
        yield F.avg(value.cast("decimal(31,12)")).cast(MEAN_TYPE).alias(f"average_{name}_seconds")


def comparison_fact(sessions):
    return sessions.groupBy("station_id", "start_date", "charging_port_id", "plug_type", "port_type").agg(
        *energy_metrics(), *duration_metrics())


def station_rollups(sessions):
    return sessions.groupBy("station_id").agg(
        *duration_metrics(), F.count(F.when(~F.col("is_weekend"), 1)).alias("weekday_sessions"),
        F.count(F.when(F.col("is_weekend"), 1)).alias("weekend_sessions"),
        F.coalesce(F.sum(F.when(~F.col("is_weekend"), F.col("energy_kwh"))), F.lit(0)).alias("weekday_energy_kwh"),
        F.coalesce(F.sum(F.when(F.col("is_weekend"), F.col("energy_kwh"))), F.lit(0)).alias("weekend_energy_kwh"),
        F.countDistinct(F.when(~F.col("is_weekend"), F.col("start_date"))).alias("weekday_arrival_days"),
        F.countDistinct(F.when(F.col("is_weekend"), F.col("start_date"))).alias("weekend_arrival_days"),
        F.avg("energy_kwh").cast(MEAN_TYPE).alias("average_energy_kwh"),
    )


def with_seasons(frame, date_column):
    month = F.month(date_column)
    season = F.when(month.isin(12, 1, 2), "winter").when(month.isin(3, 4, 5), "spring").when(
        month.isin(6, 7, 8), "summer").otherwise("autumn")
    return frame.withColumn("season", F.explode(F.array(F.lit("all"), season)))


def occupancy_statistics(daily, slots):
    coverage = slots.groupBy("local_date").agg(F.count("*").alias("clock_hours"))
    stats = daily.where("scope = 'station'").join(coverage, "local_date").groupBy("station_id").agg(
        F.max("peak_occupied_ports").alias("peak_occupied_ports"),
        F.sum("occupied_port_seconds").alias("occupied_port_seconds"), F.count("*").alias("occupancy_sample_days"),
        F.sum("clock_hours").alias("occupancy_sample_hours"))
    return stats.withColumn("average_observed_occupied_ports",
                            F.col("occupied_port_seconds") / (F.col("occupancy_sample_hours") * 3600))


def rank_activity(rows):
    adequate = rows.where("sufficient_coverage")
    partition = Window.partitionBy("entity", "season")
    ordering = partition.orderBy("average_observed_occupied_ports", "average_arrivals_per_observed_day")
    ranks = (adequate.withColumn("_n", F.count("*").over(partition))
             .withColumn("_distinct", F.size(F.collect_set(F.struct(
                 "average_observed_occupied_ports", "average_arrivals_per_observed_day")).over(partition)))
             .withColumn("activity_percentile", F.when((F.col("_n") >= MIN_RANKED_PERIODS) & (F.col("_distinct") > 1),
                                                       F.percent_rank().over(ordering)))
             .select(*PROFILE_KEYS, "activity_percentile"))
    return rows.join(ranks, list(PROFILE_KEYS), "left").withColumn("activity_band",
        F.when(~F.col("sufficient_coverage"), "insufficient_coverage")
        .when(F.col("activity_percentile").isNull(), "unranked")
        .when(F.col("activity_percentile") <= 0.25, "quieter")
        .when(F.col("activity_percentile") >= 0.75, "busier").otherwise("typical"))


def profiles(sessions, hourly, daily, slots):
    arrivals = sessions.withColumn("entity", F.explode(F.array("station_id", F.lit("network"))))
    arrivals = with_seasons(arrivals, "start_date").withColumns({
        "weekday": F.col("day_of_week"), "hour": F.col("hour_of_day"),
    })
    arrivals_rollup = arrivals.groupBy(*PROFILE_KEYS).agg(
        F.count("*").alias("arrivals"), F.sum("energy_kwh").alias("arrival_energy_kwh"), *duration_metrics())
    arrival_days = arrivals.select("entity", F.col("start_date").alias("local_date")).distinct()
    occupied_days = daily.select(F.coalesce("station_id", F.lit("network")).alias("entity"), "local_date")

    def exposure(days, prefix):
        return (days.join(slots, "local_date").groupBy(*PROFILE_KEYS).agg(
            F.countDistinct("local_date").alias(f"{prefix}_sample_days"),
            F.count("*").alias(f"{prefix}_sample_hours")))

    slots = with_seasons(slots, "local_date").withColumns({
        "weekday": F.weekday("local_date") + 1, "hour": F.col("local_hour"),
    }).select("local_date", "season", "weekday", "hour")
    arrival_exposure = exposure(arrival_days, "arrival")
    occupancy_exposure = exposure(occupied_days, "occupancy")
    occupied = with_seasons(hourly, "local_date").withColumns({
        "entity": F.coalesce("station_id", F.lit("network")), "weekday": F.weekday("local_date") + 1,
        "hour": F.col("local_hour"),
    }).groupBy(*PROFILE_KEYS).agg(F.sum("occupied_port_seconds").alias("occupied_port_seconds"),
                                F.max("peak_occupied_ports").alias("peak_occupied_ports"))
    rows = (arrival_exposure.join(occupancy_exposure, list(PROFILE_KEYS), "full")
            .join(arrivals_rollup, list(PROFILE_KEYS), "full").join(occupied, list(PROFILE_KEYS), "full"))
    zeros = ["arrivals", "arrival_energy_kwh", "occupied_port_seconds", "peak_occupied_ports",
             "arrival_sample_days", "arrival_sample_hours", "occupancy_sample_days", "occupancy_sample_hours",
             *[field for name in DURATIONS for field in (f"valid_{name}_count", f"{name}_total_seconds")]]
    rows = rows.fillna(0, subset=zeros).withColumns({
        "average_arrivals_per_observed_day": F.when(F.col("arrival_sample_days") > 0,
                                                   F.col("arrivals") / F.col("arrival_sample_days")),
        "occupied_port_minutes": F.when(F.col("occupancy_sample_hours") > 0, F.col("occupied_port_seconds") / 60),
        "average_observed_occupied_ports": F.when(F.col("occupancy_sample_hours") > 0,
            F.col("occupied_port_seconds") / (F.col("occupancy_sample_hours") * 3600)),
        "sufficient_coverage": (F.col("arrival_sample_days") >= MIN_PROFILE_DAYS) &
                               (F.col("occupancy_sample_days") >= MIN_PROFILE_DAYS),
    })
    return rank_activity(rows).withColumns({
        "scope": F.when(F.col("entity") == "network", "network").otherwise("station"),
        "station_id": F.when(F.col("entity") != "network", F.col("entity")),
    }).drop("entity")


def clock_hours(spark, start, end):
    return local_hour_fields(spark.range(start, end, 3600).withColumnRenamed("id", "hour_epoch"))
