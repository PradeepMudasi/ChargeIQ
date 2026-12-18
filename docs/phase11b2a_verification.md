# Phase 11B.2A Core Intelligence Analytics

The four Intelligence workspaces use the local FastAPI serving snapshot. The home page links directly to Network overview and Demand analytics. The workspace navigation links all four views. Infrastructure planning is listed under **More intelligence** on the home page.

## Workspaces and API reads

Endpoint paths below are relative to `/api/v1`.

| Workspace | Implemented views | Endpoints |
| --- | --- | --- |
| Network overview | Archive totals, annual session activity, reported technologies by device record, weekday and weekend totals, and historical findings | `/intelligence/overview`, `/intelligence/geography/sites`, `/intelligence/network/evolution`, `/intelligence/stations`, `/intelligence/occupancy/profiles` |
| Demand analytics | Daily, monthly, and yearly network trends, monthly and yearly device trends, sessions and energy, date and device filters, hourly and weekday patterns, and keyboard and pointer chart inspection | `/intelligence/demand/daily`, `/intelligence/demand/hourly`, `/intelligence/network/evolution`, `/intelligence/stations`, `/intelligence/stations/monthly`, `/intelligence/occupancy/profiles` |
| Station analytics | Searchable ranked directory, comparison of up to four records, observation dates, energy and duration means, observed ports, and archive deep links into Station Explorer | `/intelligence/stations`, `/intelligence/stations/compare`, `/intelligence/occupancy/profiles` |
| Occupancy analytics | Network and device timelines, archive and filtered peaks, seasonal weekday and hour heatmap, sample counts, and historical activity bands | `/intelligence/stations`, `/intelligence/occupancy/hourly`, `/intelligence/occupancy/profiles` |

The shared coverage disclosure reads `/engineering/provenance`. Verification also reads `/ready` and `/engineering/reconciliation`. Shared frontend code provides the workspace navigation, filters, metrics, chart panels, interactive legends, range and point inspection, status messages, responsive tables, and display formatting. The typed data layer uses the existing React Query cache and retry policy, passes abort signals through to FastAPI, and reads pages and comparison profiles sequentially.

## Reconciliation

| Measurement | Live local response |
| --- | ---: |
| Charging sessions | 259,411 |
| Delivered energy | 2,216,493.714656 kWh |
| Historical device records | 83 |
| Observed device-port pairs | 139 |
| Historical geographical sites | 13 |
| Daily groups | 3,444 |
| Hourly groups | 24 |
| Archive coverage | July 29, 2011 through December 31, 2020, Pacific time |
| Historical network peak | 45 simultaneously occupied ports |

All requested reconciliation values matched. The separate directory count of 45 distinct reported device names measures labels. A device identifier, a reported name, a geographical site, and a device-port pair each have a different grain.

## Data scope

- Network date filters apply to daily demand, its month and year rollups, and its weekday pattern. Device trend filters work at the month grain. Hour-of-day patterns cover each selected scope’s full observation period. Device weekday patterns use that same full period. Energy bucketed by arrival time measures the full delivered energy of those sessions.
- Occupancy timeline windows cover up to 93 days. The default spans the final 14 days of network archive coverage or the selected device’s observation dates. Weekday and hour profiles use the published all-season or seasonal sample across the archive. Missing hours and inadequately sampled profile cells retain distinct states. Time-specific utilization and live availability are outside the archive’s coverage.
- Connection and charging averages use their published valid-session counts. The serving profiles lack paired idle-duration evidence. Technology counts measure device records reporting each technology, with overlap where applicable.

## Files

- `frontend/src/workspaces/intelligence/` contains the four workspaces, shell, shared controls, typed reads and formatting, lazy Canvas chart, and workspace styles.
- `frontend/src/App.tsx` and `frontend/src/routes.ts` wire the routes and home navigation.
- `frontend/src/workspaces/stations/StationExplorer.tsx` opens an eligible archived record by stable ID.
- `frontend/tests/intelligence.spec.ts` covers the live analytical workflows and captures the visual evidence. `frontend/tests/cinematic.spec.ts` checks scene retention on the Forecasting editorial route.

The Canvas chart was chosen after npm registry access prevented installing ECharts. The renderer loads only when a chart has data. The backend, published datasets, and calculation and matching algorithms required no changes. Verification used a providers-disabled local FastAPI instance and issued zero external AFDC, NLR, ORS, or geocoding requests.

## Results

- All 46 frontend tests passed in 49.3 seconds. The run exercised the live totals, filters, zoom, metric switching, comparison, deep links, heatmap inspection, missing and insufficient observations, loading, failed API reads, retry, reduced motion, desktop and mobile layouts, and the existing Drive regressions.
- TypeScript and the Vite production build passed. The lazy chart bundle is 4.11 kB minified and 2.04 kB gzipped. Vite retained its large-chunk warning for the existing MapLibre bundle at 1,109.81 kB minified. The Python regression suite was outside this frontend-only run.
- Eight screenshots and the interaction recording were captured.

## Reproducing the verification

With the providers-disabled API running on port 8000, run the following from `frontend`.

```powershell
npm.cmd run build
$env:CHARGEIQ_TEST_LIVE_INTELLIGENCE = '1'
$env:CHARGEIQ_CAPTURE_INTELLIGENCE = '1'
npm.cmd test -- --workers=2
```

The captures are in [frontend/verification/phase11b2a](../frontend/verification/phase11b2a). The directory contains desktop and mobile PNGs for each workspace and the `intelligence-interactions.webm` recording.
