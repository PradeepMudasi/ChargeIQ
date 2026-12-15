"""Deduplicated port-interval union and simultaneous occupancy sweeps."""

from pyspark.sql import Window, functions as F

from preprocessing import PACIFIC


def local_hour_fields(frame, epoch="hour_epoch"):
    instant = F.timestamp_seconds(epoch)
    wall = F.from_utc_timestamp(instant, PACIFIC)
    return frame.withColumns({
        "hour_utc": instant, "local_date": F.to_date(wall), "local_hour": F.hour(wall),
        "utc_offset_minutes": ((F.unix_seconds(wall) - F.col(epoch)) / 60).cast("int"),
    })


def intervals(sessions, start_bound, end_bound):
    start, end = F.unix_seconds("start_utc"), F.unix_seconds("end_utc")
    return sessions.select(
        "station_id", "charging_port_id", "elapsed_duration_mismatch",
        start.alias("raw_start"), end.alias("raw_end"),
        F.greatest(start, F.lit(start_bound)).alias("start_epoch"),
        F.least(end, F.lit(end_bound)).alias("end_epoch"),
        F.when(start.isNull() | end.isNull(), "unverified_endpoint")
        .when(end < start, "reversed").when(end == start, "zero_length")
        .when((end <= start_bound) | (start >= end_bound), "outside_coverage")
        .otherwise("included").alias("interval_status"),
    )


def merge_ports(valid):
    order = Window.partitionBy("station_id", "charging_port_id").orderBy("start_epoch", "end_epoch")
    marked = valid.withColumn("_previous_end", F.max("end_epoch").over(order.rowsBetween(Window.unboundedPreceding, -1)))
    marked = (marked.withColumn("_overlaps", F.col("start_epoch") < F.col("_previous_end"))
              .withColumn("_new", F.when(F.col("_previous_end").isNull() |
                                        (F.col("start_epoch") > F.col("_previous_end")), 1).otherwise(0))
              .withColumn("_island", F.sum("_new").over(order.rowsBetween(Window.unboundedPreceding, 0))))
    return marked.groupBy("station_id", "charging_port_id", "_island").agg(
        F.min("start_epoch").alias("start_epoch"), F.max("end_epoch").alias("end_epoch"),
        F.count("*").alias("source_intervals"),
        F.count(F.when(F.col("_overlaps"), 1)).alias("overlapping_intervals"),
        F.sum(F.col("end_epoch") - F.col("start_epoch")).alias("source_port_seconds"),
    ).drop("_island")


def sweep(intervals, *keys):
    events = intervals.select(*keys, F.col("start_epoch").alias("epoch"), F.lit(1).alias("delta")).unionByName(
        intervals.select(*keys, F.col("end_epoch").alias("epoch"), F.lit(-1).alias("delta")))
    grouped = events.groupBy(*keys, "epoch").agg(F.sum("delta").alias("delta")).where("delta <> 0")
    order = Window.partitionBy(*keys).orderBy("epoch")
    return grouped.select(
        *keys, F.col("epoch").alias("start_epoch"), F.lead("epoch").over(order).alias("end_epoch"),
        F.sum("delta").over(order.rowsBetween(Window.unboundedPreceding, 0)).alias("occupied_ports"),
    )


def occupancy_sweeps(merged):
    scoped = merged.select("station_id", "start_epoch", "end_epoch", F.lit("station").alias("scope")).unionByName(
        merged.select(F.lit(None).cast("string").alias("station_id"), "start_epoch", "end_epoch",
                      F.lit("network").alias("scope")))
    return sweep(scoped, "scope", "station_id")


def hourly(segments):
    first = F.col("start_epoch") - F.pmod("start_epoch", F.lit(3600))
    last_second = F.col("end_epoch") - 1
    last = last_second - F.pmod(last_second, F.lit(3600))
    split = segments.withColumn("hour_epoch", F.explode(F.sequence(first, last, F.lit(3600).cast("long"))))
    seconds = (F.least(F.col("end_epoch"), F.col("hour_epoch") + 3600)
               - F.greatest("start_epoch", "hour_epoch"))
    return local_hour_fields(split.groupBy("scope", "station_id", "hour_epoch").agg(
        F.sum(seconds * F.col("occupied_ports")).alias("occupied_port_seconds"),
        F.max("occupied_ports").alias("peak_occupied_ports"),
    )).withColumns({
        "occupied_port_minutes": F.col("occupied_port_seconds") / 60,
        "average_observed_occupied_ports": F.col("occupied_port_seconds") / 3600,
        "year": F.year("local_date"),
    })


def daily(hourly_occupancy):
    return hourly_occupancy.groupBy("scope", "station_id", "local_date").agg(
        F.sum("occupied_port_seconds").alias("occupied_port_seconds"),
        F.max("peak_occupied_ports").alias("peak_occupied_ports"),
        F.count("*").alias("positive_occupancy_hours"),
    )
