"""Recover an allowlisted station dimension from the private historical source."""

from pyspark.sql import Window, functions as F

from preprocessing import FIELDS, clean_text, digest, read_source
from geospatial import distance_m

STATION_ATTRIBUTES = ("station_name", "address", "city", "state", "country", "latitude", "longitude")
LOCATION_SPREAD_LIMIT_M = 150.0


def station_key(hardware):
    return digest(F.lit("chargeiq-station-v1"), F.upper(hardware))


def valid_coordinate(latitude, longitude):
    return latitude.between(-90, 90) & longitude.between(-180, 180) & ~((latitude == 0) & (longitude == 0))


def local_coordinate(latitude, longitude):
    # Broad study envelope for plausibility only. It is not an administrative boundary.
    return valid_coordinate(latitude, longitude) & latitude.between(37.39, 37.49) & longitude.between(-122.22, -122.08)


def raw_stations(spark, path):
    source = read_source(spark, path).where(~F.col("malformed_csv"))
    fields = ("station_name", "address", "city", "state_province", "country")
    text = [F.regexp_replace(clean_text(name), r"(?U)\s+", " ").alias(
        "state" if name == "state_province" else name) for name in fields]
    station = station_key(clean_text("mac_address"))
    port = F.expr("try_cast(trim(port_number) AS INT)")
    return source.select(
        digest(*[F.coalesce(F.col(name), F.lit("")) for name in FIELDS]).alias("_exact_record"),
        station.alias("station_id"), digest(F.lit("chargeiq-port-v1"), station, port).alias("charging_port_id"),
        *text, F.expr("try_cast(latitude AS DECIMAL(20,8))").alias("latitude"),
        F.expr("try_cast(longitude AS DECIMAL(20,8))").alias("longitude"),
        F.when(clean_text("evse_id").isNotNull(), digest(F.lit("chargeiq-private-evse-v1"),
               F.upper(clean_text("evse_id")), port)).alias("_evse_alias"),
    ).dropDuplicates(["_exact_record"]).drop("_exact_record")


def metadata(rows):
    locations = rows.withColumn("_plausible", F.coalesce(local_coordinate(F.col("latitude"), F.col("longitude")),
                                                        F.lit(False)))
    tuples = locations.groupBy("station_id", *STATION_ATTRIBUTES, "_plausible").count()
    # Select a coherent reported tuple, prioritizing plausible locations and common evidence.
    rank = Window.partitionBy("station_id").orderBy(F.desc("_plausible"), F.desc("count"),
                                                   *[F.col(c).asc_nulls_last() for c in STATION_ATTRIBUTES])
    canonical = (tuples.withColumn("_rank", F.row_number().over(rank)).where("_rank = 1")
                 .drop("_rank").withColumnRenamed("count", "canonical_metadata_rows"))
    variants = locations.groupBy("station_id").agg(
        F.count("*").alias("metadata_sessions"),
        F.countDistinct(F.upper("station_name")).alias("name_variants"),
        F.countDistinct(F.upper("address")).alias("address_variants"),
        F.countDistinct(F.when(F.col("_plausible"), F.struct("latitude", "longitude"))).alias("coordinate_variants"),
        F.count(F.when(~F.col("_plausible"), 1)).alias("missing_or_implausible_coordinate_rows"),
    )
    candidates = locations.where("_plausible").select("station_id", F.col("latitude").alias("_lat"),
                                                      F.col("longitude").alias("_lon")).distinct()
    spreads = canonical.join(candidates, "station_id").groupBy("station_id").agg(
        F.max(distance_m(F.col("latitude"), F.col("longitude"), F.col("_lat"), F.col("_lon")))
        .alias("coordinate_spread_m"))
    return (canonical.join(variants, "station_id").join(spreads, "station_id", "left")
            .withColumn("geo_eligible", F.col("_plausible") &
                        (F.col("coordinate_spread_m") <= LOCATION_SPREAD_LIMIT_M))
            .withColumn("location_quality", F.when(~F.col("_plausible"), "missing_or_implausible")
                        .when(~F.col("geo_eligible"), "location_conflict")
                        .when(F.col("coordinate_variants") > 1, "multiple_nearby_reports").otherwise("consistent"))
            .drop("_plausible"))


def observed_assets(sessions):
    return sessions.groupBy("station_id").agg(
        F.count("*").alias("sessions"), F.countDistinct("charging_port_id").alias("observed_ports"),
        F.sort_array(F.collect_set("plug_type")).alias("connector_types"),
        F.sort_array(F.collect_set("port_type")).alias("charging_technologies"),
        F.count(F.when(F.col("plug_type").isNull(), 1)).alias("missing_connector_sessions"),
        F.count(F.when(F.col("port_type").isNull(), 1)).alias("missing_technology_sessions"),
        F.min("start_date").alias("first_observed_date"), F.max("start_date").alias("last_observed_date"),
        F.sum("energy_kwh").alias("total_energy_kwh"),
    )


def aliases(rows):
    links = rows.where("_evse_alias IS NOT NULL").select("_evse_alias", "charging_port_id").distinct()
    return links.join(links.groupBy("_evse_alias").count().where("count > 1").select("_evse_alias"), "_evse_alias")
