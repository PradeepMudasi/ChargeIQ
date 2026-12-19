# Phase 11C.1B verification

## Integration

Home, Drive, Intelligence, and Engineering use the same scene engine and motion registry. Home exposes the brand, headline, and all original workspace links during playback. The shared workspace header gives each section its own crop and offers direct links to Vehicle calculator, Network overview, and System architecture. The cityscape and research facility are labeled as illustrative. Workspace charts, tables, and forms sit on their existing opaque surfaces. Station Explorer keeps a compact header and its viewport-height map. The existing Site geography placeholder remains on its original route.

| File | Change |
| --- | --- |
| `frontend/src/App.tsx` | Connects route sections to the scene engine, manages the Home intro session and controls, and provides section navigation. |
| `frontend/src/scenes/registry.ts` | Defines responsive assets, crops, camera motion, timing, and intent-based image preparation. |
| `frontend/src/scenes/SceneEngine.tsx` | Decodes and composites scene layers, handles interrupted fades, and manages Home playback and media cleanup. |
| `frontend/src/layouts/CinematicShell.tsx` | Reveals the workspace title on section entry and transfers focus when a lazy workspace finishes mounting. |
| `frontend/src/styles.css` | Positions the scene surfaces, controls their desktop and mobile crops and scrims, and defines navigation feedback. |
| `frontend/src/workspaces/intelligence/intelligence.css` | Removes the repeated whole-workspace entrance while retaining data feedback and chart animations. |
| `frontend/public/scenes/{home,drive,intelligence,engineering}/scene-*.webp` | Adds eight delivery images derived from the supplied assets. |
| `frontend/tests/cinematic.spec.ts` | Covers playback, visual handoff, early navigation, responsive asset selection, reduced motion, and route history. |
| `frontend/README.md` | Updates scene replacement and fallback instructions. |

## Assets

Sizes below are decimal bytes. The supplied PNGs are RGBA. All section-image pixels are fully opaque, so their WebPs use RGB. Pillow resized with Lanczos and encoded WebP at quality 91 for section imagery and 92 for the Home frame, with no sharpening or enhancement. The desktop compositions preserve the source aspect ratios. CSS controls the crop so the same derivatives work across viewport heights.

| Scene | Supplied PNG | Larger WebP | Smaller WebP |
| --- | --- | --- | --- |
| Home | 5332 × 3000, 23,502,206 B | 1920 × 1080, 272,770 B | 1280 × 720, 174,638 B |
| Drive | 1671 × 941, 2,962,605 B | 1671 × 941, 205,594 B | 960 × 541, 91,974 B |
| Intelligence | 3340 × 1882, 10,647,368 B | 1920 × 1082, 408,150 B | 960 × 541, 145,572 B |
| Engineering | 3342 × 1882, 11,078,394 B | 1920 × 1081, 433,658 B | 960 × 541, 157,664 B |

The supplied assets total 58.43 MB including the 10,234,614-byte MP4. The clip is 1920 × 1080 H.264 with 4:2:0 chroma, 209 decoded frames at 30 fps, and a browser-measured duration of **6.966667 seconds**. The MP4 was preserved byte for byte. The four larger WebPs total 1.32 MB and the four smaller WebPs total 0.57 MB. The original PNGs remain in the public tree. The application requests the responsive WebPs.

The supplied enhanced Home PNG has visible tonal and detail differences from the decoded final frame. At video resolution its mean absolute difference was 3.20 RGB levels per channel, with about 5.2% of pixels differing by more than 15 levels in at least one channel. OpenCV decoded all 209 frames from the original clip and supplied the last frame for both Home derivatives. In Chrome, the end-event canvas test compared that browser’s decoded video frame against the selected still and passed the mean absolute error threshold of 3 levels per channel. The image and video share `object-fit` and their desktop and mobile crop. [Frame and source comparison](../frontend/verification/phase11c1b/source-comparison.jpg)

The active image receives high fetch priority. The first Home visit loads only the selected Home image and the clip. Returning visits and reduced-motion visits request only the selected still. Hover or keyboard focus prepares a likely next section at low priority. A graphite background fills the scene while the first asset decodes and is available as a media-failure fallback.

## Motion and interaction

| Behavior | Timing and lifecycle |
| --- | --- |
| Home playback | Muted inline playback is enabled on the first Home visit per tab. The first rendered video frame starts a 240 ms fade in. The `ended` event and decoded still gate a 320 ms fade from video to still. If the still fails, the last decoded video frame stays visible. |
| Recovery | Playback rejection, media errors, an unexpected pause, and a 5-second lack of progress settle into the fallback state. The timer tracks forward media progress and never drives the normal handoff. Skip, leaving Home, or enabling reduced motion removes the running video. Replay mounts a fresh playback session. |
| Section changes | A decoded layer fades in over 620 ms. The previous image remains visible during decoding. If navigation changes during a fade, the tweens stop at their current opacity and the newest target takes over. Only the active layer remains after settlement. |
| Camera and headings | The section camera moves once over 1,750 ms with a 2.5–4.5% push-in and a small lateral drift. Headings and navigation use a 400 ms reveal from 82% opacity and a 6 px offset. Home staggers the headline and navigation by 70 ms. Related workspaces retain the section image and skip its introduction. |
| Interaction and cleanup | Links use 180 ms color and border feedback, with visible keyboard focus. Scene surfaces ignore pointer events. Route changes and browser history take effect immediately. GSAP cleanup kills superseded tweens or reverts temporary heading styles. Media cleanup removes listeners, timers, and pending frame callbacks. |
| Reduced motion | Removes scene and heading animations and leaves the controls available. Home does not request the MP4. Toggling the preference during playback settles to the still. |

Playwright verified the early keyboard link and focus outline, autoplay rejection, interrupted playback, missing media, replay and skip, first-visit behavior, section asset isolation at startup, interrupted route switching, back/forward, direct URLs, reload, and the stationary background across Engineering tabs. The Station Explorer map retains the viewport beneath the standard compact header. The capture run checked all four scenes for horizontal overflow at 1440 × 900, 1366 × 768, 390 × 844, and 320 × 740. Chrome selected the 1280 px Home still and 960 px section stills at 390 px. At 1440 px it selected the larger candidates. The mobile Home menu scrolls to fit its links and keeps the image anchored.

## Test and network results

- `npm.cmd --prefix frontend run build` passed TypeScript and Vite. Vite retains the existing MapLibre large-chunk warning at 1,105.18 kB minified.
- `npm.cmd --prefix frontend test -- --workers=2` with `CHARGEIQ_TEST_LIVE_INTELLIGENCE=1` passed 68 tests, including 15 cinematic tests. The four prior-phase capture-only cases were skipped. Drive used mocked provider fixtures and Intelligence and Engineering used the validated local snapshot.
- The local API readiness response reported both NLR and ORS disabled. Provider-dependent Drive tests used intercepted fixtures, and basemap tests intercepted or blocked external tile and style URLs. Live AFDC, NLR, ORS, geocoding, and external basemap requests were all **0**.
- In the capture run, the browser reported **0 external URL attempts**, **0 provider-route attempts**, and 42 successful local API responses. The route guard blocked non-local traffic. [Capture request audit](../frontend/verification/phase11c1b/browser-audit.json)

## Visual evidence and limits

I reviewed the desktop and mobile screenshots and sampled the recording through construction, vehicle arrival, the video-to-still handoff, and section changes. The browser ran on Windows using Chrome with mobile viewport emulation. Safari, Firefox, and physical mobile hardware were outside this verification run. Station Explorer intentionally shows only a narrow header crop to protect map space. The first-visit clip retains its original download size.

| Workspace | Desktop | Mobile |
| --- | --- | --- |
| Home | [1440 × 900](../frontend/verification/phase11c1b/home-desktop.png) | [390 × 844](../frontend/verification/phase11c1b/home-mobile.png) |
| Drive · Vehicle calculator | [1440 × 900](../frontend/verification/phase11c1b/drive-desktop.png) | [390 × 844](../frontend/verification/phase11c1b/drive-mobile.png) |
| Intelligence · Network overview | [1440 × 900](../frontend/verification/phase11c1b/intelligence-desktop.png) | [390 × 844](../frontend/verification/phase11c1b/intelligence-mobile.png) |
| Engineering · System architecture | [1440 × 900](../frontend/verification/phase11c1b/engineering-desktop.png) | [390 × 844](../frontend/verification/phase11c1b/engineering-mobile.png) |

The [screen recording](../frontend/verification/phase11c1b/homepage-and-section-motion.webm) shows full Home playback, transitions through the four scenes, rapid section navigation, browser back/forward, and Home’s completed background on return. All verification media are under the ignored `frontend/verification/phase11c1b/` directory.
