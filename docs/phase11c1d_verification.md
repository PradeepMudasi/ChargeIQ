# Phase 11C.1D verification

## Prototype

Vehicle Calculator and Network Overview use their existing Drive and Intelligence WebPs as viewport-fixed backdrops on desktop and laptop. The image extends beneath the workspace title and stays in place while the page scrolls. Directional scrims make the heading readable. Left-aligned solid content surfaces leave an open right side for the EV, skyline and charging hub. The calculator pairs a charcoal form with an ivory results sheet. Network Overview uses a charcoal summary and opaque chart and evidence surfaces. The existing section navigation is part of the header.

On mobile, the image is positioned within the masthead and scrolls away with it. The calculator stacks its form and results. Network Overview stacks its charts and evidence beneath the summary. This prioritizes reading space and avoids a fixed mobile image layer.

## Motion

Home starts with readable, operable workspace links. A media time update starts the three-group reveal when playback crosses 55% of the video's actual duration. Link and group timing finishes within about 840 ms of the trigger. Hovered and keyboard-focused groups reach full emphasis immediately. Skip, playback failure, completion and reduced motion settle the navigation without waiting. Returning Home uses a short entrance over the completed still.

The two prototype backgrounds appear as soon as their images decode and stay stationary. Their functional content enters over 600 ms with a 10 px vertical translation and light opacity change. The entrance is tied to the workspace mount, so calculation, filter and chart changes do not replay it. Reduced motion disables the entrance.

## Changed files

- `frontend/src/App.tsx` selects the two routes and connects Home navigation to the playback cue.
- `frontend/src/layouts/CinematicShell.tsx` adds the route-level workspace entrance.
- `frontend/src/scenes/SceneEngine.tsx` signals the media cue and presents a stationary, immediate backdrop on prototype routes.
- `frontend/src/scenes/registry.ts` records the reveal threshold, workspace timing and responsive image sizing.
- `frontend/src/styles.css` defines the stagger, responsive composition and opaque working surfaces.
- `frontend/tests/cinematic.spec.ts` verifies timing and keyboard accessibility during the intro, fixed positioning through scrolling, mobile positioning and route scope.

## Captures

| Workspace | Desktop | Mobile |
| --- | --- | --- |
| Vehicle Calculator | [Initial](../frontend/verification/phase11c1d/vehicle-calculator-desktop-initial.png) · [Scrolled](../frontend/verification/phase11c1d/vehicle-calculator-desktop-scrolled.png) | [Initial](../frontend/verification/phase11c1d/vehicle-calculator-mobile-initial.png) · [Scrolled](../frontend/verification/phase11c1d/vehicle-calculator-mobile-scrolled.png) |
| Network Overview | [Initial](../frontend/verification/phase11c1d/network-overview-desktop-initial.png) · [Scrolled](../frontend/verification/phase11c1d/network-overview-desktop-scrolled.png) | [Initial](../frontend/verification/phase11c1d/network-overview-mobile-initial.png) · [Scrolled](../frontend/verification/phase11c1d/network-overview-mobile-scrolled.png) |

[Homepage reveal recording](../frontend/verification/phase11c1d/homepage-navigation-reveal.webm) · [Workspace entry and scroll recording](../frontend/verification/phase11c1d/workspace-entry-and-scroll.webm) · [Browser audit](../frontend/verification/phase11c1d/visual-audit.json)

## Verification and limits

The TypeScript and Vite production build passed. All 29 tests in the cinematic, Vehicle Calculator and core Intelligence regression suites passed. Vite reports its existing MapLibre bundle-size warning. The browser check used Chrome on Windows at 1440 × 900, 1366 × 768 and 390 × 844. The capture audit checked both routes at every width for horizontal overflow and verified that the desktop background geometry stays fixed during scrolling. Mobile checks used viewport emulation. The initial desktop composition intentionally places some calculator results and the detailed Overview charts below the first viewport.

The capture observed the navigation reveal state at 57% playback. I reviewed the initial and scrolled screenshots and sampled both recordings.

The tests and recordings used the existing local frontend and backend. Browser routing blocked external traffic. The capture recorded zero external or provider-route attempts and 32 successful local API responses. There were zero live AFDC, NLR, ORS, geocoding or external basemap requests. The approved media files were reused as supplied.
