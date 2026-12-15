"""Exact, historical same-weekday median and MAD for two daily signals."""

from pyspark.sql import Window, functions as F

WINDOW_DAYS = 12
MIN_SAMPLES = 8
THRESHOLD = 3.5


def median(values):
    sorted_values = F.array_sort(values)
    length = F.size(sorted_values)
    left = F.floor((length - 1) / 2).cast("int")
    right = F.floor(length / 2).cast("int")
    return F.when(length > 0, (F.get(sorted_values, left) + F.get(sorted_values, right)) / 2)


def detect(daily):
    signals = daily.select("start_date", F.explode(F.array(
        F.struct(F.lit("energy_kwh").alias("metric"), F.col("total_energy_kwh").cast("double").alias("observed")),
        F.struct(F.lit("sessions").alias("metric"), F.col("sessions").cast("double").alias("observed")),
    )).alias("signal")).select("start_date", "signal.*").withColumn("weekday", F.weekday("start_date") + 1)
    window = Window.partitionBy("weekday", "metric").orderBy("start_date").rowsBetween(-WINDOW_DAYS, -1)
    references = signals.withColumns({
        "_history": F.collect_list("observed").over(window), "reference_first_date": F.min("start_date").over(window),
        "reference_last_date": F.max("start_date").over(window),
    })
    references = (references.withColumn("sample_count", F.size("_history"))
                  .withColumn("reference_median", median(F.col("_history")))
                  .withColumn("reference_mad", median(F.transform("_history",
                      lambda value: F.abs(value - F.col("reference_median"))))))
    return (references.withColumn("robust_score", F.when(
        (F.col("sample_count") >= MIN_SAMPLES) & (F.col("reference_mad") > 0),
        F.lit(0.6744897501960817) * (F.col("observed") - F.col("reference_median")) / F.col("reference_mad")))
        .withColumn("classification", F.when(F.col("sample_count") < MIN_SAMPLES, "insufficient_history")
                    .when(F.col("reference_mad") == 0, "zero_mad")
                    .when(F.col("robust_score") >= THRESHOLD, "spike").when(F.col("robust_score") <= -THRESHOLD, "drop")
                    .otherwise("within_threshold")).drop("_history"))
