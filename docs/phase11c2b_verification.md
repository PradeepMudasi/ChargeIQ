# Phase 11C.2B — Performance, accessibility, and reliability audit

## Executive summary

The audit found five reproducible frontend issues. The homepage could show the completed station before the construction video began. Laptop-width navigation could fetch both Intelligence scene sizes for one transition. On mobile, Station Explorer lost keyboard focus when its details panel opened or closed. The keyboard outline on Infrastructure Planning's dark zoom buttons had low contrast. An invalid analytical response could blank Network Overview instead of showing a recovery control. All five received targeted fixes. The homepage navigation reveal timings, cinematic compositions, media quality, and both 850 ms Architecture arrow animations were preserved.

The production frontend was measured across eight routes. The existing FastAPI backend handled 170 measured requests, including four-way batches, with zero HTTP failures. The largest remaining frontend cost is MapLibre on the routes that use it. The measured reduction was one unnecessary scene image transfer on the tested laptop navigation path. Whole-route latency varied, and the data does not establish a general speedup.

## Environment and method

- Windows 11 Home Single Language, Intel Core i5-13450HX, 16 logical processors, and 15.8 GiB reported physical memory. Headless Chrome 159.0.8154.110 ran through Playwright with software WebGL. Node was 24.16.0.
- The existing Vite production preview on port 4173 served the built client and proxied FastAPI on port 8000. FastAPI used DuckDB with published snapshot `cee5505392db786152e944aeb7297d0796c50cf9255904bdf0fbbe1d3de998c2`. Both external providers were disabled. The audit used the existing processes and did not start Hadoop, YARN, Spark, or Hive.
- Each frontend route had three cold and three warm trials per build at 1440 × 900 with default motion. The baseline was the Phase 11C.2A production build from `b4bc069`. Cold trials used a fresh browser context. Warm trials retained that context's HTTP cache across full document navigation. The homepage intro played in both conditions. There was no CPU or network throttling. This is a loopback comparison with emulated viewport widths and software-rendered maps.
- Browser timing came from Navigation, Resource, and PerformanceObserver entries plus Chrome DevTools Protocol metrics. **Ready** is time from navigation until a representative control or result appeared. On Home it also requires a presented video frame. LCP and CLS are lab observations up to the scripted interaction and sample end. JavaScript transfer includes script and worker resource entries available to the page. Cold script time uses Chrome's main-thread script counter. Warm same-document counter subtraction crossed navigations in the original capture, so warm script execution is omitted from comparisons.
- Interaction timings are Playwright action-to-two-animation-frame wall times. They include automation, scrolling, and actionability when applicable. Event Timing entries at or above Chrome's reporting threshold were sparse. No field INP or device-wide browser memory estimate is reported. Heap values are renderer JavaScript heap snapshots, excluding GPU and media-decoder allocations.

## Frontend performance

Medians across three trials per state. Values are baseline → final. Timing units are milliseconds.

| Route | Cold load event | Cold / warm ready | Cold / warm LCP | Cold CLS |
| --- | ---: | ---: | ---: | ---: |
| Homepage | 61 → 55 | 648 → 522 / 213 → 205 | 380 → 336 / 480 → 456 | 0.00 → 0.00 |
| Station Explorer | 63 → 58 | 1,076 → 1,080 / 1,125 → 1,142 | 228 → 208 / 240 → 216 | 0.00 → 0.00 |
| Trip Planner | 59 → 61 | 468 → 469 / 486 → 486 | 276 → 300 / 272 → 264 | 0.00 → 0.00 |
| Vehicle Calculator | 57 → 55 | 435 → 451 / 438 → 408 | 324 → 408 / 388 → 376 | 0.00 → 0.00 |
| Network Overview | 62 → 59 | 980 → 719 / 911 → 978 | 344 → 348 / 440 → 548 | 0.05 → 0.05 |
| Forecasting | 61 → 81 | 484 → 542 / 940 → 494 | 436 → 436 / 540 → 808 | 0.00 → 0.03 |
| Infrastructure Planning | 56 → 77 | 489 → 1,624 / 1,511 → 1,650 | 328 → 328 / 372 → 456 | 0.07 → 0.07 |
| System Architecture | 61 → 65 | 450 → 444 / 457 → 461 | 460 → 420 / 516 → 516 | 0.00 → 0.00 |

Infrastructure readiness varied most under software WebGL even though the map JavaScript and request path were unchanged. The full sample JSON includes individual runs. A document load event can precede workspace readiness because the frontend loads route modules and data asynchronously. The timing campaign preceded the final focus-outline-only CSS adjustment. The production build and regression suite include it.

Final cold samples by route, including the selected interaction and renderer memory.

| Route | JS transferred (KiB) | Script time (ms) | Media transferred (KiB) | Heap (MiB) | Long tasks | Scripted interaction (ms) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Homepage | 124.5 | 54 | 10,262 | 4.6 | 0 | 136 |
| Station Explorer | 587.3 | 465 | 201 | 28.3 | 4 | 68 |
| Trip Planner | 440.9 | 276 | 201 | 17.3 | 2 | 72 |
| Vehicle Calculator | 133.9 | 82 | 201 | 4.4 | 0 | 109 |
| Network Overview | 142.3 | 233 | 399 | 5.3 | 2 | 141 |
| Forecasting | 146.0 | 266 | 399 | 5.5 | 1 | 231 |
| Infrastructure Planning | 444.9 | 1,279 | 399 | 29.1 | 4 | 151 |
| System Architecture | 139.8 | 106 | 424 | 5.0 | 0 | 559 |

Long tasks exceeded 50 ms. Architecture's round trip includes scrolling to the control below its cinematic opening and is not event-processing latency. The largest final browser Event Timing entry recorded by this sample was 144 ms. Warm JS transfer ranged from 0.29 to 2.64 KiB in the observed window. Range responses for the homepage video still transferred about 9,995 KiB on a warm measurement that replayed the intro. Normal navigation remembers the completed intro and skips playback until the user chooses Replay.

## Bundle, media, and stability

- The entry bundle was 386.76 kB minified and 128.53 kB gzip. The lazy shared MapLibre chunk was 1,105.59 kB minified and 305.27 kB gzip. Its worker was 524.62 kB and the offline atlas JSON 756.42 kB before compression. Vite's large-chunk warning remains. Homepage, Calculator, and ordinary Intelligence and Engineering routes did not load MapLibre. No production dependency or lockfile changes were necessary. Coverage of route boundaries did not establish a removable duplicate dependency or a repeating component update worth changing.
- A 1366 × 768 hover followed by navigation to Network Overview fetched the 157,664-byte Intelligence 960w image and the 433,658-byte 1920w image on baseline. The final build requested only the 1920w source for that interaction, avoiding 157,664 encoded bytes while retaining the same 1920w composition. At smaller widths the audit recorded the selected responsive sources. Off-path artwork did not load at homepage startup. The larger PNG source files did not participate in the sampled runtime paths.
- With the MP4 held, baseline showed the completed still while the video was at opacity zero. The final build holds the existing background until playback presents a frame, then uses the existing fade into the video. The still remains available for skip, failure, or the final handoff. The content and timings of the approved 10,234,614-byte video and WebP assets are unchanged. The median first-frame observation was 636 → 513 ms cold and 204.5 → 198.3 ms warm. The patch addresses layer order. The timing difference does not establish faster decoding. Three separate headless runs played the 6.97-second video to the final still. Chrome reported 209 total frames in each, with 59, 39, and 39 dropped and zero corruption. Playback quality on GPU-enabled or physical devices remains unmeasured.
- Rapid section changes, interrupted playback, browser history, and direct navigation passed regression checks. The existing GSAP cleanup kills superseded timelines and tweens, and video cleanup cancels the frame callback and listeners. In nine repeated navigation cycles the settled Home view returned to one scene layer and zero mounted maps, videos or active page workers. DOM nodes stabilized at 530 and listener count stayed between 223 and 225 after the first cycle. Post-GC heap ranged from 7.6 to 12.9 MiB after the first cycle and ended at 9.2 MiB. A separate repeat also showed wider heap variation and caught some active transitions. Short-run observations do not exclude longer-term retention, and individual GSAP objects were not directly enumerated.

## Backend performance

The run reused a ready FastAPI process. Each endpoint had one first-in-run sample and 12 sequential warm samples. Ten batches also ran four distinct requests concurrently. Timings include receiving the complete body over loopback. p95 is nearest rank, so the small per-endpoint samples make it sensitive to single outliers. The first-in-run column does not represent a cold backend or filesystem cache. Phase 10C.1 previously measured process startup and saturation, so this phase did not repeat that workload. [Historical admission-control benchmark](phase10c1_performance.md)

| Endpoint / workload | Payload bytes | First (ms) | Warm median / p95 (ms) | Four-way median / p95 (ms) |
| --- | ---: | ---: | ---: | ---: |
| Network overview | 476 | 11.43 | 5.62 / 10.29 | 27.72 / 34.07 |
| Daily demand, 500 rows | 58,869 | 22.41 | 19.21 / 23.00 | — |
| Network occupancy, 14 days | 57,306 | 13.56 | 14.32 / 24.26 | 39.37 / 45.57 |
| Held-out energy forecast | 103,310 | 18.43 | 18.98 / 49.90 | — |
| Vehicle calculation | 553 | 2.80 | 1.15 / 2.91 | — |
| Default infrastructure ranking | 204,282 | 19.78 | 38.00 / 50.16 | 23.43 / 29.14 |
| Ranking POST with published example weights | 204,282 | 37.35 | 36.04 / 62.47 | — |
| Scenario simulation | 15,362 | 11.27 | 10.62 / 13.91 | 25.27 / 32.85 |
| Generate PDF | 34,282 | 64.15 | 68.04 / 108.45 | — |
| Generate CSV | 513,387 | 90.11 | 102.59 / 139.60 | — |

All 170 responses were HTTP 200. The backend working set registered 82.1 MiB before the run, 81.6 MiB after serial requests, and 82.2 MiB after concurrent batches. Windows reported a 129.9 MiB peak across the existing process lifetime, which includes earlier activity. Browser route samples peaked at three simultaneous API requests, below the backend's four-worker limit. No identical API request repeated within the sampled navigation windows, and query review found no polling on these routes. The analytics busy retry is bounded, and provider-dependent workflows require user submission with automatic retries disabled. [Local API contract](frontend_api.md)

## Accessibility and responsive checks

The browser matrix covered Home and all 17 functional workspaces at 1440 × 900, 1366 × 768, 768 × 1024, and 390 × 844. Each of the 72 checks reached the representative workspace content with no document overflow, unnamed exposed controls, or uncaught page errors. Focus tests used keyboard navigation during the intro, mobile section disclosure and Escape, and the Station Explorer details round trip. The audit sampled solid-background color pairs and reviewed map controls, date and vehicle forms, status and error announcements, Canvas chart inspectors, and accessible tables.

The mobile Station Explorer search panel is hidden while details are open. The fix moves focus to **Close station details** and restores it to the selected archive result on close. For a map selection or direct archive deep link, the search panel toggle is the return target. Architecture edge animations remain at 850 ms with normal motion and cease under reduced motion. The Home introduction remains keyboard-operable while the media is pending.

The dark zoom controls now use the existing pale orange focus color with an inset outline. Comparing the computed outline with the dark control surface gave 2.35:1 for the original color and 9.37:1 for the new color. The Infrastructure Planning keyboard regression verifies both the computed outline color and offset. Solid-background text samples excluded the zoom icons from the text-color check because the icons render through a separate inverted image. Its rendered light pixels were checked separately.

## Reliability checks

| Scenario | Outcome |
| --- | --- |
| Backend unavailable and slow responses | Connection refusal showed a clear retry state, and retry used the real backend. A held request exercised the loading announcement. |
| 429 and structured 503 | A simulated 429 displayed an explicit retry control. An analytical `server_busy` 503 recovered after the configured bounded retry. |
| Malformed JSON and unexpected success shape | Invalid syntax and invalid paginated results now produce a readable, retryable archive error. The tests retry against real data and do not accept raw parser messages or a blank page. |
| Empty results and invalid inputs | Existing regressions checked empty date ranges, station searches, analytical results, and local trip, vehicle, and scenario validation. |
| Rapid filters and navigation | Two superseded Demand requests aborted. The November 1–4 result and form values remained active after the held October request was released. Regression checks also covered history, refresh, and direct routes. |
| Media and basemap failures | Playback pause or rejection, missing media, and street style or tile failure were exercised. The recorded itinerary and offline map fallback remained usable. |
| Report generation and provider operations | Tested report failure detection and genuine PDF and CSV downloads. Recorded and controlled fixtures exercised provider-dependent success and cancellation. |

## Confirmed fixes

| Finding | Change and regression evidence |
| --- | --- |
| The completed station was visible before the construction video started | Gate the still's visibility during video startup and playback. The delayed-video test verifies the still remains hidden before playback and that the navigation is usable with the keyboard. Existing final-frame, skip, replay and failure assertions remain. |
| One hover and navigation selected two image sizes | Prefetch from the actual link using the same responsive sizing as its destination. The laptop test requires a single distinct Intelligence WebP source. |
| Mobile station details lost keyboard focus | Move focus into the mounted details, then restore the result or search control on close. The mobile regression opens and closes the panel via the keyboard and asserts both focus targets. |
| The dark map zoom controls inherited a low-contrast focus outline | Apply the existing bright focus color inside the shared map zoom controls. The Infrastructure Planning regression checks the focus treatment. |
| Malformed archive data could blank a workspace | Validate the shared Intelligence page envelope before render and normalize JSON parsing errors. Two regressions verify the error and successful local retry. |

## Regression and external request accounting

- TypeScript and the Vite production build passed. All 82 frontend tests passed with zero failures, skips, or flaky results, including four opt-in recording tests and three new tests. The Python suite was not repeated because the backend was unchanged. Phase 11C.2A's 215 Python passes remain the latest full result. [Integration audit](phase11c2a_verification.md)
- Live AFDC/NLR, OpenRouteService, geocoding, and external basemap transmissions were all **zero**. FastAPI advertised disabled providers. The two production timing campaigns each recorded 18 browser attempts to the street-style host, blocked before transmission. The final 72-check matrix and functional inspection blocked 30 street-style attempts and initiated zero provider-route requests. The regression suite used controlled or recorded provider evidence and intercepted basemaps.
- Raw measurements and browser diagnostics are stored as [JSON in the ignored audit folder](../frontend/verification/phase11c2b/). Screenshots, recordings, build logs, and test outputs are local and Git-ignored.
- Before and after SHA-256 inventories matched all 276 files under the local data, output, analytical publication, and frontend public-asset folders. No model retraining or historical regeneration was triggered.

## Remaining limitations

- These are small loopback lab samples in desktop Chrome and emulated viewports. Physical devices, other browser engines, full screen-reader workflows, field Core Web Vitals, and decoder or GPU memory were outside the measurement scope.
- Color sampling covers representative solid backgrounds. Image overlays and all possible UI states were not exhaustively measured. This is an accessibility audit, without a full WCAG conformance claim.
- Live external providers and street tiles were intentionally excluded. The API process and filesystem caches were already warm. No fresh-process cold-start or saturation benchmark was repeated.

## Exact tracked files modified

- `docs/phase11c2b_verification.md`
- `frontend/src/App.tsx`
- `frontend/src/scenes/registry.ts`
- `frontend/src/styles.css`
- `frontend/src/workspaces/intelligence/data.ts`
- `frontend/src/workspaces/maps/workspace-map.css`
- `frontend/src/workspaces/stations/StationExplorer.tsx`
- `frontend/tests/cinematic.spec.ts`
- `frontend/tests/intelligence-planning.spec.ts`
- `frontend/tests/intelligence.spec.ts`
- `frontend/tests/station-explorer.spec.ts`

No commits or pushes were made.
