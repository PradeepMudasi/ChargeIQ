# ChargeIQ frontend integration reference

Use `http://127.0.0.1:8000/api/v1` as the local base. Paths below are relative to it. Use `application/json` for POST bodies, unique JSON fields, an 8 KiB request target and a 64 KiB body maximum. For browser development, configure the exact origin through `CHARGEIQ_CORS_ORIGINS` at backend startup. Keep provider keys on the server. The local [Swagger UI](http://127.0.0.1:8000/docs) and [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) give every field, required property and nullable type.

## Startup and failure states

| Method and path | Response | Client behavior |
| --- | --- | --- |
| GET `/health` | `Health` | Check process liveness |
| GET `/ready` | `Readiness` | Check `status`, `capabilities`, `snapshot.datasets`, `engineering_publications` and `providers` |

Readiness returns 200 for a verified snapshot, including when providers are disabled. A 503 with `status=degraded` identifies unavailable datasets. A 503 with `status=unavailable` carries the snapshot error. Use available capabilities independently. Local battery calculations still work with a missing snapshot. Provider `configured` and `enabled` flags describe local settings. They give no assurance of connectivity or valid quota. Reconciliation checks source presence at readiness and validates the contents on demand.

Ordinary errors carry `error.code`, `error.message` and optional `dataset` or `details`. For example, GET `/intelligence/overview?limit=501` returns HTTP 422.

```json
{"error":{"code":"validation_error","message":"The request fields did not pass validation.","details":{"issues":["less_than_equal"]}}}
```

Handle 400/404/405 for invalid requests or routes, 408 for a slow request body, 409 for failed reconciliation, 413/414 for size limits, 415 for media type and 422 for field or query errors. Surface generic errors on 500, provider failures on 502 and timeouts on 504. On 503, distinguish `server_busy`, `providers_disabled`, `provider_unconfigured`, exhausted budgets, and dataset errors. The process runs four worker jobs and lets up to 16 requests wait for up to 750 ms. A full queue or an expired wait returns `503 server_busy`.

Start with two to four concurrent analytical reads per frontend instance and schedule remaining panels as earlier requests finish. Deduplicate identical reads and cancel superseded reads. On `server_busy`, retry an idempotent read with bounded exponential backoff and jitter if the view still needs it. An already-running job can keep its worker after the caller times out. Send provider operations only from explicit user actions because each call receives a separate attempt budget.

## Drive

| Method and path | Input schema and main fields | Result |
| --- | --- | --- |
| GET `/drive/vehicles` | None | Map from preset name to `Vehicle` |
| POST `/drive/vehicle-calculations` | `VehicleRequest` with vehicle and distance_m, battery_kwh or target_soc_percent, optional station_kw and rate_usd_per_kwh | `VehicleCalculation` with trip and/or charging |
| POST `/drive/station-history` | `RegistryRecord` with positive id, fuel_type_code ELEC, optional registry identity, location and equipment | `HistoryResponse` with registry_kind, station_id and historical match |
| POST `/drive/stations/nearby` | `NearbyRequest` with location, optional radius_miles, limit, country, filters and vehicle | Drive envelope with `StationResults` |
| GET `/drive/stations/{station_id}` | Positive numeric AFDC ID | Drive envelope with `StationDetails` |
| POST `/drive/geocode` | `GeocodeRequest` with text, optional country and limit | Drive envelope with `Geocoding` |
| POST `/drive/routes` | `RouteRequest` with 2–50 locations, optional vehicle, corridor, corridor_miles, filters, limit and country | Drive envelope with `CorridorRoute` |
| POST `/drive/itineraries` | `PlanRequest` with origin, destination and vehicle, optional country and options | Drive envelope with `JourneyResults` including plan, stops and charging_stations |

A location is a place string or `[longitude, latitude]` in degrees. Choose `compact`, `touring` or an inline vehicle. Registry filters are access, status, connector and level. Drive envelopes contain `status`, `data_kind`, `data`, `provider_errors` and `requests` by provider and total. Keep usable route data on `partial`. Check the plan's `feasible`, `infeasible` or `insufficient_data` outcome and its issues even on HTTP 200. Display routing attribution and UTC retrieval times with cache flags. Registry status describes a listing. Historical matches describe archived activity. Neither supplies live port availability.

The calculator estimates range to empty from the starting charge with `starting_usable_range_km`. The trip's `starting_range_km` keeps the configured reserve. To estimate a recharge from the starting percentage, send `target_soc_percent` in place of `battery_kwh`. A target at or below the starting charge adds zero energy. Missing charger power or price produces an unknown duration or cost when charging is needed. The reserve shortfall describes the modeled journey and is independent of the selected recharge target.

The Trip Planner at `/drive/trips` uses the local vehicle presets and submits a single itinerary request when the user chooses **Plan journey**. `plan.endpoints` contains the resolved origin and destination. `plan.reference_route` is the original road route, while each returned itinerary carries the geometry used to validate that itinerary, including its stops. Draw the selected itinerary geometry when available. A reference-only result can display the returned reference road route. The journey duration is driving time plus charging time. The ranking score also includes the detour penalty.

`charging_candidates` contains the compatible, timed candidates admitted to the planner's road matrix. `charging_stations` retains the registry rows for recommended stops across all returned alternatives. `plan.registry_sources` reports the retrieval time and cache flag for each successful corridor lookup. The backend estimates cost from supported registry tariffs and reports unknown costs as null. The itinerary request accepts no custom rate or station power override. The maximum charging power on the vehicle applies alongside the station's published compatible power.

The request `{"vehicle":"compact","distance_m":125000}` returns this calculation.

```json
{
  "data_kind": "vehicle_estimate",
  "trip": {
    "distance_m": 125000.0, "driving_energy_kwh": 21.25,
    "starting_battery_kwh": 40.0, "reserve_kwh": 5.0,
    "starting_range_km": 205.8823529411765, "preferred_limit_range_km": 205.8823529411765,
    "no_stop_arrival_soc_percent": 37.5, "reserve_shortfall_kwh": 0.0, "no_stop_feasible": true
  },
  "charging": null
}
```

## Intelligence and Engineering tables

All rows below use GET. A page contains `dataset`, `data_kind`, `content_id`, `coverage`, `rows`, `limit`, `offset` and `next_offset`. The row schema names below are OpenAPI components. Follow `next_offset` with the same filters until null, which also occurs at the offset ceiling. Use date windows for longer series. Limit defaults to 50 and accepts 1–500. Offset accepts 0–100000.

| Path | Row schema | Common filters |
| --- | --- | --- |
| `/intelligence/overview` | OverviewRow | Archive totals |
| `/intelligence/demand/daily` | DailyDemandRow | Date range on start_date |
| `/intelligence/demand/hourly` | HourlyArrivalsRow | start_hour |
| `/intelligence/stations` | StationsRow | station_id, site_id, city, geo_eligible, bounds |
| `/intelligence/stations/monthly` | StationMonthlyRow | station_id, period_start range |
| `/intelligence/geography/sites` | SitesRow | site_id, bounds |
| `/intelligence/occupancy/hourly` | OccupancyHourlyRow | scope, station_id, local_hour, local_date range |
| `/intelligence/occupancy/profiles` | ActivityProfilesRow | scope, station_id, season, weekday, hour |
| `/intelligence/network/evolution` | NetworkEvolutionRow | period_grain month/year, period_start range |
| `/intelligence/anomalies` | AnomaliesRow | metric, classification, start_date range |
| `/intelligence/forecasts/holdout` | ForecastPredictionsRow | prediction_target, model, recommended, target_date range |
| `/intelligence/forecasts/cutoff` | ForecastCutoffRow | prediction_target, model, target_date range |
| `/intelligence/sustainability` | SustainabilityRow | Source-reported coverage |
| `/intelligence/revenue` | RevenueRow | currency_status, currency |
| `/engineering/benchmarks/trials` | BenchmarkTrialsRow | engine, dataset_size, warmup, trial |
| `/engineering/benchmarks/summary` | BenchmarkSummaryRow | engine, dataset_size |
| `/engineering/data-quality` | DataQualityRow | metric |
| `/engineering/ml-evaluation` | ForecastMetricsRow | prediction_target, model, evaluation validation/test |

Use up to eight repeated `filter=field=value` parameters on distinct scalar columns. Values support `true`, `false`, and `null`. The same scalar columns support `sort` with optional `descending=true`. Date ranges use inclusive `date_from` and `date_to` in YYYY-MM-DD. Repeat `bounds` in west, south, east, north order. For example, GET `/intelligence/occupancy/hourly?filter=scope%3Dnetwork&date_from=2019-10-01&limit=1` yields this first row.

```json
{"scope":"network","station_id":null,"hour_epoch":1569913200,"local_date":"2019-10-01","local_hour":0,"utc_offset_minutes":-420,"occupied_port_seconds":1020,"peak_occupied_ports":1,"average_observed_occupied_ports":0.2833333333333333}
```

The archive spans 2011-07-29 through 2020-12-31 in America/Los_Angeles. Hours use 0–23 and weekdays use Monday 1 through Sunday 7. Use UTC epoch seconds and the signed offset to distinguish repeated local hours. Historical occupancy includes connected idle time and records positive occupancy hours. Keep missing observations distinct from measured zero. Forecasts use `sessions` or `energy_kwh`. Holdout actuals are observed values paired with model estimates. The cutoff forecast for 2021-01-01 uses the 2020-12-31 origin.

Station Explorer requests `scope=station`, `season=all` and the selected archive `station_id` from `/intelligence/occupancy/profiles`. It checks the profile snapshot against the station directory and uses valid connected-session counts to weight the published duration averages. Registry details already include historical matching results and, when available, site-level summary and hourly figures. An archive device profile and a matched site profile can describe different sets of sessions. The heatmap distinguishes missing or insufficiently sampled periods from observed zero activity.

## Comparisons, decisions and engineering evidence

| Method and path | Input | Output |
| --- | --- | --- |
| GET `/intelligence/stations/compare` | Repeat station_id for 2–10 distinct opaque archive IDs | `StationComparison` with stations and missing_station_ids |
| GET `/intelligence/infrastructure/baselines` | None | `BaselineResponse` with observed annual baselines |
| GET or POST `/intelligence/infrastructure/rankings` | limit, offset. POST accepts `RankingRequest` with weights, evidence, perturbation and top_k | `RankingResponse` with assessment and candidate page |
| POST `/intelligence/infrastructure/simulations` | `StudyRequest` | `SimulationResponse` with hypothetical scenarios and observed baseline |
| POST `/intelligence/infrastructure/reports/{report_format}` | Same study, format json/csv/pdf | Attachment with Content-Disposition, parse errors as JSON |
| GET `/engineering/spark/optimization` | None | `SparkOptimization` with format, cache and partition timings |
| GET `/engineering/reconciliation` | None | `Reconciliation` with verified counts and totals |
| GET `/engineering/provenance` | None | `SnapshotStatus` with archive, UTC export time, content ID, dataset sources, schemas, rows and SHA-256 |

The study takes a baseline year, capacity, 1–30 uniquely named scenarios, and optional economics, emissions, stress and ranking inputs. Preserve `distinct_observed_ports`, assumed `existing_ports`, and modeled ports separately. Rank scores are exploratory. Scenario results cap served demand at the utilization target. Payback uses incremental operating margin. [Editable example study](../decision_support/example_study.json)

Decimal table measurements arrive as strings. Preserve precision for aggregation. Energy uses kWh, power kW, travel distances meters, search radii miles, and durations seconds unless otherwise suffixed. Battery state of charge uses percent and utilization targets use fractions. Keep historical fees grouped by currency and coverage. Scenario money follows the submitted currency. Environmental estimates use reported kg and US gallons or model-specific kg CO2e. Use matching `content_id` values when combining analytical results.
