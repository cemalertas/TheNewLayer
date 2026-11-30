# Visual concepts, round two

Three different directions for the look and motion of the app, each fixed by reference images before any code. Open `index.html` in this folder to see them side by side.

They answer the verdict on the first prototype (`../edition-cover/`): too much old newspaper, mechanical strokes, oversized type, a static page. All three keep what was approved (monochrome, editorial type, ink as identity, a real dark mode) and share four rules:

- **Ink has one job per step of the scroll.** It reveals something, becomes something, or hands over to the next section. It never just grows.
- **Headlines stay modest.** About 50 to 56 px on a desktop, at most a fifth of the screen.
- **Motion ends where work begins.** The landing sequence has a definite exit. Working screens (Radar, Problems, Matches, Lab) have no decorative animation; each concept shows its own quiet version.
- **Nothing Japanese-themed.** No paper fibres, seals, brush calligraphy.

The research behind this is in [`docs/research/visual-direction-research.md`](../../docs/research/visual-direction-research.md): 12 reference sites, 9 dense editorial and tool references, 9 techniques with their costs, and the pitfalls designers themselves report. That report proposed three directions; A keeps its name, and B and C here are reworked versions of its "Trace Diagram" and "Development Plate".

## A. Signal Field

| | |
|---|---|
| Idea | Ink is a living field of evidence. Loose pigment in dark liquid condenses into labelled clusters, then organises itself into a chart. |
| Palette and type | Near-black graphite, cool white, one electric cyan. A grotesque sans with monospaced labels. Dark first. |
| Scroll, step by step | 1. Three deposits appear beside a paper, a part and a repository. 2. The fluid carries them together. 3. The particles settle into a scatter plot; today's lead is the one point off the trend. 4. The field fades and the working screen takes over. |
| Technique | Real-time 2D fluid simulation in WebGL, with a lighter particle version for weak devices. |
| Cost and risk | The most demanding to build and to run. The risk is a pretty cloud that means nothing: every cluster must be tied to named sources. |
| Images | `ref/a1-signal-field-top`, `a2-signal-field-scrolled`, `a3-signal-field-workspace` |

## B. Trace

| | |
|---|---|
| Idea | Ink is one continuous line that explains. It branches into sources, becomes a chart, climbs the demand ladder, and ends as the rule under the next heading. |
| Palette and type | Cool white with a faint grid, graphite, one cobalt blue. A grotesque sans with monospaced figures. Light first, like an instrument. |
| Scroll, step by step | 1. One line enters and splits toward paper, part and repository. 2. A branch becomes the measured curve. 3. The line reshapes into the five demand levels and marks where this need stands. 4. It thins into the rule under "What could be built". |
| Technique | SVG paths drawn and reshaped by the scroll position, with variable stroke width. No shader needed. |
| Cost and risk | The cheapest and the most robust; works on any device and reads well when stopped mid-scroll. The risk is that the line looks like a progress bar; it must change shape where the evidence changes, and it needs real ink character at the joints (the images show it a little too clean). |
| Images | `ref/b1-trace-top`, `b2-trace-scrolled`, `b3-trace-workspace` |

## C. Diffusion

| | |
|---|---|
| Idea | Ink is the transition. Photographic ink in water floods the page and turns it dark, then parts to reveal the evidence. Selection in working screens is a solid black bar, as if ink had settled there. |
| Palette and type | Neutral off-white and true black, one small orange-red. An editorial serif for titles, a clean sans for everything else. Light and dark alternate. |
| Scroll, step by step | 1. A light cover; ink enters from one corner. 2. The ink front crosses the page and the interface behind it inverts. 3. The ink parts and a measured figure develops out of it. 4. The ink clears and the working screen stays. |
| Technique | Pre-rendered ink sequences scrubbed by scroll, combined with noise-threshold dissolves and blend-mode inversion. |
| Cost and risk | Medium. The most dramatic and the most editorial. The risks are weight (image sequences) and legibility where the ink front crosses text; it also sits closest to the magazine feel of round one, though without the paper. |
| Images | `ref/c1-diffusion-top`, `c2-diffusion-scrolled`, `c3-diffusion-workspace` |

## How they differ

| | Signal Field | Trace | Diffusion |
|---|---|---|---|
| First impression | A scientific instrument at night | A precise drawing on a clean sheet | A science magazine cover |
| Ink is | A field | A line | A curtain |
| Default mode | Dark | Light | Both, alternating |
| Build effort | High | Low | Medium |
| Runs on a phone | With a lighter version | Yes | With lighter sequences |
| Working screens | Dense dark table | Dense light table with sparklines | Dense light list, serif titles |

## My recommendation

Build **Trace** first, and borrow the **Signal Field** dark palette for its dark mode.

- It is the only one where the motion carries information at every step, which is what the first prototype lacked.
- It is the cheapest to build well and the least likely to stutter, so it leaves more time for the discovery work.
- Its working screen is the strongest of the three for daily use.
- Signal Field is the most striking, but a fluid simulation is weeks of tuning for the landing page of a private tool.

This is a judgement. The images are there so that you can disagree with it.

## Owner's decision (2026-11-30)

- **A combination:** Diffusion for the organic, scroll-driven landing; Signal Field for a strong, modern dark identity; Trace for the structure of the working screens.
- **The current working-screen direction must improve significantly, whichever concept is chosen.** It reads as a crowded, heavy internal tool rather than a polished product. A dedicated design pass rethinks it for visual hierarchy, spacing and layout rhythm, readability, scanability, balanced density, and clear panels, tables and filters, while keeping it information-dense. The requirements are in the design spec, paragraph "Working screens: requirements" under Screens.
- **The paper labelling page** works but looks poor. It will be redesigned in the same design system once that exists; until then it stays as it is, and nothing blocks the benchmark workflow.
- Visual work does not block step 1 or the Discovery Lab.

## Notes on the images

- Made with Codex's image tool on 2026-11-30 and each looked at before use. The JPEG copies here are what is tracked; the larger PNG originals stay local.
- They are mock-ups. Small text in the tables is generated and contains a few spelling slips. Figures and names in them are invented.
- No code exists for any of the three yet.
