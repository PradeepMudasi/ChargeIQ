# ChargeIQ Phase 9B.2 charging-stop planning

The planner extends the [Phase 9B.1 transport clients](transport_integration.md). It models battery use and charging, searches for feasible stopping sequences, and validates recommended legs against ORS driving directions. The CLI and Python planner default to a zero-attempt journey budget. A seeded provider cache in the same process can still satisfy lookups.

## Offline CLI

```powershell
python -B -m transport trip 100 --unit mi --vehicle compact --charge-kwh 18 --station-kw 150 --rate-usd-per-kwh 0.40
python -B -m transport plan --fixture tests/fixtures/phase9b2_journey.json --vehicle compact --corridor-sections 1 --max-stops 2 --request-limit 5 --nlr-limit 1 --ors-limit 4
python -B tests/test_planning.py
```

The fixture labels its stations, coordinates and roads as synthetic. Its opener replays provider-shaped responses in memory and has no network fallback. A plan without a fixture takes an origin and destination as place text or `longitude,latitude`. The Python entry point is `transport.planning.plan_journey`, which accepts existing clients, a vehicle, optional `PlanOptions` and a shared `RequestBudget`. Text locations use the first matching geocoder result. Explicit positive total and provider budgets are required to enable HTTP attempts for a normal journey. Both bounds apply to geocoding, initial directions, corridor discovery, the matrix, final route validation, and any retries. Cache hits consume zero attempts.

### Trip Planner demonstration

**Open offline demo** in the Trip Planner opens a schematic of the saved San Francisco–San Jose itinerary from the December 17 Phase 10C.2 verification. The Compact EV starts at 32%, stops at AFDC 236309 and reaches the 10% reserve at the destination. The recorded itinerary covers 77,576.7 m and has an unknown charging cost. The evidence preserves ordered leg distances, durations and battery estimates but omits the road coordinates and exact station location. The diagram shows the stop sequence and leg measurements without plotting roads or the station on a geographic map. The example runs without the API and opens only when explicitly selected. [Verification record](phase10c2_verification.md)

Regenerate the synthetic browser fixtures from the repository root with `python -B frontend/tests/generate-trip-fixtures.py` using an environment with the backend dependencies installed. The generator passes in-memory fixture openers to FastAPI's test client and blocks external connections. Playwright fulfills the test street style locally and aborts external tile requests.

Output includes a reference-trip energy estimate, ranked validated itineraries, issues, per-provider attempt counts and provider error codes. Exit code 0 means feasible, 3 means infeasible within a complete evaluated search under the configured bounds, and 4 means the available evidence is insufficient. Invalid input uses code 2. A feasible result can still flag incomplete candidate coverage or unvalidated alternatives. Each validated leg includes a Google Maps directions URL for navigation handoff. The receiving app may choose different roads, so its route can have different energy requirements.

## Vehicle configuration and formulas

Use `--vehicle compact`, `--vehicle touring`, or provide a JSON file with the fields below. The two examples are illustrative configurations. In a custom vehicle, the starting percentage and preferred charging ceiling must each be at least the reserve. Starting above the preferred ceiling is allowed. The ceiling limits charging at stops.

```json
{
  "usable_capacity_kwh": 50,
  "starting_soc_percent": 80,
  "reserve_soc_percent": 10,
  "consumption_wh_per_km": 170,
  "compatible_connectors": ["J1772", "J1772COMBO"],
  "max_charging_kw": 100,
  "charging_efficiency": 0.90,
  "preferred_limit_percent": 80
}
```

Connector codes follow AFDC, including `J1772COMBO` for CCS and `TESLA` for NACS. Consumption uses Wh/km and charging efficiency is a fraction. The trip CLI accepts meters, kilometers or miles and converts them to meters. One mile is 1,609.344 m.

| Estimate | Formula |
| --- | --- |
| Battery energy | Usable battery kWh × state of charge ÷ 100 |
| Driving energy | Routed meters ÷ 1,000 × consumption in Wh/km ÷ 1,000 |
| Range above reserve | max(0, battery kWh − reserve kWh) × 1,000 ÷ consumption in Wh/km |
| Arrival state of charge | 100 × (departure kWh − driving kWh) ÷ usable battery kWh |
| Electricity delivered | Battery kWh added ÷ charging efficiency |
| Charge duration | 3,600 × electricity delivered in kWh ÷ min(vehicle kW, published compatible connector kW) |
| Charge cost | Electricity delivered × known USD/kWh rate |

Only exact free-price text and simple USD energy-only tariffs produce a cost estimate. A dollar sign alone is interpreted as USD only for U.S. stations. Time-based, tiered and ambiguous tariffs remain unknown. A charging stop with unknown pricing keeps its original text and yields null total trip charging cost. Missing compatible connector power leaves charge duration unknown and excludes that station from timed recommendations. Port counts and operational status describe the registry. The planner has no live charger occupancy, outage, queue, price or operating-hours feed.

## Search and validation

1. Get an ORS reference route. If its arrival meets the reserve, return the no-stop itinerary without station discovery. Otherwise split the reference LineString into a bounded number of contiguous vertex groups with shared endpoints. Query each corridor group using the relevant AFDC connector filters and a per-group result limit.
2. Keep operational, public stations with explicit unrestricted access, known coordinates within the requested proximity, and compatible published connector power. Deduplicate across groups by station ID. Conflicting metadata excludes that ID. Select up to the candidate cap in round-robin group order.
3. Build one directed meter/second matrix for origin, candidates and destination. Expand simple paths in a priority queue with a hard stop and expansion cap. Prune legs that cannot meet reserve even with the best allowed departure charge. Treat null road distances or durations as incomplete evidence. For completed paths compute actual charge targets under the constant-power model, buying energy to reach the next equal-or-faster charger or destination when the preferred ceiling permits.
4. Shortlist paths by driving seconds + charging seconds + configurable detour penalty. The penalty uses positive extra road kilometers versus the reference route × seconds per kilometer (default 25). It represents a time-equivalent preference against detours. Charging price is reported separately.
5. Request one ORS directions response with per-waypoint segment distances for each finalist, within the validation and request caps. Recalculate reserve, charging and score from those segments, then rerank. An itinerary is eligible only after every leg passes reserve validation. Comparisons allow up to two floating-point units for arithmetic rounding. Any remaining insufficiency or truncation appears in the result.

Default search bounds are three corridor groups, 30 records per group, 20 matrix candidates, four stops, 2,000 label expansions and four route validations. The configurable hard caps are four groups, 100 records per group, 24 candidates, six stops, 10,000 expansions and 12 validations. Candidate or validation limits can exclude otherwise feasible alternatives. A truncated AFDC response is detected via `total_results` and returned length. Grouping improves coverage within the budget. Paging beyond the supplied results remains unverified.

When the Trip Planner reports both the station candidate and search limits, eligible stations were omitted from the matrix and unexpanded paths remained in the queue. If no itinerary passed road validation, the planner reports **Insufficient journey data**. A feasible itinerary may still exist among the omitted stations or paths.

Charging estimates use constant consumption, efficiency and power. They omit taper, shared equipment load, weather, terrain, traffic changes, parking or session fees, and waiting time. Confirm station access and operating hours before using a handoff. Live verification of the new segmented routing and planning workflow remains pending.
