# ChargeIQ frontend

## Start locally

Use Node.js 24 LTS and npm. From the repository root in PowerShell:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open `http://127.0.0.1:5173`. The homepage runs without the backend. For Station Explorer and Trip Planner, start FastAPI on `127.0.0.1:8000` using the [backend startup instructions](../docs/fastapi_backend.md). Set `CHARGEIQ_ENABLE_PROVIDERS=0` to run locally without provider calls. Vite forwards the browser's same-origin `/api/v1` requests to FastAPI. The default proxy setup requires no FastAPI CORS configuration.

`VITE_API_BASE_URL` overrides the browser API base at dev startup or build time. Remove an old absolute localhost override to use the development proxy. For an absolute cross-origin API URL, add the exact frontend origin, including scheme, hostname and port, to `CHARGEIQ_CORS_ORIGINS` before starting FastAPI. Keep provider credentials on the backend.

If `/docs` loads but `/docs/swagger-ui-bundle.js` returns 500 with `PackageNotFoundError: swagger-ui-py`, verify the Python executable that launched FastAPI. Run `<backend-python> -c "from importlib.metadata import version; print(version('swagger-ui-py'))"`. The package is required for the locally bundled Swagger assets. Start FastAPI with the existing project environment that contains the pinned backend requirements. A successful `pip check` checks installed distributions in the selected environment, while the asset route explicitly requires this distribution.

## Production and browser checks

```powershell
npm.cmd run build
npm.cmd test
```

The browser tests require Google Chrome and start Vite's preview against the existing `dist` directory on port 4173. Fixture tests intercept same-origin API paths and block external tile requests.

To inspect the production output locally, run `npm.cmd run preview` and open `http://127.0.0.1:4173`. Preview uses the same FastAPI proxy as dev. With providers disabled, verify that Station Explorer loads the historical archive, Trip Planner loads vehicle presets, and an explicit registry search or journey submission displays the provider-disabled state. In DevTools, these requests should use the frontend origin and the `/api/v1` prefix. For hosted `dist`, configure the production host to forward `/api/v1` to FastAPI, or build with an explicit `VITE_API_BASE_URL` and the corresponding backend CORS configuration. Provide an HTML fallback for client-side routes and serve media with MIME type and byte-range support.

## Location suggestions

Trip Planner starts with San Francisco, CA and San Jose, CA. Its swap control and example journeys update the form without submitting it. Both Drive workspaces share keyboard-accessible offline suggestions from a curated subset of U.S. places, using city names and postal abbreviations. Users can still enter addresses or coordinates directly. The archive matches a selected city's name and state. [U.S. Census Bureau Places Gazetteer reference](https://www.census.gov/geographies/reference-files/2024/geo/gazetter-file.html)

Full street-address suggestions would require an approved provider-backed mode. HeiGIT documents authenticated `GET /pelias/v1/autocomplete` and asks clients to throttle requests. After approval, add a backend autocomplete endpoint that keeps the key server-side, respects the account quota and terms, and requests address results. Debounce input, cancel superseded requests, and use the selected result's returned coordinates on explicit submission. Address coverage depends on the provider's index. The existing one-shot geocode endpoint remains separate. [HeiGIT Pelias documentation](https://playground.heigit.org/) · [HeiGIT account plans](https://account.heigit.org/info/plans)

## Station Explorer

The [Station Explorer](/drive/stations) starts in **Historical archive**. It reads geocoded rows from `GET /intelligence/stations`. Search by archived station or city text, or enter `longitude, latitude` and a radius. **Use map center** copies the map's current coordinates into the form. Archive filters use observed connector and technology values. Archive records describe past observations and require the local serving snapshot.

**External registry** submits explicit searches to `POST /drive/stations/nearby` and loads `GET /drive/stations/{station_id}` after the user selects a listing. Place text requires the backend geocoder as well as the registry. Coordinate searches require only the registry. Filters use the backend connector and charging level codes. A selected vehicle preset limits the returned list to reported connector matches. Connector and charging level filters operate at listing level, so they cannot confirm a particular port's connector and speed. Registry labels and separately identified archive matches do not establish live availability, pricing, or charging speed.

### Basemap provider and configuration

**Street map** uses OpenFreeMap Dark by default. The public instance permits personal and commercial use without registration, an API key, a subscription, or a published request quota. It has no SLA. Keep OpenMapTiles and OpenStreetMap attribution visible. ChargeIQ displays the provider's style-source attribution in the map and makes no offline downloads or tile prefetches. OpenFreeMap restricts automated collection and sets limits for explicitly initiated offline downloads. [OpenFreeMap usage and attribution](https://openfreemap.org/) · [Terms of service](https://openfreemap.org/tos/)

CARTO Dark Matter requires a CARTO-issued key even on its free tiers. The free monthly limits are 5 million requests for non-commercial use and 1 million for commercial use. CARTO requires visible CARTO and OpenStreetMap credit and restricts bulk extraction, server-side proxying and caching, and real-time navigation. [CARTO Basemaps Terms](https://carto.com/legal/basemap-terms/)

**Offline map** uses bundled Natural Earth land and boundaries with a coordinate grid. It has no street-level detail. Choose it manually using **Basemap**, or let the workspace switch after a street-map resource fails, the browser goes offline, or the first street view times out. Select **Street map** to retry. Switching retains the camera, markers, and selected station. Archive search still requires local FastAPI and the snapshot. [World Atlas source and license](https://github.com/topojson/world-atlas)

Set `VITE_MAP_STYLE_URL` before starting Vite or building to override the street style. The earlier `VITE_STATION_MAP_STYLE_URL` works as a fallback configuration name. Use a MapLibre style JSON with attribution for every source and verify the provider's terms and CORS for the style, tiles, sprites, and glyphs. [MapLibre style sources](https://maplibre.org/maplibre-style-spec/sources/)

The verification screenshot uses the local archive with station providers disabled. [Desktop street map](verification/station-explorer-street-desktop.png)

## Replace a scene

1. Put the new video and still image under `public/scenes/`. The homepage uses `public/scenes/home/construction.mp4` and `public/scenes/home/final.jpg`.
2. Update paths and desktop/mobile positioning in [the scene registry](src/scenes/registry.ts), or keep the same filenames. The same crop applies to both media layers. For a visually continuous handoff, export the still from the clip's completed frame and keep the same aspect ratio and color treatment.
3. Adjust `fadeSeconds` for the handoff and `preload` for the selected clip as needed. The engine loads the active still alongside its clip, holds the video's last frame while the still decodes, and starts the fade from the browser's `ended` event. The fade duration controls only the visual transition.
4. Use **Replay scene** to check both desktop and mobile crops. To recheck first-visit autoplay, open a fresh private window or remove the `chargeiq.home-intro-seen` entry from session storage.

The intro plays once per tab session after it completes, is skipped, or falls back. With reduced motion, the homepage presents the still without requesting the clip. Playback failure reveals navigation over the still, or over a graphite fallback if both assets are unavailable. A missing still leaves the completed video frame visible while that playback remains mounted.

## Frontend structure

- [Feature routes](src/routes.ts) are shared by the homepage navigation and router. Cinematic pages reuse the persistent scene and editorial shell. Map routes reserve a separate viewport workspace with its own lazy entry point.
- [Theme and layout](src/styles.css) define Tailwind design tokens, responsive crops, and shared interaction styles.
- [API client](src/api/client.ts) uses generated OpenAPI types, normalizes error envelopes, and supplies the shared TanStack Query defaults. Pass TanStack Query's abort signal to reads. Keep provider operations behind explicit user actions and avoid retrying mutations automatically.
- [Station Explorer](src/workspaces/stations/StationExplorer.tsx) owns its query and filter state. The shared [map workspace hook](src/workspaces/maps/useWorkspaceMap.ts) manages MapLibre, its same-origin worker, the camera, and basemap switching. Features register interactions once with `configureMap` and reattach feature layers after each style swap with `installOverlays`. Trip Planner can use those hooks for route geometry and charging stops. Future ECharts features can load charts within analytical routes and keep chart options separate from snapshot response types.

To regenerate the types after a backend schema change, run from the repository root with the backend dependencies available:

```powershell
python -B -c "import json; from pathlib import Path; from backend.app import app; schema=app.openapi(); schema['paths']={path.removeprefix('/api/v1'): operations for path, operations in schema['paths'].items()}; Path('frontend/.openapi.json').write_text(json.dumps(schema), encoding='utf-8')"
cd frontend
npm.cmd run api:types
```

## Scope

Station Explorer and Trip Planner are functional. Vehicle Calculator remains a placeholder.
