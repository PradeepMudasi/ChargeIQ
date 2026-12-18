# Phase 11B.2B Forecasting and Advanced Analytics

The four workspaces use the local FastAPI serving snapshot. Phase 11B.2A navigation now shows a second group for the advanced views. The existing `/intelligence/revenue` address redirects to Sustainability & recorded economics.

## Workspaces and endpoints

Endpoint paths are relative to `/api/v1`.

| Workspace | What shipped | Analytical reads |
| --- | --- | --- |
| Forecasting | 2020 actuals and forecasts, target and model selection, signed residuals, validation and held-out scorecards, baseline comparisons, a historical cutoff forecast, and methodology | `/intelligence/forecasts/holdout`, `/intelligence/forecasts/cutoff`, `/engineering/ml-evaluation` |
| Network evolution | Monthly and yearly active and first-observed devices and ports, archive boundary indicators, charging activity and published year-over-year changes, period comparison, and site observation dates | `/intelligence/network/evolution`, `/intelligence/overview`, `/intelligence/geography/sites` |
| Anomaly detection | Historical reference and observed daily timelines with highlighted spikes and drops, target, date and class filters, searchable records, and a selected observation with deviation, robust score, MAD, and reference sample dates | `/intelligence/anomalies` |
| Sustainability & recorded economics | Archive-wide energy and source-estimated savings, estimate coverage, currency-specific fee totals and coverage, annual energy trends, and device-level energy comparison | `/intelligence/overview`, `/intelligence/sustainability`, `/intelligence/revenue`, `/intelligence/network/evolution`, `/intelligence/stations` |

The views reuse Phase 11B.2A typography, metrics, filters, tables, loading and failure states, provenance disclosure, and abortable typed queries. The lazy Canvas chart adds signed axes, dashed reference lines, anomaly markers, and coordinated pointer and keyboard inspection. The provenance disclosure uses `/engineering/provenance`. Browser verification also checks `/ready`.

## Numerical reconciliation

All reference checks matched the live local snapshot. All 24 served forecast evaluation rows matched the corrected CSV for the scored counts, recommendation flags, and published metrics. Engineering reconciliation returned `reconciled` for 4,392 holdout rows, two cutoff rows, one sustainability row, and five fee groups. The tables below round forecast errors and historical point forecasts to three decimals. [Corrected forecast scorecard](../outputs/forecast_model_comparison.csv) · [Forecasting methods](forecasting_pipeline.md) · [Network and anomaly evidence](advanced_analytics.md) · [Hive publication](../outputs/hive_report.txt)

| Target | Selected by corrected validation | 2020 held-out MAE | Seasonal baseline MAE | Change relative to baseline |
| --- | --- | ---: | ---: | --- |
| Daily delivered energy | Ridge Linear Regression | 113.391 kWh | 130.913 kWh | 13.38% lower MAE |
| Daily sessions | Random Forest | 16.934 sessions | 11.164 sessions | 51.68% higher MAE |

The published validation scorecard pools 729 scored dates from expanding 2018 and 2019 folds. The locked test scorecard scores 366 dates in 2020. The historical January 1, 2021 cutoff forecasts were **303.507 kWh** and **29.141 sessions**, using an origin at the close of December 31, 2020 Pacific time.

| Network period | Observed active devices | Observed active ports | Sessions |
| --- | ---: | ---: | ---: |
| 2019 | 37 | 65 | 47,731 |
| 2020 | 49 | 76 | 20,097 |

| Anomaly target | Spikes | Drops |
| --- | ---: | ---: |
| Daily delivered energy | 100 | 115 |
| Daily sessions | 83 | 121 |

| Environmental or financial measure | Published value |
| --- | ---: |
| Source-estimated greenhouse gas savings | 930,927.336 kg |
| Source-estimated gasoline savings | 278,169.771 US gallons |
| Recorded comparable USD charging fees | USD 284,555.67 |
| Recorded comparable CAD charging fees | CAD 0.00 |
| Recorded comparable EUR charging fees | EUR 4.08 |
| Recorded comparable MXN charging fees | MXN 5.47 |
| Fee records with missing currency | 1,788 |

## Evidence limits

- Forecasts use corrected Phase 8 artifacts with availability-gated observations and complete labels at fitting and selection boundaries. The API publishes daily held-out predictions, aggregate validation metrics, and historical cutoff point forecasts. It has no validation trace, cutoff actual, or published prediction interval.
- Network counts measure observed infrastructure and archive activity. First and last observations describe dataset coverage. Installation, retirement, and installed capacity require independent evidence.
- Anomaly classes and deviations are statistical observations. Determining a cause requires independent evidence.
- Environmental and fee datasets have archive-wide scope. Delivered energy supports yearly and device-level views. Each comparable fee currency remains separate. Source estimates and fee records provide limited evidence about measured emissions, operator revenue, or profit.

## Changed files and run instructions

- `frontend/src/App.tsx` and `frontend/src/routes.ts` activate the workspace routes and the legacy fees redirect.
- `frontend/src/workspaces/intelligence/` contains the four new workspace modules, an advanced stylesheet, and the updates to the existing shell, chart, data reads, controls, and navigation styles.
- `frontend/tests/intelligence-advanced.spec.ts` exercises the real archive and captures visual evidence. `frontend/tests/cinematic.spec.ts` checks scene retention on the still-editorial Data and models route and the updated home navigation.

## Results

- All 54 frontend tests passed across two runs. The full suite passed 53 tests in 57.9 seconds, including the Drive and core Intelligence regressions and all eight advanced cases. The separate opt-in Phase 11B.2A recording test passed in 10.1 seconds, and its existing published recording was preserved byte for byte.
- TypeScript and the Vite production build passed. The four new workspace chunks range from 6.78 to 9.38 kB minified. The shared lazy chart is 4.58 kB minified and 2.29 kB gzipped. Vite retained the large-chunk warning for the existing 1,109.81 kB minified MapLibre bundle.
- Eight desktop and mobile screenshots and the Phase 11B.2B interaction recording were captured. This frontend-only phase required no Python regression run.

## Reproducing the verification

From `frontend`, with local FastAPI running with providers disabled, run the production build and tests.

```powershell
npm.cmd run build
$env:CHARGEIQ_TEST_LIVE_INTELLIGENCE = '1'
$env:CHARGEIQ_CAPTURE_ADVANCED = '1'
npm.cmd test -- --workers=2
```

The screenshots and recording are in [frontend/verification/phase11b2b](../frontend/verification/phase11b2b). The directory holds one desktop and one mobile PNG for each workspace and `advanced-intelligence-interactions.webm`.

The backend and analytical publications required no changes. The local FastAPI instance ran with NLR and ORS disabled. Advanced browser tests allow only local routes and reject Drive requests. Verification made zero external AFDC, NLR, ORS, or geocoding requests.
