# Phase 9A advanced analytical schemas

All datasets are Parquet beneath `hdfs:///chargeiq/analytics/advanced/`. The report field `outputs.<dataset>.schema` records the exact Spark read-back schema and row count. Keys are logical and row order is unspecified. The historical period runs from July 29, 2011 to December 31, 2020 in the Pacific calendar of the Palo Alto archive. Occupancy instants and UTC-hour partition keys are converted explicitly inside the pipeline. The first and last days may have partial coverage.

## Shared field conventions

| Fields | Type, units, meaning |
| --- | --- |
| `station_id`, `charging_port_id`, `site_id` | String. Namespaced hashed device, device-port and historical geographical group identifiers. Network-level `station_id` is null. A device with unresolved geography has null `site_id`. |
| `start_date`, `local_date`, `period_start` | Date. Pacific arrival date, Pacific occupancy date, or first calendar day of the period. |
| `start_epoch`, `end_epoch`, `hour_epoch` | Bigint, Unix seconds in UTC. `end_epoch` is exclusive. |
| `start_utc`, `end_utc`, `hour_utc` | Timestamp. UTC occupancy boundaries or UTC hour start. |
| `local_hour`, `hour`, `utc_offset_minutes`, `weekday`, `year` | Int. Hour 0–23, signed UTC offset in minutes, ISO Monday=1 to Sunday=7, or Pacific year. A UTC hour and offset distinguish repeated Pacific hours. |
| `sessions`, `arrivals`, count fields, peaks and sample counts | Bigint unless a field is a bounded grid index or anomaly reference count. Counts refer to archived sessions or device-port keys at the declared grain. |
| `total_energy_kwh`, `arrival_energy_kwh`, prior/matched/nearby energy | Fixed-point Decimal. kWh of whole sessions assigned to their start date. |
| `average_energy_kwh` | Decimal(30,12). kWh per session. |
| `valid_<metric>_count`, `<metric>_total_seconds`, `average_<metric>_seconds` | Bigint count and seconds sum, and Decimal(30,12) mean. Metrics are connection, charging and idle. Each uses its own validity denominator; a zero valid count gives null mean. |
| `occupied_port_seconds`, `occupied_port_minutes`, `average_observed_occupied_ports` | Bigint integrated connection seconds, Double minutes, and Double simultaneous occupied ports over the documented clock-hour denominator. |
| Coordinates and distances | Canonical anchors use Decimal(20,8) degrees. Grid and site centers and geodesic distances are Double, with distance in meters. |
| `*_yoy_pct`, `located_energy_share`, ranked fractions and scores | Decimal or Double. YoY is a signed percent, share and scores are fractions. An absent or zero comparison denominator yields null. |

## Output contracts

| Dataset | Key and serving fields |
| --- | --- |
| `station_directory/stations` | `station_id`. Public infrastructure name, address, city, state, country and canonical coordinate. `observed_ports`, sorted `connector_types` and `charging_technologies`, missing-attribute counts, first/last observed day, sessions and kWh. Metadata fields include canonical evidence rows, variant counts, coordinate spread, `geo_eligible`, `location_quality`, site and nearest eligible device. |
| `occupancy/segments` | `scope, station_id, start_epoch`. Positive half-open piecewise constant simultaneous occupancy, exclusive end, UTC timestamps and occupied ports. Partitioned on `scope`. |
| `occupancy/hourly` | `scope, station_id, hour_epoch`. Positive UTC-hour integration, Pacific date/hour/offset, peak, port-seconds, port-minutes and mean occupied ports over the real hour. Partitioned by Pacific year. |
| `occupancy/daily` | `scope, station_id, local_date`. Daily peak, port-seconds and number of positive UTC-hours. |
| `historical_profiles/activity` | `scope, station_id, season, weekday, hour`. Arrivals and kWh, all duration denominators and sums, arrival and occupancy sample days/hours, port-seconds/minutes, peak and mean observed occupancy, sufficient-coverage flag, nullable percentile and activity band. Season is `all`, `winter`, `spring`, `summer` or `autumn`. |
| `station_comparison/daily_port_technology` | `station_id, start_date, charging_port_id, plug_type, port_type`. Additive session, energy, and duration counts and sums, plus per-group averages for display. Null technology fields preserve source unknowns. |
| `station_comparison/summary` | `station_id`. All-period sessions, energy and mean, distinct observed ports, technology arrays, weekday/weekend counts, energy and observed dates; duration totals/means; and verified occupancy peak, port-seconds, sample days/hours and average. |
| `network_evolution/network_periods` | `period_grain, period_start`. `month` or `year`; sessions, kWh, mean, active distinct devices and ports, arrival days, first-observed counts, previous-year totals and growth, archive boundary flag. |
| `network_evolution/station_monthly` | `station_id, period_start`. Observed-month demand, active ports and arrival days with matched prior-year month values and growth. |
| `network_evolution/ports` | `station_id, charging_port_id`. First and last observed activity and all-period sessions. |
| `demand_anomalies/daily` | `start_date, metric`. `sessions` or `energy_kwh`, observed Double; ISO weekday, sample count, reference date bounds, median, MAD, robust score and classification. Reasons are `spike`, `drop`, `within_threshold`, `zero_mad`, and `insufficient_history`. |
| `geospatial/sites` | `site_id`. Site center, grouped observed devices and ports, arrivals, split-independent kWh, occupied-port seconds, observed device-days, date bounds, nearest distinct site and meters, located energy share, and matched-device 2018/2019 trend evidence. |
| `geospatial/coverage_grid` | `cell_id`. Stable metric-grid dimension and indices, center, search radius, nearest site and meters, counts and demand/occupancy evidence within radius, and matched-year kWh. Cells can overlap in radius membership. |
| `expansion/grid_indicators` | `cell_id` joins to the grid. Observed device-days, occupied hours per observed device-day, matched energy growth fraction, six normalized components, evidence status and nullable exploratory score. |

Source provenance is private raw CSV metadata reconciled to Phase 4 Parquet sessions, Phase 4 intervals/durations, and Phase 7 aggregate references. The published paths omit raw asset codes, session keys, raw EVSE labels, personal identifiers and individual driver geography. No raw record fields apart from the explicitly allowed station-level descriptors are used as serving dimensions.
