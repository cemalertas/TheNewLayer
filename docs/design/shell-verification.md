# Shell: checks before production integration

Written 2026-12-01. The owner approved the shell and the information architecture and asked that seven things be verified before production integration: accessibility, fallback fonts, smaller viewport sizes, panel resizing, keyboard interactions, persistent display preferences and realistic content lengths.

**What this is and is not.** Everything below was run on the spike (`spikes/working-screens/shell.html`) in the app's browser pane on 2026-12-01. The spike is plain HTML and script; the production screens will be React components. So these checks settle the design (do the tokens, the layout and the interaction hold?) and they must be run again on the production build before it replaces the current screens. The last section lists what could not be checked here at all.

Addresses used: `shell.html#inbox?stress=1` adds five rows of unusual length; `fonts=0` removes the web fonts; `motion=0` turns transitions off (the pane draws no frames between two checks, so a transition never finishes there and a measured width is wrong without it).

## 1. Accessibility

| Check | Result |
|---|---|
| Text contrast, every visible text node against the surface behind it, 17 states (Inbox with the panel in all four identity candidates and both themes; Trace, Sources, Edition, Paper Review, Discovery Lab, Radar; the palette and the display menu open), 43 to 158 text nodes each | **Failed at first, fixed.** The third text level was under 4.5 to 1 on a raised row and in key caps (4.14 dark, 3.96 light, 4.43 and 4.20 in the Ink candidate), and under it on the sidebar in the light theme (4.29). The token `--tnl-text-faint` was raised in all four palettes and the light second level darkened. After the fix: no failure in any of the 17 states. |
| A name for every control (link, button, field, row, splitter) | Pass. The checkboxes of the display menu are named by the label that wraps them. |
| One `h1` per view; no id used twice | Pass in all 17 states. |
| Order of the Tab key in the Inbox with the panel open | Pass: sidebar toggle, search, the nine parts, Filter, Display, panel toggle, the filter chip, one stop for the list (the arrow keys move inside it), the splitter, close, the two closed lines, the three actions. 23 stops. |
| A closed sidebar or panel cannot be reached by Tab | Pass (`inert`). |
| A state never depends on colour alone | Pass by construction: a state is a dot and a word; the four decisions of Paper Review differ by shape and word; a failed save is a sentence. |
| Focus stays where it was after an action, and returns when the palette closes | **Failed at first, fixed.** The spike redraws whole regions, so the focused button was replaced and focus fell to the page. It now finds the button's successor. Tested: palette opened from Display and closed (focus on Display); a density chosen in the menu (focus stays on it); a row clicked (focus on the row); a decision clicked in Paper Review (focus stays on it through the save). React keeps the element, so production does not need the workaround, but the test must be repeated there. |

Not done: no screen reader was used. The palette does not hold the Tab key inside itself. Target sizes were looked at only roughly (the smallest are the 20 px inline links, which the rule exempts).

## 2. Fallback fonts

With `fonts=0` the page has no web font at all: every sans text falls back to Segoe UI, mono to Cascadia Mono (verified by measuring the same string in both stacks: equal widths).

| Check, at 1440 by 900 | Result |
|---|---|
| Inbox with the panel open | No sideways scroll, no fact cut, no sidebar entry cut, 10 rows visible. One title (143 characters) is cut after two lines in the list; it is complete in the panel. |
| Paper Review | The four decisions fit; nothing overflows. |
| Trace, Sources | Nothing overflows; no time in the timeline wraps. |

So the layout holds without the web fonts. The look does not: the display face of the Thread candidate and the light weight of the Scale candidate are lost, which is one more reason to carry the fonts as files with the app.

## 3. Smaller viewport sizes

Eight states at each size (Inbox with and without the panel, Sources, Trace, Paper Review, Edition, the palette, the display menu), with the long rows on.

| Size | What happens | Result |
|---|---|---|
| 1440 by 900 | Sidebar, view and panel side by side | Reference |
| 1280 by 720 | The same; the view is 624 px wide with the panel open, 7 rows | No overflow anywhere |
| 1024 by 768 | Under 1180 px the panel lies over the view (440 px, with a shadow) instead of beside it; the view keeps 808 px | No overflow |
| 768 by 1024 | Under 860 px the sidebar also lies over the view and closes when a part is chosen; a row's facts move under its text; the decisions of Paper Review stack | No overflow |
| 390 by 844 | The bodies of all five views fit. The header did not: on the Trace page it was 471 px wide in 390. A rule now drops the breadcrumb's prefix, the key hints and a disabled action under 560 px | **Not a phone layout.** That is step 6 of the build order; this size was only checked for damage |

## 4. Panel resizing

| Check | Result |
|---|---|
| Drag the splitter with the pointer from 440 to 520 px | The grid follows: 216, 704, 520 px; `aria-valuenow` says 520 |
| Drag past the limits | Stops at 640 and at 360 px |
| Release at 500 px | The width is stored and is 500 px again after a reload |
| Arrow keys on the splitter | 16 px a press (440 to 456 px); stops at 360 px |
| Enter on the splitter | Closes the panel |

## 5. Keyboard

| Check | Result |
|---|---|
| A click on a row | Opens the panel on that row and keeps focus on the row (the owner's decision 4) |
| Enter on a row; a double click | Both open the page (`#trace/item`). In Radar, which has no page yet, Enter opens the panel |
| J, K, arrows; Space; Esc | Move the selection; open and close the panel; close the palette, then a menu, then the panel |
| `[` and `]` | Close and open the sidebar and the panel |
| Ctrl K, typing, arrows, Enter, Esc | Opens the palette with the cursor in it; filters; moves; runs; closes |
| `/` | Puts the cursor in the list's filter; "battery" leaves 5 of 21 rows; Esc in the field closes it and all 21 are back |
| Paper Review: 1, 2, 3, S, J, K, U, ? | Each was pressed and did its job: decide, top pick, next, back, next undecided, criteria panel |

One thing to know: in the palette, a search word can match an item before an action ("fail" finds a recall notice first). Results are grouped (trace, parts, items, actions), so the first result is not always an action.

## 6. Persistent display preferences

Set compact density, the light theme, serif titles, the Ink candidate, the Identifier fact on and a panel width of 500 px; reloaded the page with no state in the address. All six came back. They are kept in the browser's local storage; a state in the address wins over it. In production these belong in the settings the server already keeps, so that they follow the owner between browsers: that is a decision for the integration.

## 7. Realistic content lengths

Five rows added with `stress=1`:

| Content | What happens |
|---|---|
| A title of 300 characters | Two lines and an ellipsis in the list; complete in the panel (11 lines at 440 px) |
| A title that is one unbroken address of 153 characters | Breaks inside the address; no overflow |
| A title of 6 characters with no summary | A row of one line (40 px); the list keeps its rhythm |
| A source name of 69 characters | Cut with an ellipsis in its 112 px column; complete in the panel |
| An age of "14 months" | **Was cut.** Ages now use short units ("14 mo") and the column is 44 px |
| German compounds and umlauts; a title in Chinese | Wrap and render with the fallback face |
| 23 identifiers, some of them addresses of 130 characters | The line says "Identifiers 23"; opened, the values wrap inside the panel; no sideways scroll |
| A summary of 400 characters | One line and an ellipsis in the list; complete in the panel |

Found on the way and fixed in the spike: sources that never ran showed a bare "0" as their fact; they now show a dash.

## What still has to be verified on the production build

1. All seven checks again, on the React components.
2. A screen reader (NVDA on Windows) through the Inbox, the panel, the palette and Paper Review.
3. The Tab key held inside the palette and the display menu.
4. The token file compiled by Tailwind (it has never been through the build).
5. The fonts carried as files, and the page with them blocked.
6. The list with the real 10,000 items: the spike draws 21 rows; production must keep the virtual list, and the rail of the Thread candidate must hold when rows are added and removed while scrolling.
7. Paper Review against the real save: the three states (saving, saved, failed) driven by the server's answers, with the network cut on purpose. The labelling workflow must not change behaviour while this is done.
8. Zoom to 200% and Windows high-contrast mode.

## Integration: what it touches, and with whom it has to be agreed

Nothing was integrated. The owner asked for the integration to be coordinated with the other workstreams, and two of them share this checkout.

- **The live run.** Step 1's 24-hour intake run is using the server started from this checkout. Changing files under `web/src/` does not touch that process, but building the web app or restarting the server would. The integration should start on files only, and the first build should wait for the end of the run or for the word of the session that owns it.
- **Paper labelling.** `server/src/tnl/data/label.html` is a page the benchmark depends on. It stays as it is until its replacement is built beside it, shown to the owner and checked against the same save behaviour; then it is switched, not edited in place.
- **Step 2 planning** writes under `docs/superpowers/plans/` and `docs/research/`; the integration does not touch either.
- **Order** (accepted by the owner): tokens and shell (AppShell, Header, Sidebar, CommandPalette); List and DetailPanel; the Inbox, Trace and Sources moved onto them; Paper Review last.
- **Still open before any of it:** the identity. The shell is approved; the look is not. The tokens are built so that the identity is a change of token values and of a few rules, so the shell can be integrated first with the approved baseline ("plain") and the identity applied when it is chosen.

## Round five: the checks run again on the reworked spike (2026-12-01)

Round five rebuilt the look (composition, type, sidebar, Edition, Radar), so every check above was repeated on the new `shell.html` in the app's browser pane. Two small scripts do the measuring and stay with the spike: `spikes/working-screens/tools/contrast-audit.js` and `tools/overflow-audit.js`. Each is run in the page. Each state below was opened by its address and then measured.

| Check | Result |
|---|---|
| Contrast | 80 states: four identities × two themes × ten screens. The screens include the palette and the display menu open, and the panel open on Radar, Inbox, Sources, Opportunities and Paper Review. 5,724 text nodes in the final run, which included the long rows in the Inbox. **The first run failed** in the light theme: the attention count in the sidebar (amber on its tint) measured 4.40 to 4.50, and a trend figure on a chosen row in the Ink candidate measured 4.31. The light amber and the light accent were darkened. After that: no failure. |
| Empty panel | The panel is opened in the Inbox, then the Edition is visited: there is no panel and no panel button there. A story is chosen: the panel opens on that story, and the story is marked as chosen. Trace, then the Edition again: the panel is closed. Focus stays on the story after the click, and after `Esc`. |
| Fallback fonts | Web fonts removed (`fonts=0`; no face loaded). 36 states on the final CSS, four identities × nine screens: nothing overflows, and no fact, count or key cap is cut. |
| Smaller windows | At each of 1440 × 900, 1280 × 720, 1024 × 768, 768 × 1024 and 390 × 844. The final run had 136 states at each size, four identities × two densities × 17 screens: 680 states, no overflow. Earlier runs had 64 states at each size with the long rows on, and 88 list states at each size: every list in both densities, with the panel open and closed. **First run:** the key cap "Ctrl K" was squeezed in the sidebar's search button at every size. At 390 px the Trace header and Paper Review's pager ran past the edge, and after the larger type, so did the History line of the Trace. The list run found that compact density had no room for round five's richer facts: the Radar's trend and evidence and the new fact labels of Opportunities and Matches. Compact rows now show the bare value, the Radar's columns are wider, and Matches has the wide facts column. All fixed. The search button reads "Search or jump" and its key cap does not shrink. Under 560 px a page's own header actions give way (they are in the palette too), and the pager and section lines wrap. After that: nothing overflows at any size. 390 px is still not a phone layout. |
| Panel resizing | Dragged with the pointer from 448 to 533 px; the grid follows (240, 659, 533) and the width is stored. The arrow keys stop at 648 and 368 px and move 16 px a press. **A bug, also present in round four, was found:** Enter on the splitter closed the panel, but the same key press also reached the list and opened the chosen row's page. The splitter now keeps its keys to itself. Re-tested: Enter closes the panel and the address does not change. The integration session was told, so that the production splitter does not repeat it. |
| Keyboard | `J`, `J`, `K`, `Space`, `Esc`, `[` twice, `]`, `Ctrl K`, `Esc`, `/`, typing "battery" (5 of 21 rows), `Esc` (21 again), and `Enter` on a row (opens `#trace/item`). In Radar, which has no page, Enter opens the panel. All as before. |
| Saved preferences | Compact density, the light theme, serif titles, the Ink candidate, two facts hidden and a panel width of 500 px were stored, then the page was reloaded with no state in the address. All came back. The storage key is new (`tnl-shell-spike-r5`), so round four's saved choices do not leak into round five. |
| Long content | The long rows (`stress=1`) in both densities, with the panel open and closed, in all four identities: no overflow. The 69-character source name is cut in its column by design. It now has the whole name as a tooltip, and it is complete in the panel. |

Still not done on the spike, as before: a screen reader, zoom to 200%, Windows high-contrast mode. These belong to the production build, where the integration session repeats all of this.
