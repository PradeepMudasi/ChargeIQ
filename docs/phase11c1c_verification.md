# Phase 11C.1C verification

## Design and navigation

ChargeIQ now uses a carbon and graphite shell, warm ivory reading surfaces, quiet neutral labels, and amber for navigation selection and primary Drive actions. Burnt orange provides a darker emphasis on ivory. Teal, green, violet, and dashed or dotted marks remain where they carry analytical meaning. Manrope, compact title spacing, and tabular numerals connect the product entrance and workspaces. Shared control sizing, square-edged surfaces, and visible focus states keep navigation, settings, and analytical controls related without giving every view the same arrangement.

Home remains the central hub. It keeps the approved construction sequence, immediate workspace links, replay and skip, and the completed still on return. The wordmark, link alignment, opened Intelligence group, and focus and hover feedback were refined. The three workspace shells each link only to their own routes. Both the visible Home link and the ChargeIQ wordmark return to Home. The mobile section button exposes ordinary navigation links, marks the current route, closes on selection, and restores focus to the button when closed with Escape. Intelligence uses this disclosure at tablet widths as well.

Workspace titles and descriptions now share the cinematic surface with their section photograph. The photos occupy the right side of the masthead, with a dark left-side scrim for readable type and a compact chrome treatment for Station Explorer. Intelligence and Engineering images carry a visible illustrative label. The existing Home video, source PNGs, WebPs, and scene engine were reused. Existing URLs, including the revenue redirect and the Site geography placeholder, remain addressable.

## Workspace review

| Workspace | Change reviewed | Desktop evidence |
| --- | --- | --- |
| Home | Warm wordmark and controls, editorial headline treatment, aligned link groups, and immediately usable navigation during playback | [Screenshot](../frontend/verification/phase11c1c/desktop/home.png) |
| Station explorer | Compact map header, clearer archive and registry controls, selected marker ring, size-graded clusters, and a map key. Road paint improves contrast on compatible street layers. | [Screenshot](../frontend/verification/phase11c1c/desktop/station-explorer.png) |
| Trip planner | Compact journey setup, more prominent results and units, coordinated map and timeline color, and legible battery and reserve information | [Screenshot](../frontend/verification/phase11c1c/desktop/trip-planner.png) |
| Vehicle calculator | Balanced assumptions and result columns, aligned field labels, stronger range typography, and a clearer battery and reserve bar | [Screenshot](../frontend/verification/phase11c1c/desktop/vehicle-calculator.png) |
| Network overview | Sessions lead the archive summary, delivered energy reads 2,216,493.71 kWh, and coverage evidence retains 2,216,493.714656 kWh | [Screenshot](../frontend/verification/phase11c1c/desktop/network-overview.png) |
| Demand analytics | Larger trend plot, visible unit label, readable filters and axis marks, and a dedicated inspection strip | [Screenshot](../frontend/verification/phase11c1c/desktop/demand.png) |
| Station analytics | More readable directory rows, tabular values, improved comparison chart handling, and keyboard-scrollable tables | [Screenshot](../frontend/verification/phase11c1c/desktop/station-analytics.png) |
| Occupancy | Clearer connected-port chart and keyboard heatmap viewport, distinct sparse treatment, and readable period selection | [Screenshot](../frontend/verification/phase11c1c/desktop/occupancy.png) |
| Forecasting | Solid observed and dashed predicted series, distinct scorecard colors and verdicts, and a visible unfavorable sessions result. Cutoff and uncertainty explanations remain in the view. | [Screenshot](../frontend/verification/phase11c1c/desktop/forecasting.png) |
| Network evolution | Readable annual and monthly controls, distinct line and point series, and a clearer period comparison table | [Screenshot](../frontend/verification/phase11c1c/desktop/network-evolution.png) |
| Anomalies | Chart and selected-event evidence share a reading surface, with distinguishable spike and drop styles and historical reference values | [Screenshot](../frontend/verification/phase11c1c/desktop/anomalies.png) |
| Sustainability | Delivered energy leads the environmental evidence, with separate recorded-fee and coverage sections and preserved source-estimate labels | [Screenshot](../frontend/verification/phase11c1c/desktop/sustainability.png) |
| Infrastructure planning | A shorter candidate viewport, higher-contrast evidence states, and paired ranking and cell evidence. Weight, eligibility, and sensitivity controls retain their existing inputs. | [Screenshot](../frontend/verification/phase11c1c/desktop/infrastructure.png) |
| Scenario simulator | The compact observed baseline sits above editable assumptions and modeled outcomes. Capacity comparisons and economic estimates appear after explicit submission. | [Screenshot](../frontend/verification/phase11c1c/desktop/simulator.png) |
| Reports | Configuration and report outline sit side by side. PDF and CSV remain direct actions and the outline identifies incremental payback. | [Screenshot](../frontend/verification/phase11c1c/desktop/reports.png) |
| System architecture | Grouped, selectable component index and an inputs → selected component → outputs layout replace overlapping connection paths. Both historical and transportation views retain their direct relationships. | [Screenshot](../frontend/verification/phase11c1c/desktop/architecture.png) |
| Benchmarks | Shorter comparison chart with clearer units and controls. Published trial tables and local execution context remain available. | [Screenshot](../frontend/verification/phase11c1c/desktop/benchmarks.png) |
| Data and models | Exact energy has a dedicated single-line field, with readable data-quality totals, reconciliation, model and leakage evidence, and searchable provenance | [Screenshot](../frontend/verification/phase11c1c/desktop/data-models.png) |

## Motion and accessibility

The existing 620 ms scene transition, 1.75 s camera motion, and 400 ms title entrance remain interruptible. Link indicators and disclosure icons use 180 ms feedback. Charts use a short opacity and position reveal, with no per-number entrance. Map selection retains its existing reduced-motion-aware camera durations. The active Engineering component is indicated without continuously animated connectors.

The capture audit measured all 18 screens at desktop 1440 × 1000, laptop 1366 × 768, tablet 1024 × 768, and mobile 390 × 844. The regression suite also exercises the disclosure and exact technical value at 320 px. Checks included keyboard focus and Escape behavior, direct URLs and history, local workspace navigation, responsive control layouts, keyboard chart inspection, scoped scrolling in tables and heatmaps, reduced-motion playback, and the viewport-height Station Explorer map.

Mobile evidence covers [Home](../frontend/verification/phase11c1c/mobile/home.png), [Station explorer](../frontend/verification/phase11c1c/mobile/station-explorer.png), [Trip planner](../frontend/verification/phase11c1c/mobile/trip-planner.png), [Vehicle calculator](../frontend/verification/phase11c1c/mobile/vehicle-calculator.png), [Network overview](../frontend/verification/phase11c1c/mobile/network-overview.png), [Forecasting](../frontend/verification/phase11c1c/mobile/forecasting.png), [Infrastructure planning](../frontend/verification/phase11c1c/mobile/infrastructure.png), [Architecture](../frontend/verification/phase11c1c/mobile/architecture.png), [Benchmarks](../frontend/verification/phase11c1c/mobile/benchmarks.png), and [Data and models](../frontend/verification/phase11c1c/mobile/data-models.png). The 21-second [screen recording](../frontend/verification/phase11c1c/workspace-demonstration.webm) demonstrates Home playback, section transitions, map station selection and zoom, offline journey navigation, demand controls, and Engineering component selection.

## Verification results

- TypeScript and the Vite production build passed. Vite retained the existing large MapLibre chunk warning.
- All **74 frontend tests passed**, including the four opt-in recording cases. The suite ran against the existing frontend and providers-disabled backend. Playwright served the compiled client in its browser contexts and reused the live local origin for the API and media. The four opt-in capture cases were enabled and their output was routed to this phase’s ignored directory.
- Live AFDC, NLR, ORS, geocoding, and external basemap transmissions were all zero. Drive provider responses were mocked in the suite. Visual verification used archived station data, the recorded offline trip, the local analytical snapshot, and blocked external requests. The main capture logged 237 local API responses, zero provider-route attempts, and 14 blocked browser attempts to load the street style. [Visual request audit](../frontend/verification/phase11c1c/visual-audit.json)

Visual inspection used Windows Chrome with viewport emulation. Real mobile hardware and other browser engines were outside this run. Street-road paint applies only to matching transportation line layers in supported basemap styles. The offline atlas provides generalized geography. Site geography is still the pre-existing placeholder and is outside the 17 functional workspace captures.

## Modified files

- `docs/phase11c1c_verification.md`
- `frontend/playwright.config.ts`
- `frontend/src/App.tsx`
- `frontend/src/layouts/CinematicShell.tsx`
- `frontend/src/scenes/registry.ts`
- `frontend/src/styles.css`
- `frontend/src/workspaces/engineering/Architecture.tsx`
- `frontend/src/workspaces/engineering/DataModels.tsx`
- `frontend/src/workspaces/engineering/Engineering.tsx`
- `frontend/src/workspaces/engineering/engineering.css`
- `frontend/src/workspaces/intelligence/Intelligence.tsx`
- `frontend/src/workspaces/intelligence/Overview.tsx`
- `frontend/src/workspaces/intelligence/Plot.tsx`
- `frontend/src/workspaces/intelligence/advanced.css`
- `frontend/src/workspaces/intelligence/components.tsx`
- `frontend/src/workspaces/intelligence/intelligence.css`
- `frontend/src/workspaces/intelligence/planning/CandidateMap.tsx`
- `frontend/src/workspaces/intelligence/planning/Reports.tsx`
- `frontend/src/workspaces/intelligence/planning/planning.css`
- `frontend/src/workspaces/maps/useWorkspaceMap.ts`
- `frontend/src/workspaces/stations/StationExplorer.tsx`
- `frontend/src/workspaces/stations/StationMap.tsx`
- `frontend/src/workspaces/stations/station-explorer.css`
- `frontend/src/workspaces/trips/TripConfiguration.tsx`
- `frontend/src/workspaces/trips/TripMap.tsx`
- `frontend/src/workspaces/trips/TripPlanner.tsx`
- `frontend/src/workspaces/trips/trip-planner.css`
- `frontend/src/workspaces/vehicles/VehicleCalculator.tsx`
- `frontend/src/workspaces/vehicles/vehicle-calculator.css`
- `frontend/tests/built-frontend.ts`
- `frontend/tests/cinematic.spec.ts`
- `frontend/tests/engineering.spec.ts`
- `frontend/tests/intelligence-advanced.spec.ts`
- `frontend/tests/intelligence-planning.spec.ts`
- `frontend/tests/intelligence.spec.ts`
- `frontend/tests/serve-preview.ts`
- `frontend/tests/station-explorer.spec.ts`
- `frontend/tests/trip-planner.spec.ts`
- `frontend/tests/vehicle-calculator.spec.ts`
