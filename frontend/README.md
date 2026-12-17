# ChargeIQ frontend

## Start locally

Use Node.js 24 LTS and npm. From the repository root in PowerShell:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open `http://127.0.0.1:5173`. The homepage, scene controls, and temporary feature pages run without the backend. For **Station explorer**, start FastAPI using [the existing startup instructions](../docs/fastapi_backend.md) with `CHARGEIQ_ENABLE_PROVIDERS=0` and `CHARGEIQ_CORS_ORIGINS=http://127.0.0.1:5173`. The browser defaults to `http://127.0.0.1:8000/api/v1`. Override it with `VITE_API_BASE_URL` when needed. Keep provider credentials on the backend.

## Production and browser checks

```powershell
npm.cmd run build
npm.cmd test
```

The browser tests require Google Chrome and start Vite's preview against the existing `dist` directory on port 4173. They cover cinematic playback and navigation, plus Station Explorer search, filtering, map interaction, details, and provider failures. Station fixtures intercept the local API URLs, and test browsers block external requests.

To inspect the production output manually, run `npm.cmd run preview` and open `http://127.0.0.1:4173`. Deploy `dist` with an HTML fallback for client-side routes. Serve media with its correct MIME type and byte-range support.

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

Station Explorer is functional. Other feature pages remain labeled placeholders, including Trip Planner and Vehicle Calculator.
