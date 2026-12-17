# ChargeIQ frontend · Phase 11A

## Start locally

Use Node.js 24 LTS and npm. From the repository root in PowerShell:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open `http://127.0.0.1:5173`. The homepage, scene controls, and temporary feature pages run without starting the backend. Phase 11A makes no API requests. To connect future feature work to the local API, start the backend using [the existing startup instructions](../docs/fastapi_backend.md) with `CHARGEIQ_ENABLE_PROVIDERS=0` and `CHARGEIQ_CORS_ORIGINS=http://127.0.0.1:5173`. The client defaults to `http://127.0.0.1:8000/api/v1`. Override it with `VITE_API_BASE_URL` when needed. Keep provider credentials on the backend.

## Production and browser checks

```powershell
npm.cmd run build
npm.cmd test
```

The browser tests require Google Chrome and start Vite's preview against the existing `dist` directory on port 4173. Tests exercise the supplied clip through its natural end and cover skip, replay, returning home, temporary routes, media failures, mobile layout, and reduced motion. The test browser blocks requests outside the preview origin.

To inspect the production output manually, run `npm.cmd run preview` and open `http://127.0.0.1:4173`. Deploy `dist` with an HTML fallback for client-side routes. Serve media with its correct MIME type and byte-range support.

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
- Future ECharts features can load charts within analytical routes and keep chart options separate from snapshot response types. Future MapLibre features can mount a map canvas and overlays inside the workspace route, manage the map lifecycle there, and select a tile source independently. Neither library or a tile provider is required in Phase 11A.

To regenerate the types after a backend schema change, run from the repository root with the backend dependencies available:

```powershell
python -B -c "import json; from pathlib import Path; from backend.app import app; schema=app.openapi(); schema['paths']={path.removeprefix('/api/v1'): operations for path, operations in schema['paths'].items()}; Path('frontend/.openapi.json').write_text(json.dumps(schema), encoding='utf-8')"
cd frontend
npm.cmd run api:types
```

## Scope

Feature pages are labeled placeholders. They display no analytical results. Feature-specific scenes, map layers, charts, and API-powered feature interactions remain for later phases.
