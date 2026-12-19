# ChargeIQ frontend

React and TypeScript workspaces for Drive, Intelligence, and Engineering. The routes share a cinematic shell and a typed FastAPI client. MapLibre is loaded on the routes that use maps, and analytical charts use a lazy Canvas renderer with a keyboard inspector.

## Start locally

Use Node.js 24 and Windows PowerShell. Start the backend on port 8000 with providers disabled and configure a local analytical snapshot for archive-backed workspaces. From the repository root:

```powershell
Set-Location frontend
npm.cmd ci
$env:VITE_MAP_STYLE_URL = '/__chargeiq_offline__.json'
npm.cmd run dev
```

Open `http://127.0.0.1:5173`. For the production build, use `npm.cmd run build` followed by `npm.cmd run preview` on port 4173. Both Vite servers proxy `/api/v1` to FastAPI on port 8000. A fresh checkout can render Home and open the bundled itinerary. The historical workspaces require a separately supplied snapshot. [Setup and artifact inventory](../docs/setup.md)

The [frontend environment example](.env.example) shows the local demo profile. `VITE_API_BASE_URL` overrides the same-origin API base at startup or build time. If it names a different origin, allow the exact frontend origin via `CHARGEIQ_CORS_ORIGINS` on the backend. Vite variables are public client configuration. Provider credentials belong exclusively on the backend.

## Offline and optional external features

Station Explorer starts with **Historical archive**. Search by station, city, or coordinates and inspect archived sessions, equipment and occupancy. The **External registry** tab uses provider endpoints only on explicit search or selection. Listing status and connector metadata remain distinct from current availability.

Trip Planner uses offline U.S. city suggestions and accepts place text or coordinates. **Open offline demo** displays the recorded schematic without an itinerary request. A new plan needs the providers enabled and configured. Vehicle Calculator uses the backend's provider-independent calculation endpoint. [Drive API](../docs/frontend_api.md#drive) · [Recorded itinerary](../docs/charging_stop_planning.md)

The usual street style is OpenFreeMap Dark. The example's missing same-origin style selects the bundled World Atlas/Natural Earth fallback without a request to OpenFreeMap. You can also switch to **Offline map** in the workspace. A custom `VITE_MAP_STYLE_URL` must allow the application's origin and carry appropriate attribution for its style and tile sources. The earlier `VITE_STATION_MAP_STYLE_URL` is still accepted as a fallback name. [Offline atlas source](https://github.com/topojson/world-atlas) · [Street-map provider](https://openfreemap.org/)

## Frontend code and validation

| Concern | Entry point |
| --- | --- |
| Routes and section navigation | [routes.ts](src/routes.ts), [CinematicShell.tsx](src/layouts/CinematicShell.tsx) |
| Compositions and video handoff | [SceneEngine.tsx](src/scenes/SceneEngine.tsx), [registry.ts](src/scenes/registry.ts), [styles.css](src/styles.css) |
| API types and query behavior | [client.ts](src/api/client.ts), [schema.ts](src/api/schema.ts) |
| Shared map and atlas | [useWorkspaceMap.ts](src/workspaces/maps/useWorkspaceMap.ts), [offlineStyle.ts](src/workspaces/maps/offlineStyle.ts) |
| Browser checks | [Playwright configuration](playwright.config.ts), [tests](tests/) |

The build runs TypeScript checks. Run `npm.cmd test` after building with Chrome installed. The default test setup launches the production preview. Use the existing `CHARGEIQ_TEST_BASE_URL` override to reuse a preview and set `CHARGEIQ_TEST_LIVE_INTELLIGENCE=1` with the providers-disabled backend and validated snapshot to enable local-API integration tests. Opt-in recording variables are defined by their respective suites. The full latest regression result is documented in the [performance and reliability audit](../docs/phase11c2b_verification.md).

The approved intro plays on the first Home visit per tab and can be replayed. Reduced motion uses the completed still. Navigation is keyboard-operable throughout. Local screenshot and recording outputs stay under ignored `frontend/verification/`. Selected portfolio screenshots live under [documentation assets](../docs/assets/screenshots/README.md).

If the backend contract changes, generate the API types from the application OpenAPI schema. From the repository root, use the Python environment containing backend requirements:

```powershell
python -B -c "import json; from pathlib import Path; from backend.app import app; schema=app.openapi(); schema['paths']={path.removeprefix('/api/v1'): operations for path, operations in schema['paths'].items()}; Path('frontend/.openapi.json').write_text(json.dumps(schema), encoding='utf-8')"
Set-Location frontend
npm.cmd run api:types
```
