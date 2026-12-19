# Phase 11C.1E verification

## Confirmed cause

Chrome reproduced the previous behavior at 27.4% playback. React correctly reported `data-reveal="pending"`, but the list items had computed opacity 0.77 and the section rule was visible. Focusing a link caused the `:focus-within` exception to restore full opacity. Hovering had the same exception. The media cue and lifecycle were functioning. The GSAP entrance in App only targeted the static Home state, so it was outside the pending-state conflict. The previous regression checked the state flag and final opacity without checking what the browser painted before the cue.

## Implementation and visual review

Home now renders pending headings, links, and section rules fully transparent. The links stay in the accessibility tree and keyboard sequence. An outline on the focused row provides a visible focus indicator while the text is pending. Skip intro remains a visible way to show the full menu immediately. The original media-time threshold starts staged opacity and 7 px translation transitions for the three groups and their links. Replay resets the pending state. Skip, end, error, and reduced motion resolve to the static menu. Returning Home presents the completed station with its short entrance.

The screenshots measured 0.1%, 30.1%, 55.1%, 70.1%, and completed playback. At the first three sampled instants all three headings and the measured links had opacity 0. Intermediate recording frames showed Drive becoming readable first while Intelligence and Engineering were still transitioning. The three groups were fully visible by the 70.1% sample and stayed visible after completion. The logo, headline, and description were visible throughout. At startup, the existing still can remain visible briefly while the first video frame decodes and fades in. [Frame audit](../frontend/verification/phase11c1e/visual-audit.json) · [Recording filmstrip](../frontend/verification/phase11c1e/homepage-reveal-filmstrip.jpg)

Vehicle Calculator has a 54% viewport-height image opening beneath its section navigation. The title sits in the darker left side of the highway image, and the EV and mountains remain visible on the right. The image fades into charcoal and the full-width form and ivory results overlap its lower edge by approximately 38 px on desktop. The image scrolls with the page and is gone in the fully scrolled captures. Mobile reframes the same image above stacked form and result surfaces. The existing route-entry tween introduces the calculator once per visit. Network Overview retains its previous presentation.

## Captures

| View | Evidence |
| --- | --- |
| Homepage | [Start](../frontend/verification/phase11c1e/home-00.png) · [30%](../frontend/verification/phase11c1e/home-30.png) · [55%](../frontend/verification/phase11c1e/home-55.png) · [70%](../frontend/verification/phase11c1e/home-70.png) · [Completed](../frontend/verification/phase11c1e/home-100.png) |
| Calculator desktop | [1440 × 900 initial](../frontend/verification/phase11c1e/calculator-desktop-initial.png) · [Partially scrolled](../frontend/verification/phase11c1e/calculator-desktop-partial.png) · [Fully scrolled](../frontend/verification/phase11c1e/calculator-desktop-scrolled.png) |
| Calculator laptop | [1366 × 768 initial](../frontend/verification/phase11c1e/calculator-laptop-initial.png) |
| Calculator mobile | [390 × 844 initial](../frontend/verification/phase11c1e/calculator-mobile-initial.png) · [Fully scrolled](../frontend/verification/phase11c1e/calculator-mobile-scrolled.png) |

[Fresh-session homepage recording](../frontend/verification/phase11c1e/homepage-reveal.webm) · [Calculator entrance and scrolling recording](../frontend/verification/phase11c1e/calculator-entry-and-scroll.webm)

## Validation and limits

TypeScript and the Vite production build passed, with the existing MapLibre chunk-size warning. All 29 tests in cinematic, Vehicle Calculator, and core Intelligence passed. The added assertions check computed opacity before and after the cue, including keyboard focus before the reveal. The calculator test checks that the image moves with scroll and that the existing Overview backdrop stays fixed.

Chrome on Windows produced all captures, including the emulated mobile viewport. The three calculator viewports had no horizontal page overflow. Capture traffic was local and recorded eight successful calculator API responses and zero external or provider attempts. Automated verification sent zero live provider, geocoding, or external basemap requests. The approved assets and backend were preserved.

## Phase files

- `frontend/src/App.tsx` selects the calculator composition while retaining the shared scene and workspace entrances.
- `frontend/src/styles.css` corrects the pending navigation styles and defines the calculator opening, mobile composition and overlap.
- `frontend/tests/cinematic.spec.ts` expands the visual-state and scroll regressions.
- `docs/phase11c1e_verification.md` records measurements, reviewed screenshots and recordings.
