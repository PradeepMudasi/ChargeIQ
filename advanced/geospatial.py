"""Historical site grouping, geodesic coverage and explainable grid indicators."""

from hashlib import sha256
from math import ceil, cos, floor, isfinite, radians

from pyspark.sql import functions as F

EARTH_RADIUS_M = 6_371_008.8
SITE_ADDRESS_RADIUS_M = 75.0
SITE_NEAR_RADIUS_M = 25.0
GRID_REFERENCE = (37.44, -122.14)
DEFAULT_WEIGHTS = {
    "demand": 0.25, "occupancy": 0.25, "distance": 0.20,
    "infrastructure_scarcity": 0.10, "positive_trend": 0.10, "coverage": 0.10,
}


def distance_m(lat1, lon1, lat2, lon2):
    dlat = F.radians(lat2 - lat1)
    dlon = F.radians(lon2 - lon1)
    haversine = F.pow(F.sin(dlat / 2), 2) + (
        F.cos(F.radians(lat1)) * F.cos(F.radians(lat2)) * F.pow(F.sin(dlon / 2), 2))
    bounded = F.least(F.lit(1.0), F.greatest(F.lit(0.0), haversine))
    return F.when(lat1.isNotNull() & lon1.isNotNull() & lat2.isNotNull() & lon2.isNotNull(),
                  F.lit(2 * EARTH_RADIUS_M) * F.asin(F.sqrt(bounded)))


def station_sites(stations):
    usable = stations.where("geo_eligible").select("station_id", "latitude", "longitude", "address", "city", "state")
    pairs = usable.alias("a").crossJoin(F.broadcast(usable.alias("b"))).where(F.col("a.station_id") < F.col("b.station_id"))
    pairs = pairs.select(
        F.col("a.station_id").alias("left"), F.col("b.station_id").alias("right"),
        distance_m(F.col("a.latitude"), F.col("a.longitude"), F.col("b.latitude"), F.col("b.longitude")).alias("distance"),
        ((F.upper("a.address") == F.upper("b.address")) & (F.upper("a.city") == F.upper("b.city")) &
         (F.upper("a.state") == F.upper("b.state"))).alias("same_address"),
    )
    matches = pairs.where((F.col("distance") <= SITE_NEAR_RADIUS_M) |
                          (F.col("same_address") & (F.col("distance") <= SITE_ADDRESS_RADIUS_M)))
    allowed = {(row.left, row.right) for row in matches.select("left", "right").collect()}
    # This small graph is bounded by the number of observed devices. No chaining across blocks.
    member_lists = []
    for station in sorted(row.station_id for row in usable.select("station_id").collect()):
        for members in member_lists:
            if all((member, station) in allowed for member in members):
                members.append(station)
                break
        else:
            member_lists.append([station])
    ids = [(member, sha256(("chargeiq-site-v1|" + "|".join(members)).encode()).hexdigest())
           for members in member_lists for member in members]
    return stations.join(stations.sparkSession.createDataFrame(ids, "station_id STRING, site_id STRING"),
                         "station_id", "left")


def nearest(points, key):
    cols = (key, "latitude", "longitude")
    eligible = points.select(*cols).where("latitude IS NOT NULL AND longitude IS NOT NULL")
    origin, neighbor = eligible.alias("a"), F.broadcast(eligible.alias("b"))
    pairs = origin.crossJoin(neighbor).where(F.col(f"a.{key}") != F.col(f"b.{key}"))
    distance = distance_m(F.col("a.latitude"), F.col("a.longitude"), F.col("b.latitude"), F.col("b.longitude"))
    return (pairs.groupBy(F.col(f"a.{key}").alias(key))
            .agg(F.min(F.struct(distance.alias("distance"), F.col(f"b.{key}").alias("neighbor"))).alias("_nearest"))
            .select(key, F.col("_nearest.neighbor").alias(f"nearest_{key}"),
                    F.col("_nearest.distance").alias(f"nearest_{key.removesuffix('_id')}_m")))


def historical_sites(stations, occupancy_stats, station_months):
    study = stations.where("site_id IS NOT NULL")
    site_base = study.join(occupancy_stats, "station_id", "left").groupBy("site_id").agg(
        F.avg(F.col("latitude").cast("double")).alias("latitude"),
        F.avg(F.col("longitude").cast("double")).alias("longitude"),
        F.count("*").alias("observed_devices"), F.sum("observed_ports").alias("observed_ports"),
        F.sum("sessions").alias("sessions"), F.sum("total_energy_kwh").alias("total_energy_kwh"),
        F.sum(F.coalesce("occupied_port_seconds", F.lit(0))).alias("occupied_port_seconds"),
        F.sum(F.coalesce("occupancy_sample_days", F.lit(0))).alias("device_observed_days"),
        F.min("first_observed_date").alias("first_observed_date"), F.max("last_observed_date").alias("last_observed_date"),
    )
    trend_periods = (station_months.where(F.year("period_start").isin(2018, 2019))
                     .groupBy("station_id").agg(
                         *[F.sum(F.when(F.year("period_start") == year, F.col("total_energy_kwh")))
                           .alias(f"kwh_{year}") for year in (2018, 2019)]))
    # Use the same devices in both comparison years.
    trends = study.select("site_id", "station_id").join(trend_periods, "station_id").where(
        "kwh_2018 > 0 AND kwh_2019 IS NOT NULL").groupBy("site_id").agg(
        F.count("*").alias("trend_matched_devices"), F.sum("kwh_2018").alias("matched_kwh_2018"),
        F.sum("kwh_2019").alias("matched_kwh_2019"))
    total = site_base.agg(F.sum("total_energy_kwh").alias("_located_energy"))
    return (site_base.join(nearest(site_base, "site_id"), "site_id", "left").join(trends, "site_id", "left")
            .crossJoin(total).withColumn("located_energy_share", F.col("total_energy_kwh") / F.col("_located_energy"))
            .drop("_located_energy"))


def grid_cells(sites, grid_m):
    if not 100 <= grid_m <= 2000:
        raise ValueError("Grid width must be between 100 and 2,000 meters.")
    bounds = sites.agg(F.min("latitude"), F.max("latitude"), F.min("longitude"), F.max("longitude")).first()
    latitude, longitude = GRID_REFERENCE
    lat_step = grid_m * 180 / (3.141592653589793 * EARTH_RADIUS_M)
    lon_step = lat_step / cos(radians(latitude))
    if bounds[0] is None:
        raise ValueError("No verified historical sites for the study grid.")
    row_range = range(floor((bounds[0] - latitude) / lat_step) - 1, ceil((bounds[1] - latitude) / lat_step) + 1)
    col_range = range(floor((bounds[2] - longitude) / lon_step) - 1, ceil((bounds[3] - longitude) / lon_step) + 1)
    if len(row_range) * len(col_range) > 5000:
        raise ValueError("Configured historical study grid exceeds 5,000 cells.")
    rows = [(f"{grid_m}:{row}:{col}", row, col, latitude + (row + 0.5) * lat_step,
             longitude + (col + 0.5) * lon_step, grid_m) for row in row_range for col in col_range]
    return sites.sparkSession.createDataFrame(rows, "cell_id STRING, grid_row INT, grid_col INT, "
                                              "latitude DOUBLE, longitude DOUBLE, grid_m INT")


def coverage(cells, sites, radius_m):
    if not 100 <= radius_m <= 5000:
        raise ValueError("Coverage radius must be between 100 and 5,000 meters.")
    pairs = cells.alias("c").crossJoin(F.broadcast(sites.alias("s"))).select(
        "c.*", "s.site_id", "s.sessions", "s.total_energy_kwh", "s.occupied_port_seconds", "s.device_observed_days",
        "s.matched_kwh_2018", "s.matched_kwh_2019",
        distance_m(F.col("c.latitude"), F.col("c.longitude"), F.col("s.latitude"), F.col("s.longitude")).alias("distance"))
    inside = F.col("distance") <= radius_m
    return (pairs.groupBy(*cells.columns).agg(
        F.min(F.struct("distance", "site_id")).alias("_nearest"),
        F.count(F.when(inside, 1)).alias("nearby_sites"),
        F.coalesce(F.sum(F.when(inside, F.col("sessions"))), F.lit(0)).alias("nearby_sessions"),
        F.coalesce(F.sum(F.when(inside, F.col("total_energy_kwh"))), F.lit(0)).alias("nearby_energy_kwh"),
        F.coalesce(F.sum(F.when(inside, F.col("occupied_port_seconds"))), F.lit(0)).alias("nearby_occupied_port_seconds"),
        F.coalesce(F.sum(F.when(inside, F.col("device_observed_days"))), F.lit(0)).alias("nearby_device_observed_days"),
        F.sum(F.when(inside, F.col("matched_kwh_2018"))).alias("matched_kwh_2018"),
        F.sum(F.when(inside, F.col("matched_kwh_2019"))).alias("matched_kwh_2019"),
    ).withColumns({
        "nearest_site_id": F.col("_nearest.site_id"), "nearest_site_m": F.col("_nearest.distance"),
        "search_radius_m": F.lit(radius_m),
    }).drop("_nearest"))


def score_candidates(grid, weights):
    if (weights.keys() != DEFAULT_WEIGHTS.keys() or any(not isfinite(w) or w < 0 for w in weights.values())
            or sum(weights.values()) <= 0):
        raise ValueError("Provide nonnegative weights for all six expansion components.")
    data = grid.withColumn("occupied_port_hours_per_observed_device_day", F.when(
        F.col("nearby_device_observed_days") > 0,
        F.col("nearby_occupied_port_seconds") / (F.col("nearby_device_observed_days") * 3600)))
    data = data.withColumn("matched_energy_growth", F.when(F.col("matched_kwh_2018") > 0,
                                                           F.col("matched_kwh_2019") / F.col("matched_kwh_2018") - 1))
    limits = data.agg(F.max("nearby_energy_kwh").alias("_max_kwh"),
                      F.max("occupied_port_hours_per_observed_device_day").alias("_max_occupancy"))
    components = data.crossJoin(limits).select(
        "cell_id", "nearby_device_observed_days", "occupied_port_hours_per_observed_device_day", "matched_energy_growth",
        F.when(F.col("_max_kwh") > 0, F.col("nearby_energy_kwh") / F.col("_max_kwh")).alias("demand"),
        F.when(F.col("_max_occupancy") > 0, F.col("occupied_port_hours_per_observed_device_day") /
               F.col("_max_occupancy")).alias("occupancy"),
        F.least(F.lit(1.0), F.col("nearest_site_m") / F.col("search_radius_m")).alias("distance"),
        (1.0 / (1 + F.col("nearby_sites"))).alias("infrastructure_scarcity"),
        F.when(F.col("matched_energy_growth").isNotNull(), F.least(F.lit(1.0),
               F.greatest(F.lit(0.0), F.col("matched_energy_growth")))).alias("positive_trend"),
        F.least(F.lit(1.0), F.col("nearby_device_observed_days") / 365.0).alias("coverage"),
    )
    weighted = sum(F.col(key) * (weight / sum(weights.values())) for key, weight in weights.items())
    adequate = (F.col("nearby_device_observed_days") >= 30) & F.col("matched_energy_growth").isNotNull()
    return components.withColumn("evidence_status", F.when(adequate, "scored").otherwise("insufficient_evidence")
                                 ).withColumn("exploratory_score", F.when(adequate, weighted))
