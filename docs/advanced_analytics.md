# ChargeIQ Phase 9A advanced historical analytics

## Run

Run from the repository root as the owner of the private ChargeIQ HDFS paths.

```powershell
.\advanced\run_advanced.ps1
.\advanced\run_advanced.ps1 -GridMeters 500 -RadiusMeters 1000
.\advanced\run_advanced.ps1 -Weights @{demand=.25; occupancy=.25; distance=.20; infrastructure_scarcity=.10; positive_trend=.10; coverage=.10}
spark-submit.cmd --master 'local[2]' --driver-memory 2g --conf spark.ui.enabled=false tests/test_phase9a.py
```

The runner uses Spark 3.5.9 in `local[4]` with a 3 GiB driver heap, eight configured shuffle partitions, Python 3.10.11, Java 8 and the existing single-node Hadoop 3.3.6 HDFS cluster. It requires the Phase 4 and Phase 7 validated datasets and inventories the corrected Phase 8 publication as a protected input. The analytics use historical source data only.

## Repository audit

Phase 4 provides exact deduplication, device and port identity, Pacific wall dates, verified UTC start and end instants, typed energy and durations, and row-level timestamp quality flags. Phase 7 provides the station, daily, hourly and duration aggregates used for reconciliation. Phase 8 provides separately published availability-corrected forecasts and stays outside the historical feature calculations. Raw station descriptors were removed by Phase 4, so the new station dimension reads only the attributes needed from the private raw source. Metadata and PortType/PlugType history describe observed equipment attributes.

## Devices and geographical sites

The station dimension reconstructs the Phase 4 SHA-256 device identifier from the normalized raw MAC and the device-port identifier from it and the port number. Exact source deduplication uses Phase 4's all-field fingerprint. Read-back station and port counts must match Phase 4 per device-port. The private raw hardware identifier, raw EVSE code, driver information, personal identifiers and equipment serial numbers stay outside analytical outputs.

A station's display tuple is selected from a single observed combination of name, address, city, state, country and coordinates. A plausible study-area tuple takes priority, then frequency, then lexicographic order breaks ties. Distinct names, addresses and coordinate variants and the largest coordinate displacement from the anchor are reported. A spatial anchor must match a Phase 4 coordinate, fall within the numerical and Palo Alto study bounds, and have at most 150 m displacement from other plausible records for that device. An excluded device retains its historical station statistics. The study envelope is `37.39–37.49° N, 122.22–122.08° W` and serves as a plausibility check.

Historical sites are deterministic groups of eligible hardware devices. Two devices can share a site within 75 m with a common normalized address, city and state, or within 25 m by proximity. Every pair within a group must pass the rule. This prevents chains of nearby devices from merging several blocks. The published arithmetic coordinate center is a grouping reference. Nearest-device distance is between distinct device anchors, so co-located devices may be zero meters apart. Nearest-site distance uses different site centers. Geographic distances use the spherical haversine with a mean Earth radius of 6,371,008.8 m. These are straight-line distances over historical locations.

## Occupancy

Occupancy uses verified UTC connection intervals and the half-open rule `[start, end)`. An arrival and departure at the same instant are applied together. Unverified endpoints, reversed intervals and zero lengths have distinct quality outcomes. Verified intervals are clipped to the covered Pacific start-date calendar through midnight after December 31, 2020. Reported connection-duration differences are counted separately. Phases 4 and 7 already record independent duration metrics.

For each device-port, Spark merges overlapping or touching intervals using the maximum prior end. It then sweeps grouped start/end events at the station and network level, with one concurrent count per merged port. Shared historical EVSE aliases are checked for periods where distinct device-port keys were concurrently observed. Incomplete and reused aliases cannot establish a reliable cross-device mapping. Occupancy is therefore scoped to the verified device-port keys. A network or site can contain multiple units, and an undocumented alias may refer to the same physical asset.

Segments are split at UTC hour boundaries only. Integer occupied-port seconds equal the overlap duration times the simultaneous occupied-port count. Conversion to Pacific calendar buckets preserves the two different fall-back 01:00 hours with separate UTC offsets and omits the spring-forward gap. Positive buckets and dates carry peak occupancy. Summed network, station, hourly, and daily occupied-port seconds must equal the underlying port union.

Arrival counts describe session starts. Occupancy describes connections, including idle time within verified intervals. Reported aggregate charging and idle durations support descriptive statistics. The input lacks the intra-session charging timeline and a historical port-capacity register. Occupancy is an observed count and a lower-bound reconstruction when source coverage or timestamps are incomplete.

## Activity profiles and comparison

The pipeline produces network and station activity by Pacific ISO weekday, hour, and `all`, `winter`, `spring`, `summer`, or `autumn`. An arrival sample day has a recorded arrival at that scope and a real local clock hour for the profile bucket. The average arrivals denominator counts each date once. An occupancy sample day has positive verified occupancy somewhere in that date at the scope. The simultaneous occupancy denominator includes all real clock-hour occurrences at that weekday and hour on those days, including zero recorded occupancy and both fall-back occurrences. Sample counts describe archive evidence rather than continuous equipment uptime.

A rank requires 12 or more observed days for each metric. Within a station or network and season, at least eight adequately sampled buckets and variation are required. Spark ranks by lower average observed simultaneous occupancy, then lower average arrivals per observed day. The bottom quarter is labeled quieter and the top quarter busier. Ties use a shared percentile. These are historical relative activity labels.

For date filtering, sum `sessions`, `total_energy_kwh`, and each duration's integer total and valid count from the daily device-port technology fact. Use a distinct count of device-port identifiers for the same filter rather than summing daily port counts. Weight mean energy by sessions and mean duration by each metric's own valid count. Join daily occupancy on station and local date separately. The all-period summary provides weekday/weekend totals and the station monthly timeline supplies demand growth. Growth percentages use the same month of the previous year or the previous calendar year. First observations measure appearances in the archive and carry no installation or retirement inference.

## Demand anomalies

Each network daily observation is compared with the previous 12 observations on the same weekday for that metric. A minimum of eight observations and a positive median absolute deviation are required. The score is `0.67448975 × (observed − median) / MAD`. Scores at or beyond ±3.5 mark spikes or drops. Zero-MAD and sparse periods carry null scores and explicit status. Reference dates precede the scored date. The method detects deviations from recent historical demand and supplies no causal attribution.

## Coverage grid and expansion indicators

The default grid is approximately 400 m at a fixed local reference point, clipped to the bounding rectangle of site centers plus one cell of padding. The default Haversine search radius is 800 m. Radius and grid width are configurable. Nearby site counts and demand refer to recorded historical sites. A site may contribute to multiple cells. The grid is a study rectangle, so it includes edge cells outside the analytical site extent and may extend beyond city boundaries.

The exploratory score is a weighted mean of six exposed 0–1 components. The defaults are demand 0.25, occupancy 0.25, nearest-site distance 0.20, infrastructure scarcity 0.10, positive trend 0.10, and evidence coverage 0.10. Demand is nearby historical kWh divided by the largest grid demand. Occupancy is nearby occupied-port hours per observed device-day divided by the largest comparable grid value. Distance is nearest-site distance divided by the search radius, capped at one, and scarcity is `1 / (1 + nearby sites)`. Trend is positive 2018-to-2019 energy growth for devices observed in both years, clipped to [0,1]. Evidence coverage is nearby observed device-days divided by 365, capped at one. A cell needs 30 nearby observed device-days and matched trend evidence. A low-evidence cell has a null score. Scarcity and distance alone provide no evidence of unmet demand.

The score describes the historical record within this study boundary. Present-day inventory, demand, grid capacity, land, access, traffic, costs, and community needs require independent evidence before evaluating actual construction.

## Publication and verification

The job stages under the private HDFS analytics parent, checks explicit output paths, reads back every Parquet schema and row count, and publishes the validated tree as `/chargeiq/analytics/advanced/`. A lock serializes reruns and a staged backup supports rollback. SHA-256 catalogs cover raw, processed, rejected, MapReduce, Hive, Spark, benchmark, and recursively inventoried corrected Phase 8 files. The raw source also has a content SHA-256 check. The JSON report includes reconciliation checks, output rows, sizes, file counts and runtimes.

## Measured findings

- The raw archive has 47 distinct reported station names. Canonical metadata for the 83 device keys uses 45 display names and covers 139 observed device-port keys. Three devices have conflicting normalized names, 15 have multiple normalized addresses, and 17 have multiple coordinate pairs. One device had a 273.56 m coordinate spread and was excluded from geographical grouping. The other 82 devices formed 13 historical sites.
- Occupancy used 259,090 intervals, or 99.876% of sessions. There were 309 unverified endpoint cases and 12 zero-length cases. Among accepted intervals, 9,893 spanned Pacific dates, 139 lasted over 24 hours, and three were clipped at the archive boundary. The longest verified timestamp interval was about 82.34 days. There were 419 accepted intervals whose verified elapsed and reported durations differed by over 60 seconds.
- The union found 299 overlapping source intervals on 29 device-port keys and removed 33,301,740 excess port-seconds. The 16 shared EVSE-port aliases had zero concurrently occupied device-port keys in the accepted intervals. The independently reconciled occupied time was 2,377,235,029 port-seconds. The peak was 45 simultaneous occupied ports from October 9, 2019 at 18:17 to 18:20 Pacific. Dropping the 419 duration disagreements still yielded a peak of 45.
- The network had 5 active devices and 10 active port keys in the partial 2011 record, 37 and 65 in 2019, and 49 and 76 in 2020. Annual driving activity changed separately from device counts. Sessions fell from 47,731 in 2019 to 20,097 in 2020. Delivered energy fell from 437,690.279 to 197,624.376 kWh.
- The occupied-hour evidence underlies 840 network profile buckets and 56,592 station profile buckets. The station records contain 11,784 quieter and 11,497 busier buckets, with 10,586 below coverage requirements. Use each station's season, weekday and hour profile for comparisons.
- Daily anomaly classification found 100 energy spikes and 115 energy drops, and 83 session spikes and 121 session drops. On December 25, 2019 the archive shows 20 sessions against a same-weekday median of 158 and MAD of four. The score was −23.27. Each metric had 56 early dates with insufficient baseline history.
- Located sites cover 247,139 sessions and 2,117,013.781450 kWh. Median nearest-site distance was about 128 m, with a 15.6–1,720 m range. The largest site accounted for 16.37% of located kWh and site energy HHI was 0.1197 on the 0–1 scale. The 400 m grid had 150 cells, of which 59 had a site within the 800 m radius and adequate scoring evidence. The other 91 cells had insufficient evidence under this method.

The lowest pooled network activity example was Monday at 03:00 Pacific, with 2.19 observed occupied ports and 0.04 arrivals per observed day in that bucket. Wednesday at 11:00 averaged 15.66 occupied ports and 6.21 arrivals. Both had 492 sampled clock hours. Independent HDFS read-back found zero archived arrivals assigned to nonexistent Pacific clock hours. The strongest energy spike by normalized score was January 16, 2016 with 1,157.291 kWh against a 600.346 kWh median.

The validated run took 119.54 seconds. Metadata and source validation took 37.71 seconds, occupancy and its checks took 20.43 seconds, profiles, evolution and anomalies took 30.85 seconds, and geography and expansion took 6.30 seconds. The wall time also covers Spark startup, checksums, Parquet writes, read-back and publication. Durable private checkpoints bound the reused query plan size. The corrected Phase 8 HDFS checksum catalog covered 84 files and matched before and after publication.

| HDFS child path | Rows | Logical bytes | Parquet parts |
| --- | ---: | ---: | ---: |
| `station_directory/stations` | 83 | 25,401 | 1 |
| `occupancy/segments` | 773,865 | 17,488,108 | 2 |
| `occupancy/hourly` | 741,263 | 7,708,446 | 10 |
| `occupancy/daily` | 59,349 | 294,072 | 1 |
| `historical_profiles/activity` | 57,432 | 3,269,377 | 1 |
| `station_comparison/daily_port_technology` | 80,723 | 4,483,368 | 1 |
| `station_comparison/summary` | 83 | 28,169 | 1 |
| `network_evolution/network_periods` | 124 | 12,178 | 1 |
| `network_evolution/station_monthly` | 2,121 | 89,918 | 1 |
| `network_evolution/ports` | 139 | 18,602 | 1 |
| `demand_anomalies/daily` | 6,888 | 213,335 | 1 |
| `geospatial/sites` | 13 | 8,492 | 1 |
| `geospatial/coverage_grid` | 150 | 10,093 | 1 |
| `expansion/grid_indicators` | 150 | 7,282 | 1 |

The total publication occupies 33,656,841 logical bytes in 24 Parquet parts. A fresh Spark session checked all 14 published dataset schemas, row counts and privacy allowlists, and repeated the prior-phase integrity check after publication.

All 14 new tests and all 47 existing tests passed. The new fixtures cover identity, metadata conflicts, private fields, safe output paths, geodesic distances, non-chaining sites, overlap and simultaneous events, clipping, midnight and DST, activity sample denominators, duration validity, historical-only anomaly scoring, and candidate scores.
