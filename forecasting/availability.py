"""Reconstruct completed-session snapshots from the archived session timestamps."""

from datetime import date, timedelta
from decimal import Decimal

from pyspark.sql import functions as F

PACIFIC = "America/Los_Angeles"
ZERO = Decimal("0.000000000000")


def session_revisions(sessions):
    """Return exact per-start-day contributions and their first usable forecast dates.

    This query uses UTC Spark session time, with Pacific calendar dates for start and cutoff.
    A forecast is issued immediately before midnight. Completions exactly at midnight
    belong to the new date and first become usable the following midnight.
    """
    end_local = F.from_utc_timestamp("end_utc", PACIFIC).cast("timestamp_ntz")
    chronological = F.when(F.col("start_utc").isNotNull(), F.col("end_utc") >= F.col("start_utc")).otherwise(
        end_local >= F.col("start_local"))
    verified = F.col("end_utc").isNotNull() & chronological & (F.to_date(end_local) >= F.col("start_date"))
    completion_date = F.when(verified, F.to_date(end_local))
    timestamp = F.when(verified, F.greatest("end_utc", "transaction_utc"))
    available_from = F.date_add(F.to_date(F.from_utc_timestamp(timestamp, PACIFIC)), 1)
    return sessions.select(
        "start_date", "energy_kwh", completion_date.alias("completion_date"),
        available_from.alias("available_from"), F.to_date("end_local").alias("recorded_end_date"),
    ).groupBy("start_date", "completion_date", "available_from", "recorded_end_date").agg(
        F.count("*").alias("session_count"), F.sum("energy_kwh").alias("energy_kwh"),
    )


def daily_availability(revisions):
    """A final daily label can be used only after all of its sessions are available."""
    complete = F.count("available_from") == F.count("*")
    return revisions.groupBy("start_date").agg(
        F.when(complete, F.max("available_from")).alias("label_available_from"),
        F.sum("session_count").alias("reconciled_sessions"), F.sum("energy_kwh").alias("reconciled_energy_kwh"),
    )


def available_labels(frame, origin):
    """Restrict fitting or model selection to complete labels known by that origin."""
    return frame.where((F.col("target_date") < F.lit(origin)) & (F.col("label_available_from") <= F.lit(origin)))


def origin_history(calendar, revisions, max_age):
    """Collect each previous start day's visible subtotal independently at every origin."""
    offsets = calendar.select(F.col("start_date").alias("target_date")).withColumn(
        "age", F.explode(F.sequence(F.lit(1), F.lit(max_age))),
    ).withColumn("start_date", F.date_sub("target_date", F.col("age")))
    observed_days = calendar.select("start_date", F.col("observed").alias("history_observed"))
    entries = offsets.join(observed_days, "start_date", "left").join(revisions, "start_date", "left")
    visible = F.col("available_from") <= F.col("target_date")
    confirmed_open = F.col("completion_date") >= F.col("target_date")
    blocked = F.col("available_from").isNull() | ~visible
    history = entries.groupBy("target_date", "age", "history_observed").agg(
        F.sum(F.when(visible, F.col("session_count")).otherwise(0)).alias("sessions"),
        F.sum(F.when(visible, F.col("energy_kwh")).otherwise(F.lit(ZERO))).alias("energy_kwh"),
        F.sum(F.when(confirmed_open, F.col("session_count")).otherwise(0)).alias("open_sessions"),
        F.sum(F.when(confirmed_open, F.col("energy_kwh")).otherwise(F.lit(ZERO))).alias("open_energy_kwh"),
        F.sum(F.when(blocked, F.col("session_count")).otherwise(0)).alias("withheld_sessions"),
        F.sum(F.when(blocked, F.col("energy_kwh")).otherwise(F.lit(ZERO))).alias("withheld_energy_kwh"),
    )
    return history.withColumns({"sessions": F.when(F.col("history_observed"), F.col("sessions")),
                                "energy_kwh": F.when(F.col("history_observed"), F.col("energy_kwh"))})


def _totals_where(condition, label):
    return [
        F.coalesce(F.sum(F.when(condition, F.col("session_count"))), F.lit(0)).alias(f"{label}_sessions"),
        F.coalesce(F.sum(F.when(condition, F.col("energy_kwh"))), F.lit(ZERO)).alias(f"{label}_energy_kwh"),
        F.countDistinct(F.when(condition, F.col("start_date"))).alias(f"{label}_start_dates"),
    ]


def audit_availability(revisions, history, featured, lags, windows, boundary_years):
    """Quantify evidence for the original full-observation leakage and its correction."""
    unknown = F.col("completion_date").isNull()
    crossed = F.col("completion_date") > F.col("start_date")
    delay = F.datediff("completion_date", "start_date")
    stats = revisions.agg(
        *_totals_where(F.lit(True), "total"),
        *_totals_where(crossed, "verified_cross_midnight"),
        *_totals_where(unknown, "unverified_completion"),
        *_totals_where(unknown & (F.col("recorded_end_date") > F.col("start_date")), "unverified_wall_cross_midnight"),
        *_totals_where(F.col("available_from") > F.date_add("completion_date", 1), "later_transaction_day"),
        F.max(delay).alias("max_verified_calendar_days_to_completion"),
    ).first().asDict()
    cutoffs = []
    for year in boundary_years:
        origin = date(year, 1, 1)
        final_start = origin - timedelta(days=1)
        observed = revisions.where(F.col("start_date") < origin)
        confirmed_open = F.col("completion_date") >= origin
        availability = F.col("available_from")
        inspected = observed.agg(
            *_totals_where(confirmed_open, "confirmed_open"),
            *_totals_where(unknown, "unknown"),
            *_totals_where(availability.isNull() | (availability > origin), "policy_withheld"),
            *_totals_where(F.col("start_date") == final_start, "previous_day_total"),
            *_totals_where((F.col("start_date") == final_start) & (availability <= origin), "previous_day_visible"),
        ).first().asDict()
        possible = featured.where(F.col("eligible") & F.col("observed") & (F.col("target_date") < origin)).count()
        eligible = available_labels(featured.where("eligible AND observed"), origin).count()
        cutoffs.append({"origin_date": origin, **inspected, "candidate_training_rows": possible,
                        "available_training_rows": eligible, "withheld_training_rows": possible - eligible})

    history = history.join(featured.where("eligible").select("target_date"), "target_date", "inner")
    date_column = F.col("target_date")
    history = history.withColumn("period", F.when(date_column < date(2018, 1, 1), "training")
                                 .when(date_column < date(2020, 1, 1), "validation")
                                 .when(date_column < date(2021, 1, 1), "test").otherwise("historical_cutoff"))
    exposure = []
    for feature, first_age, last_age in (
        *((f"lag_{lag}", lag, lag) for lag in lags), *((f"window_{days}", 1, days) for days in windows),
    ):
        totals = ("open_sessions", "open_energy_kwh", "withheld_sessions", "withheld_energy_kwh")
        by_origin = history.where(F.col("age").between(first_age, last_age)).groupBy("period", "target_date").agg(
            *(F.sum(name).alias(name) for name in totals))
        exposure.extend({"feature": feature, **row.asDict()} for row in by_origin.groupBy("period").agg(
            F.count("*").alias("origins"), F.count(F.when(F.col("open_energy_kwh") > 0, 1)).alias("origins_with_open_energy"),
            F.count(F.when(F.col("withheld_energy_kwh") > 0, 1)).alias("origins_withheld_energy"),
            *(F.sum(name).alias(name) for name in totals),
        ).orderBy("period").collect())
    return {"session_summary": stats, "boundary_audits": cutoffs, "original_feature_exposure": exposure}
