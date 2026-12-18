# Phase 11B.2C Infrastructure Planning, Scenario Simulator and Reports

The eleven Intelligence views share grouped navigation, typography, chart legends and inspection, analytical tables, and reduced-motion behavior. Planning, Simulator and Reports load as separate frontend chunks. The candidate map reuses the Drive MapLibre basemap control and offline fallback.

## Functionality and API reads

All endpoint paths are relative to `/api/v1`.

| Workspace | Functionality | Endpoints |
| --- | --- | --- |
| Infrastructure planning | Synchronized map and directory selection, published cell centers and grid outlines, archived sites, eligibility and evidence flags, component and contribution breakdowns, explicit weight submission, evidence gates, reset, and case-by-case rank comparisons | GET and POST `/intelligence/infrastructure/rankings`, GET `/intelligence/geography/sites`, GET `/engineering/provenance` |
| Scenario simulator | Editable baseline and comparison scenarios, grouped capacity, economics, emissions and stress inputs, explicit submission, capacity and financial charts, and scenario-level outcomes | GET `/intelligence/infrastructure/baselines`, POST `/intelligence/infrastructure/simulations` |
| Reports | Independent scenario and ranking configuration selection, reviewable assumptions, a section outline, server-generated attachments, and download progress and failure feedback | GET `/intelligence/infrastructure/rankings`, POST `/intelligence/infrastructure/reports/{report_format}` for PDF and CSV |

The simulator loads the repository’s published Phase 9C example. A successful simulation or custom ranking stays available to Reports as users navigate between workspaces. Reloading the app clears the in-memory configuration. Reports sends the chosen study and ranking settings in its request body. A failed simulation or ranking request retains the last successful configuration. [Published study](../decision_support/example_study.json) · [API integration reference](frontend_api.md)

## Numerical reconciliation

The live default ranking reproduced **150 cells, 59 eligible, and 91 with insufficient evidence**. The lead cell was `400:0:-4` at **0.6774767999614939**. The default normalized dimensions were 25% demand, 25% occupancy, 20% distance, 10% scarcity, 10% growth, and 10% coverage. The demand-down sensitivity case moved `400:1:-3` to rank 1.

The unmodified 2019 study reproduced **47,731 recorded sessions**, **437,690.279 delivered kWh**, and **65 distinct observed historical ports**. The example assumes **55 existing ports**, 16 open hours per day, 7 delivered kW per port, a 65% utilization target, and 90% charging efficiency. The three growth scenarios use 2× demand, 1.10× duration, and 1.15× delivered energy per session.

| Growth scenario | Expected sessions | Served at target | Assumed available ports | Required ports | Port shortfall | Installation | Incremental payback |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Existing capacity | 95,462 | 84,486.57 | 55 | 63 | 8 | USD 0 | Unavailable |
| Add 12 ports | 95,462 | 95,462 | 67 | 63 | 0 | USD 154,000 | 11.44 years |
| Add 24 ports | 95,462 | 95,462 | 79 | 63 | 0 | USD 298,000 | 31.17 years |

The growth stress cases reproduced **54 to 72 required ports**. No discrepancy was found against the published reference. [Phase 9C evidence](../outputs/phase9c_verification_report.md)

## Download verification

Playwright used a separate verification configuration with **56 assumed existing ports**, the renamed **Configured growth** scenario, and a custom demand weight. A browser download test checked the PDF and CSV MIME types and the server filenames. The PDF text included the custom scenario, the 56 assumed ports, the normalized demand weight, the 95,462 sessions served and the USD 154,000 installation outlay. CSV fields matched the simulation response for modeled and required ports, served sessions, payback, and the customized ranking response for normalized demand weight. All four PDF pages were rendered with the Windows PDF renderer and visually checked. The final downloaded PDF renders matched the reviewed pages byte for byte.

## Evidence and scope

- The map reconstructs the published lattice from the API’s cell IDs and actual neighboring centroids. It shows archived site locations separately. The grid represents the assessment, while the evidence catchments overlap and their demand totals must remain separate.
- Observed historical ports and assumed service capacity have separate fields. The model estimates service at a planning target with simplified demand and port behavior. The scenarios provide neither physical service limits nor queue forecasts.
- The existing report renderer labels its incremental operating-margin comparison as simple payback. CSV retains the existing `simple_payback_years` metric. The simulator labels the same quantity incremental payback and explains unavailable values.
- Operating expenses use the existing itemized electricity and maintenance results for the modeled horizon. Partial archive years retain that shorter expense horizon. Stress cases are deterministic and economic and environmental results use hypothetical assumptions.
- The PDF summarizes the assessment and forecast comparisons. CSV provides the complete analytical rows. Report sections follow the existing backend templates.

## Files and reproduction

- `frontend/src/workspaces/intelligence/planning/` contains the three workspaces, candidate map, form and review controls, typed data reads and submissions, session context, and styles.
- `frontend/src/App.tsx`, `frontend/src/routes.ts`, `frontend/src/workspaces/intelligence/Intelligence.tsx`, and `frontend/src/workspaces/intelligence/components.tsx` wire the routes, group the navigation, and retain in-session configurations.
- `frontend/tests/intelligence-planning.spec.ts` provides live archive verification and captures. `frontend/tests/intelligence-advanced.spec.ts` verifies the expanded eleven-link navigation.

## Results

- All 62 frontend tests passed across two runs. The full suite passed 60 tests, including the eight Phase 11B.2C cases and the Drive and Intelligence regressions. The two opt-in prior-phase recording tests passed separately, and their previously captured files were preserved.
- TypeScript and the Vite production build passed. The planning map loads its 4.19 kB workspace code lazily and shares the existing MapLibre bundle. Vite retained a large-chunk warning for that 1,105.18 kB minified shared bundle. The new planning, simulator, and report view chunks were 12.36, 16.64, and 5.74 kB minified respectively.
- Captured six desktop and mobile screenshots, the interaction recording, and the verified PDF and CSV. There was no backend code change requiring a Python regression run.

## Reproducing the checks

With providers-disabled FastAPI on port 8000, run the following from `frontend`.

```powershell
npm.cmd run build
$env:CHARGEIQ_TEST_LIVE_INTELLIGENCE = '1'
$env:CHARGEIQ_CAPTURE_PLANNING = '1'
npm.cmd test -- --workers=2
```

The six workspace screenshots, interaction recording, and verified downloads are in [frontend/verification/phase11b2c](../frontend/verification/phase11b2c). Automated browser runs blocked external map resources and used the offline basemap. The implementation and verification made zero external AFDC, NLR, ORS, or geocoding requests. Backend code and validated datasets required no changes.
