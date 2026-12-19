# Phase 11C.1F verification

## Rollout

The approved Vehicle Calculator opening is now the shared in-flow layout for non-map workspaces. The desktop scene uses 54% of viewport height, with the functional surface overlapping the bottom fade by 2.4 rem. Intelligence and Engineering use their own desktop and mobile focal points from the scene registry. Titles occupy the darker side of the image. The functional workspace returns to its standard full content width below the opening.

Infrastructure Planning uses a 32% desktop opening and a shorter mobile crop. Station Explorer retains its viewport-height map and compact toolbar. Trip Planner retains its short masthead and existing map and route controls. Network Overview now scrolls with its opening using the same overlap as the other analytical workspaces.

| Workspace | Rollout status | Desktop evidence |
| --- | --- | --- |
| Station Explorer | Map-first, compact toolbar | [Screenshot](../frontend/verification/phase11c1f/desktop/station-explorer.png) |
| Trip Planner | Short masthead and existing map and journey layout | [Offline itinerary screenshot](../frontend/verification/phase11c1f/desktop/trip-planner.png) |
| Vehicle Calculator | Approved composition retained and shared | [Screenshot](../frontend/verification/phase11c1f/desktop/vehicle-calculator.png) |
| Network Overview | Full scrolling Intelligence opening | [Screenshot](../frontend/verification/phase11c1f/desktop/network-overview.png) |
| Demand Analytics | Full scrolling Intelligence opening | [Initial](../frontend/verification/phase11c1f/desktop/demand.png) · [Scrolled](../frontend/verification/phase11c1f/desktop/demand-scrolled.png) |
| Station Analytics | Full scrolling Intelligence opening | [Screenshot](../frontend/verification/phase11c1f/desktop/station-analytics.png) |
| Occupancy | Full scrolling Intelligence opening | [Screenshot](../frontend/verification/phase11c1f/desktop/occupancy.png) |
| Forecasting | Full scrolling Intelligence opening | [Initial](../frontend/verification/phase11c1f/desktop/forecasting.png) · [Scrolled](../frontend/verification/phase11c1f/desktop/forecasting-scrolled.png) |
| Network Evolution | Full scrolling Intelligence opening | [Screenshot](../frontend/verification/phase11c1f/desktop/network-evolution.png) |
| Anomalies | Full scrolling Intelligence opening | [Screenshot](../frontend/verification/phase11c1f/desktop/anomalies.png) |
| Sustainability | Full scrolling Intelligence opening | [Screenshot](../frontend/verification/phase11c1f/desktop/sustainability.png) |
| Infrastructure Planning | Compact scrolling opening above candidate map and evidence | [Screenshot](../frontend/verification/phase11c1f/desktop/infrastructure.png) |
| Scenario Simulator | Full scrolling Intelligence opening | [Screenshot](../frontend/verification/phase11c1f/desktop/simulator.png) |
| Reports | Full scrolling Intelligence opening | [Screenshot](../frontend/verification/phase11c1f/desktop/reports.png) |
| System Architecture | Full scrolling Engineering opening | [Initial](../frontend/verification/phase11c1f/desktop/architecture.png) · [Scrolled](../frontend/verification/phase11c1f/desktop/architecture-scrolled.png) |
| Benchmarks | Full scrolling Engineering opening | [Initial](../frontend/verification/phase11c1f/desktop/benchmarks.png) · [Scrolled](../frontend/verification/phase11c1f/desktop/benchmarks-scrolled.png) |
| Data and Models | Full scrolling Engineering opening | [Screenshot](../frontend/verification/phase11c1f/desktop/data-models.png) |

## Motion and refinement

Cross-section artwork transitions use the shared interruptible 620 ms crossfade. A new section coordinates its title, description, and functional surface with a 400 ms text reveal and a 600 ms surface entrance. Related workspaces reuse the mounted scene and skip a repeated entrance. Cinematic workspace images remain stationary within their opening as the page scrolls. The homepage keeps the approved media-progress timings of 10%, 25%, and 40% for the three navigation groups. Reduced motion bypasses visual transitions.

The Architecture connection arrows align with the selected component on desktop and stack vertically on mobile. The benchmark chart uses a slightly shorter plotting area. The exact-energy audit retains its existing single-line numeric treatment and passed the narrow viewport regression. Existing controls, chart interactions, and loading, retry and empty states continue to use shared components.

## Responsive review and evidence

The browser smoke pass exercised all 17 functional workspaces at 1440 × 900, 1366 × 768, and 390 × 844, plus Home at each width. It waited on a representative ready signal in each workspace and found zero horizontal overflow across the 54 route and viewport checks. The expanded mobile section menu remained clickable above the overlapping content, including its last item. [Mobile menu check](../frontend/verification/phase11c1f/mobile/infrastructure-section-menu.png) The cinematic regression additionally checks that the openings scroll away and that the map entrances stay compact.

Mobile evidence includes [Station Explorer](../frontend/verification/phase11c1f/mobile/station-explorer.png), [Trip Planner](../frontend/verification/phase11c1f/mobile/trip-planner.png), [Vehicle Calculator](../frontend/verification/phase11c1f/mobile/vehicle-calculator.png), [Network Overview](../frontend/verification/phase11c1f/mobile/network-overview.png), [Forecasting](../frontend/verification/phase11c1f/mobile/forecasting.png), [Infrastructure Planning](../frontend/verification/phase11c1f/mobile/infrastructure.png), and [System Architecture](../frontend/verification/phase11c1f/mobile/architecture.png). [19-second rollout recording](../frontend/verification/phase11c1f/workspace-demonstration.webm) · [Browser audit](../frontend/verification/phase11c1f/visual-audit.json)

## Build, tests and limits

The TypeScript and Vite production build passed. Vite reports the existing large MapLibre bundle warning. All **76 frontend tests passed**, including the four optional capture tests. The suite reused the running frontend and providers-disabled backend and served the production client in Playwright. The four opt-in recording tests write to the ignored verification folder for this phase.

There were zero live AFDC, NLR, ORS, geocoding, or external basemap transmissions. The suite intercepted map style and tile fixtures, and the smoke pass used the offline atlas and recorded trip example. The capture logged 181 local API responses, zero provider-route attempts, and nine street-style fetch attempts blocked before transmission. The illustrated photos retain their existing labels.

Visual review used Chrome on Windows with emulated mobile dimensions. Street navigation relied on mocked or offline verification. The full openings place some tables and charts below the first fold, which is why key analytical routes include scrolled screenshots. The existing Site Geography placeholder sits outside the 17 functional workspaces.

## Changed files

- `frontend/src/App.tsx` selects the full, compact, or existing map-first opening.
- `frontend/src/layouts/CinematicShell.tsx` coordinates workspace entrances on section entry.
- `frontend/src/scenes/registry.ts` defines section-specific focal positions.
- `frontend/src/scenes/SceneEngine.tsx` applies the focal positions and shared transitions.
- `frontend/src/styles.css` defines the shared scrolling composition and functional overlap.
- `frontend/src/workspaces/engineering/engineering.css` adjusts architecture connection alignment and benchmark chart spacing.
- `frontend/tests/cinematic.spec.ts` verifies the scrolling openings and compact map entrances.
