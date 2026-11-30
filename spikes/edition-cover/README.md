# Edition cover — visual spike (throwaway)

One self-contained page, `index.html`, to judge the "bold magazine with sumi-e ink" direction before any design system is built. Nothing here is imported by product code. All text and figures on the page are invented samples.

Open `index.html` in a browser. No server, no network.

## Reference images

Made with Codex's image tool on 2026-11-30, one image per task, each looked at before use.

| File | What it shows |
|---|---|
| `ref/a-cover-top.png` | Cover at the top of the page |
| `ref/b-cover-scrolled.png` | Same cover half a screen further down, strokes drawn further, first story spread |
| `ref/c-dense-list.png` | Dense list screen, ink only as small marks |

In `a`, the strokes sit beside the headline instead of behind it. I kept that: it reads better.

## What the prototype does

- **Cover.** A tall section with a pinned stage. Two brush strokes, built from 166 bristle paths, are drawn by scroll position through a CSS scroll timeline (`view-timeline` on the cover, a registered `--p` property animated from 0 to 1, each bristle's `stroke-dashoffset` computed from it). Scrolling back up undraws them.
- **WebGL wash.** One canvas, on the cover only. A fragment shader crosses a noise field with a threshold that the scroll position moves, giving a pale wash that spreads under the strokes. It redraws only when the scroll position, size or theme changes.
- **Three story spreads.** Each has one small brush mark drawn as it enters the view.
- **Dense list.** Static ink dots and one seal mark. No motion.
- **Fallbacks.** Without scroll-timeline support, with reduced motion, or in calm mode, `--p` keeps its initial value 1: the finished painting, and the cover is one screen tall. Without WebGL the canvas is hidden and the strokes stand alone.
- **Controls** (bottom right): Calm, and Theme (auto / light / dark). Dark theme uses paper-coloured ink on a dark ground.

## Deviation from the plan

The plan said to reveal the strokes with scroll-driven SVG masks. I animate each bristle's own dash offset instead. Each bristle then ends at a slightly different point, which gives a ragged, dry-brush leading edge; a mask gives one straight cut. The scroll timeline is the same.

## Checked in the browser pane (2026-11-30)

Viewport 1024×768 (the pane's limit; 1440×900 was requested) and 375×812.

| Check | Result |
|---|---|
| Strokes follow scroll position | Yes. `--p` read 0.55 at 55% of the cover; strokes shorter at the top, longer at the end. |
| Strokes follow scrolling back up | Yes (`--p` fell again on the way up). |
| Text readable over ink | Yes at the top, middle and end of the cover on desktop. The strokes stop above the three story slots; only the pale wash passes behind them. |
| Calm mode shortens the cover | Yes: cover height 768 px (one screen) instead of 1,843 px, stage no longer pinned, `--p` = 1. |
| Dark theme | Ink is paper-coloured and visible; headline keeps a dark edge where ink passes behind it. |
| 375 px width | No sideways scroll. Slots stack as three lines. Ink is dimmed to 40% so the headline stays readable over it. |
| Console errors | None. |

## Not checked

- **Smoothness while scrolling.** The pane was in the background, so the browser limited animation frames to about one per second. No frame figures were recorded. This needs your eyes: scroll the cover and say whether it stutters.
- **Reduced motion.** The pane cannot switch that setting. The rule uses the same gate as calm mode, which was checked.
- **A browser without scroll timelines** (Firefox with default settings). By the code it shows the finished stills; not run.
- **A real phone.** Only an emulated 375 px viewport.

## Known weak points

- The bristles are clean vector lines pushed through a displacement filter. Up close they look combed, less wet than the reference.
- Typeface is whatever heavy system face is installed (Segoe UI Black on Windows). The reference uses a tighter, heavier grotesque.
- The seal character depends on an installed CJK font.

## Owner verdict (2026-11-30): direction kept, this execution rejected

Kept: monochrome, editorial typography, ink-inspired identity, dark mode.

Rejected, in the owner's words summarised:

- It reads like an old Japanese newspaper, not a modern technology platform. The paper is too warm and aged.
- The headline is too large and uses too much of the screen.
- The motion is mechanical: two diagonal strokes that get longer. It should be organic, fluid and choreographed, with ink revealing elements, transforming shapes and making transitions.
- The composition is static while scrolling, with no visual storytelling.
- Density, readability and navigation for daily research use need more thought. No decorative animation in dense research screens.

This prototype is kept as the record of that attempt. The next round is three different concepts, each established by reference images before any code.
