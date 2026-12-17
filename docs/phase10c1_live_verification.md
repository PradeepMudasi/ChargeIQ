# ChargeIQ controlled provider check

Phase 10C.1 prepared the procedure and made zero live attempts. Phase 10C.2 executed the approved run and used all five attempts. A new run requires fresh approval. [Live results](phase10c2_verification.md)

## Evidence and open questions

The earlier San Francisco to San Jose route measured 77,480.9 m. The two-mile AFDC query reported 2,980 matches and returned five records. A waypoint route measured 80,907.6 m, but the saved totals alone cannot verify segment fields or reserves. The saved station summaries for Rinconada Library (397996) and Hotel Buchanan (113334) lack raw coordinate fields. The original registry response might have contained coordinates. Search centers and geocoder results cannot substitute for them. [Earlier five-attempt proposal](phase9b3_live_verification.md) · [Phase 9B.1 evidence](../outputs/phase9b1_integration_report.md) · [Coordinate audit](../outputs/phase9b3_coordinate_audit.md)

## Proposed run

Use a fresh local process and one instance each of `NlrClient` and `OrsClient` with `attempts=1`, `cache_seconds=0`, a finite socket timeout and the existing redirect block. Supply these clients to `AnalyticalService.transportation`. Use one shared `RequestBudget(5, nlr=2, ors=3)` for both `details` and `plan`. The HTTP API gives each operation a fresh larger budget, so run the approved check through the Python service. Use the existing credential loader. Keep network and request debug logging off.

Before any request, verify the local catalog, both credential-presence flags, zero initial attempt counts and the selected vehicle settings. Use the prior public city coordinates in longitude, latitude order, San Francisco `[-122.431272, 37.778008]` to San Jose `[-121.883844, 37.354559]`. Skip geocoding. Use the compact preset with an explicitly assumed 32% initial charge, 10% reserve, 50 kWh usable capacity and 170 Wh/km consumption. The resulting 64.71 km reserve-protected range is shorter than the earlier reference trip. This tests a low-charge scenario.

Pass `PlanOptions(corridor_sections=1, corridor_miles=2, records_per_section=100, max_candidates=20, max_stops=1, alternatives=0, max_validations=1)`. Call `details` once, then `plan` once if the evidence and budget permit. Steps 2–5 happen within that one plan. Do not issue them a second time manually.

| Maximum attempt | Provider operation | What it verifies |
| ---: | --- | --- |
| 1 | NLR details for AFDC 397996 | Capture each raw coordinate's presence and type before normalization, then compare numeric values and axis order. Check identity, confidence, ambiguity and archive labels through local historical matching. |
| 2 | ORS directions between the city coordinates | Check GeoJSON geometry, distance in meters, duration in seconds and the vehicle's reserve shortfall. Stop the journey if direct travel is feasible. |
| 3 | NLR along the returned road geometry | Compare total and returned counts. Record truncation, duplicate IDs, coordinate coverage, proximity in miles, public access, restrictions, status, connector compatibility and usable power evidence. |
| 4 | ORS directed distance and duration matrix | Check dimensions for origin, eligible candidates and destination. Verify units, null cells, directionality and a candidate path that can meet reserve. |
| 5 | ORS directions through one shortlisted charging waypoint | Check two ordered segments against summary distance and duration using the existing 0.11 per-segment rounding tolerance in meters and seconds. Recompute leg energy, arrival reserves, charge target, charging time and optional cost through the planner. |

Count every outbound attempt before opening the connection, including DNS failures, timeouts, failed responses and retries. Check the ledger after details and after the plan. Stop on any failed operation or exhausted provider allowance. Use the existing single-section and single-validation bounds so a failed lookup has no alternate branch. Stop early when coordinates, equipment or road evidence cannot support the next step. Leave spare attempts unused. Any additional trip or retry requires fresh approval.

For the detail check, observe the parsed raw AFDC object in memory within the same response handling step. Retain only station ID, coordinate categories (absent, null, numeric or invalid), public station coordinates when numeric, normalization agreement, and historical match outcome. For the trip, record sanitized counts, units, issues, attempt ledger, leg totals, reserves and feasibility. Exclude headers, URLs, response bodies, contact information and credentials.

## Limits

One detail response cannot establish what the earlier response contained. The bounded corridor sample cannot establish exhaustive coverage or pagination. Sparse power or access metadata can prevent a recommendation. A missing feasible path within this search leaves other candidates and multi-stop routes untested. Even a successful check establishes modeled feasibility for one route and assumed vehicle. Charger availability, queues, actual power, current prices and on-site access remain unknown.
