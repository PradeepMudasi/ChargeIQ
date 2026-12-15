"""Calendar activity and first observed appearances using historical session facts."""

from pyspark.sql import functions as F

from dataframe_analytics import energy_metrics


def add_year_over_year(frame, keys):
    comparison = frame.select(
        *keys, F.add_months("period_start", 12).alias("period_start"),
        F.col("sessions").alias("prior_year_sessions"), F.col("total_energy_kwh").alias("prior_year_energy_kwh"),
    )
    return frame.join(comparison, [*keys, "period_start"], "left").withColumns({
        "sessions_yoy_pct": F.when(F.col("prior_year_sessions") > 0,
                                   100 * (F.col("sessions") / F.col("prior_year_sessions") - 1)),
        "energy_yoy_pct": F.when(F.col("prior_year_energy_kwh") > 0,
                                 100 * (F.col("total_energy_kwh") / F.col("prior_year_energy_kwh") - 1)),
    })


def rollups(sessions, first, last):
    assets = sessions.groupBy("station_id", "charging_port_id").agg(
        F.min("start_date").alias("first_observed_date"), F.max("start_date").alias("last_observed_date"),
        F.count("*").alias("sessions"))
    station_first = assets.groupBy("station_id").agg(F.min("first_observed_date").alias("first_observed_date"))
    network = []
    for grain in ("month", "year"):
        def first_counts(frame, label):
            return frame.groupBy(F.trunc("first_observed_date", grain).alias("period_start")).agg(F.count("*").alias(label))

        totals = (sessions.groupBy(F.trunc("start_date", grain).alias("period_start")).agg(
            *energy_metrics(), F.countDistinct("station_id").alias("active_stations"),
            F.countDistinct("charging_port_id").alias("active_ports"),
            F.countDistinct("start_date").alias("arrival_days"))
            .join(first_counts(station_first, "first_observed_stations"), "period_start", "left")
            .join(first_counts(assets, "first_observed_ports"), "period_start", "left")
            .fillna(0, subset=["first_observed_stations", "first_observed_ports"])
            .withColumns({"period_grain": F.lit(grain), "archive_boundary_period":
                (F.col("period_start") == F.trunc(F.lit(first), grain)) |
                (F.col("period_start") == F.trunc(F.lit(last), grain))}))
        network.append(totals)
    stations = sessions.groupBy("station_id", F.trunc("start_date", "month").alias("period_start")).agg(
        *energy_metrics(), F.countDistinct("charging_port_id").alias("active_ports"),
        F.countDistinct("start_date").alias("arrival_days"))
    return add_year_over_year(network[0].unionByName(network[1]), ("period_grain",)), add_year_over_year(
        stations, ("station_id",)), assets
