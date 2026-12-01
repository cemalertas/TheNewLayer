# Working screens and application shell

The design pass for the product's interface (Task 26 of the step 1 plan, Track D). Four rounds so far; the newest is first. Nothing here is applied, and nothing under `web/` was changed.

| Round | What | Where |
|---|---|---|
| **Four** (2026-12-01) | The owner's decisions carried out in the spike, Paper Review reworked, the checks asked for before integration, and three candidates for a more distinctive identity | [`shell.html`](shell.html), `ref/R4-*`, [`docs/design/shell-verification.md`](../../docs/design/shell-verification.md) |
| Three (2026-12-01) | The application shell and information architecture of all nine parts, a design system, five reference images and a working spike. **The shell and the architecture are approved; the identity is not** | [`shell.html`](shell.html), [`tokens.candidate.css`](tokens.candidate.css), [`components.candidate.css`](components.candidate.css), `ref/R3-*`, [`docs/design/app-shell-and-ia.md`](../../docs/design/app-shell-and-ia.md), [`docs/design/product-research.md`](../../docs/design/product-research.md) |
| Two (2026-12-01) | One direction for the Inbox, Trace and Sources as dense tables. Superseded by round three; kept as the dense end of the density range | [`round2/`](round2/), `ref/R2-*` |
| One (2026-11-30) | Three layouts for the Inbox and the Trace | `ref/A*`, `ref/B*`, `ref/C*` |

[`index.html`](index.html) shows the reference images of all rounds side by side. The owner's requirements are in [`docs/design/working-screens-brief.md`](../../docs/design/working-screens-brief.md).

## Round four (2026-12-01): decisions, checks, and the identity

The owner approved the shell and the information architecture and gave eight decisions (quoted in full in the brief, tabled at the top of [`app-shell-and-ia.md`](../../docs/design/app-shell-and-ia.md)). The approval does not cover the visual identity: "cleaner now, but it remains somewhat plain". No approved layout or interaction was changed in this round.

### What changed in the spike

- **Titles are sans by default**; serif is a preference under "Display".
- **A click on a row opens the detail panel.** Enter, a double click and the panel's first action open the page.
- **Paper Review.** The four decisions are outlined buttons, each with its own shape (a solid dot, a struck ring, a half dot, a star), its word and its key; the chosen one is filled. The header always says where the work stands ("13 of 60 decided") and whether it is saved ("All saved · 12:25", "Saving…", "1 decision not saved"). Only saved decisions count. A failed save shows in four places: red in the header, a red piece on the progress line, a sentence under the decision, and a notice with "Try again" that stays until the save succeeds. To see it: in Paper Review open "Display", tick "Make the next save fail", then decide.
- **Narrower windows.** Under 1180 px the panel lies over the view; under 860 px the sidebar does too and a row's facts move under its text.
- **Contrast.** The third text level failed 4.5 to 1 on raised rows; its token was raised in every palette.

### Three candidates for the identity

The same shell, components, content and interaction in all of them. Each is a set of token values and at most a dozen rules, so the choice does not hold up the integration of the shell. They can be compared live: "Display", then "Identity", or `Ctrl K` and "Next identity candidate". The images were made with Codex's image tool, one per task, each looked at and recorded as a reference.

| Candidate | The idea | What it changes | Image | Weakest point |
|---|---|---|---|---|
| **Thread** (the spike opens with it) | The product follows things through time, so its one shape, a line with dots, also runs down a list that is ordered by time: day labels are nodes, rows hang from it, the chosen row's dot is the accent. A grotesque with ink traps (Bricolage Grotesque) is the display face: the wordmark, the name of a view, a title. | A rail in the Inbox; a dot for the current part; a new display face | `R4-1-identity-thread` | The rail only makes sense where a list is ordered by time, so Sources and Radar do not have it; the display face is the most opinionated choice of the three. |
| **Ink** | The ink identity as colour and tone only: blue-black surfaces and a soft white in place of neutral grey, and no rules at all; a region, a closed line and the chosen row are steps of tone. | Colours in both themes; closed lines become bands; larger day labels | `R4-2-identity-ink` | The quietest change; at a glance it is close to the baseline. |
| **Scale** | The identity is typographic: a large, light view name and title against medium-weight row titles (Geist), and a wordmark with "New" set back. | Sizes and weights; a taller header | `R4-3-identity-scale` | The header costs 28 px of height; light type at 34 px needs the web font (without it the fallback has no light weight). |
| Plain | The approved baseline of round three | Nothing | `R3-1`, `R3-2` | Judged "somewhat plain". |

They are not exclusive: Thread is a shape, Ink is a palette and Scale is a type treatment, so two can be combined. The spike opens with Thread because it is the one that says something about the product and not only about taste; that is a proposal, not a decision. None of this says anything about the pages the owner has not judged.

How each spike screen compares with its reference image: the Inbox with the panel matches `R4-1` to `R4-3` in layout and content; the rail, the tone and the sizes are as drawn. Paper Review keeps the composition of `R3-5` (focus header, progress line, one centred column, title, abstract, decisions, three closed lines, a line of navigation) and differs where the owner asked: sans title, decisions that can be told apart, the state of saving.

### The checks asked for before integration

All seven were run on the spike; the results, with what failed and was fixed, are in [`docs/design/shell-verification.md`](../../docs/design/shell-verification.md). In short:

| Check | Result on the spike |
|---|---|
| Accessibility | Contrast failed for the third text level and was fixed (17 states, no failure after). Names, headings, Tab order and closed regions pass. Focus was lost when the spike redrew a region; fixed. **No screen reader was used.** |
| Fallback fonts | With the web fonts removed nothing overflows or is cut, except a 143-character title after two lines in the list. |
| Smaller windows | 1280, 1024 and 768 px wide: no overflow in eight states each. 390 px: the bodies fit, the header needed a rule; this is not a phone layout. |
| Panel resizing | Drag and arrow keys; stops at 360 and 640 px; the width survives a reload. |
| Keyboard | Every key listed in the proposal was pressed and did its job. |
| Saved preferences | Density, theme, title face, identity, the facts shown and the panel width survive a reload. |
| Long content | A 300-character title, an unbroken 153-character address, 23 identifiers, a 69-character source name, German and Chinese titles: no overflow. "14 months" was cut; ages now use short units. |

These settle the design. They have to be run again on the production components; the list of what could not be checked on a spike is at the end of the verification document.

### What is needed from the owner

1. **The identity**: Thread, Ink, Scale, a combination, or none of them.
2. **When integration may start.** It touches `web/`, which the live run's server was built from, and later the labelling page. The proposal is to begin with files only (tokens and shell) and not to build or restart anything until the run ends; see the last section of the verification document.

## Round three (2026-12-01): the shell and the architecture

The owner reviewed the Inbox and Trace images and redirected the pass: the concepts still felt like internal engineering tools (a double sidebar, a flat hierarchy, too much technical metadata, an Inbox like an email client with a mandatory split view). The request was to stop redesigning single screens and to design the shell and the information architecture of the whole product, after studying Linear, Raycast, Arc and scientific research platforms for principles. The owner's words are quoted in full in the brief.

**The proposal in six lines.** The full text, with reasons and the research behind each choice, is [`docs/design/app-shell-and-ia.md`](../../docs/design/app-shell-and-ia.md).

1. **Four groups, nine parts**: Today (Edition); Discover (Radar, Opportunities, Matches); Library (Inbox, Trace); Workshop (Sources, Discovery Lab, Paper Review).
2. **Three depths of every thing**: a row (a title, one sentence, at most three short facts), a panel (the text worth reading and the record as closed, counted lines), a page (everything; for an item, the Trace with its timeline).
3. **Four kinds of view** for nine parts: list, reading, page, review.
4. **One shell**: a sidebar that closes completely, a one-line header, a detail panel that is closed until the reader opens it and can be resized, and a command palette on Ctrl K for going somewhere, finding an item, tracing a reference and running an action.
5. **Two kinds of density, kept apart**: spacing (comfortable or compact) for the product, and which facts a row shows per view. Technical facts are off by default.
6. **Identity without decoration**: graphite and one accent; one recurring shape, a thin line with a dot, for where you are, what is chosen, an item's history and progress; a serif face only for the title of the thing being read.

### Open the spike

`shell.html`, in a browser. The sidebar switches parts. Try: `Ctrl K`; `[` and `]`; a click on a row; `J`, `K`, `Space` and `Enter` in a list; `/` to filter; "Display" for density, the facts of a row, sans or serif titles, the theme and the identity candidate; drag the left edge of the panel. In Paper Review: `1`, `2`, `3`, `S`, `J`, `K`, `U`, `?`.

A state can be opened directly (add `identity=plain`, `thread`, `ink` or `scale`; `stress=1` for rows of unusual length; `fonts=0` for the fallback faces): `shell.html#inbox?panel=1&nav=0`, `#inbox?density=compact&show=source,age,id,state,published`, `#inbox?palette=1`, `#trace/item`, `#review`, `#sources`, `#edition?theme=light`, `#radar?panel=1&titles=sans`.

Edition, Radar, Opportunities, Matches and Discovery Lab are not built; their rows are invented to show how they sit in the shell, and the spike marks them "illustrative".

### Reference images of round three

Made with Codex's image tool on 2026-12-01, one image per task, each looked at and recorded as a reference. The JPEG copies are tracked; the PNG originals stay local.

| Image | Shows | Checked against the redirect | Weakest points |
|---|---|---|---|
| `R3-1-shell-sidebar` | Concept A: the sidebar with nine parts in four groups, the Inbox as a calm list | One sidebar; no table, badges or metadata columns; one sentence per row | Day labels are larger and heavier than asked; row titles are a little bold; the sidebar is slightly wider than 216 px. |
| `R3-2-shell-focus-peek` | The same shell with the sidebar closed and the panel open on a row; the serif title | Navigation gone; the panel is one of two columns only because it was opened; metadata is two closed lines | Row titles are semibold; the key hint for "Open source" reads as a zero. |
| `R3-3-shell-topbar` | Concept C: no sidebar, a top line of four spaces | The calmest of the three | Only the current space's parts are visible; "Trace" beside the title is easy to miss and was drawn in the serif face. |
| `R3-4-shell-trace` | The Trace page in shell A: the timeline kept, the record as closed lines | Timeline preserved; one event shows technical detail, the rest do not | The times and the record values are heavy in the mono face. |
| `R3-5-shell-review` | Paper Review in the same system, sidebar closed | No form controls or boxes; one paper; keys shown | The abstract is shorter than a real one, so the page looks emptier than it will be. |

### What was measured in the spike

In the browser pane at 1440 by 900, with Instrument Sans, Instrument Serif and Geist Mono loaded (2026-12-01):

- All nine parts render in one shell, in both themes, with no script error. The only failed request is the Tailwind import line of the token file, which a browser cannot follow; that is expected.
- Inbox: 11 rows visible in comfortable density (rows of 62 and 81 px), 21 of the 21 sample rows in compact (29 px). A 143-character title is complete on two lines. The facts of all rows start at the same x position. No sideways scroll.
- Keys: `J`, `J` puts the selection on the third row; `Space` opens the panel on it (columns 216, 784 and 440 px); `J` moves the panel to the next row; the arrow keys on the splitter widen it by 16 px a press and stop at the limits; `Esc` closes it; `[` closes the sidebar, makes it inert and moves the search trigger into the header; `Ctrl K` opens the palette with the cursor in it; "wake" finds five items; a pasted arXiv address offers "Trace"; `Enter` opens the Trace page.

Not verified: the token file in a Tailwind build; windows narrower than about 1,100 px; a screen reader; the fallback faces without a network.

### What the owner needs to decide

The eight questions are at the end of [`docs/design/app-shell-and-ia.md`](../../docs/design/app-shell-and-ia.md). The three that shape everything else:

1. **The shell**: a sidebar that folds away (recommended, `R3-1` and `R3-2`), or a top line of four spaces (`R3-3`).
2. **The serif title**: yes or no. It is the choice most open to taste; the spike switches between the two under "Display".
3. **The four groups and their names**: Today, Discover, Library, Workshop.

## Round two (2026-12-01): dense tables for three screens

**Superseded by round three.** The owner's redirect asks for less technical metadata in view, not for a better table, so this round is kept as a record and as the dense end of the density range (the compact Inbox of round three with every fact turned on). Its three files are in [`round2/`](round2/): `screens.html`, `tokens.candidate.css` and `primitives.candidate.css`.

On 2026-12-01 the owner asked for the design work to continue on the stated requirements without waiting for a verdict on round one. This round therefore chose one direction, refined it, and brought it to a state that can be judged on a real page.

**Chosen: C, Workbench, with one change. The facet column of its Inbox is replaced by a one-line filter bar (taken from A).**

What stays from C: the navigation column, the Trace as a page of its own with the events as its spine, and regions that are separated by space and one rule instead of boxes. What goes: the facet column with counts, and the section index of the Trace.

Why, on the six requirements:

1. **Hierarchy.** Each screen has one line that names it, one primary region (the table; on the Trace, the title and the status sentence) and quiet secondary regions. C's Trace had the clearest reading order of the three directions, and that order is kept.
2. **Rhythm.** One 4 px scale: 8 px between controls, 12 to 16 px between a heading and its content, 24 px between regions and as the page gutter. Every table row has the same height.
3. **Readability.** The Inbox table needs its full width. On the real screen a title was cut after about 40 characters, and the date and state columns were cut too (notes, Inbox 1 to 3). A facet column of about 260 px would take a fifth of the table's width and bring that cutting back. The full-width table fits a 143-character title on two lines beside seven other columns at 1440 px.
4. **Density.** 17 rows at 1440 by 900 in the list, 16 while searching; the Trace shows the header, the status, the events and six more sections above the fold.
5. **Separation.** Filters are one line of controls, the table has one rule under its column heads, and a panel is a heading with a rule. No region is boxed.
6. **Finish.** One accent, used for four things only: the current screen, the keyboard focus, the one primary action, and "new". A state is a dot and a word, not a coloured pill. Words are in a sans face; identifiers, dates and figures in a mono face.

Why the facet column goes, beyond the width: there are 56 sources, so a facet list of sources is a second long table (the risk the round-one text named), and facet counts need an endpoint that does not exist. It can come back as an optional column on a wide screen once the counts exist. Why the Trace's section index goes: with two columns and empty panels on one line, the page is 1,030 px tall at 1440 by 900, so an index would cost a column and save almost no scrolling.

A and B were not chosen. A's Trace is a pane over the list, which leaves the nine sections of a trace less width than a page does, and its look is closest to the one that was rejected. B folds the columns into a line of metadata, so a column cannot be scanned or sorted. B's calm two-line row is kept in one respect: a title may take two lines.

This is a judgement on the stated requirements, not a measurement.

## Reference images of round two

Made with Codex's image tool on 2026-12-01, one image per task, each looked at and recorded as a reference. The JPEG copies are tracked; the PNG originals stay local.

| Image | 1 | 2 | 3 | 4 | 5 | 6 | Weakest points |
|---|---|---|---|---|---|---|---|
| `R2-1-inbox-dark` | yes | partly | yes | yes (16 rows) | yes | yes | Row heights vary (39 to 52 px) although one height was asked for; the right gutter is 16 px, not 24; "+7" is drawn inside the chip's outline. |
| `R2-2-trace-dark` | yes | yes | yes | yes (header, status and seven sections) | yes | yes | Pipe characters separate the parts of two rows; "not stored" is set in the mono face; the lower left is empty. |
| `R2-3-sources-dark` | yes | partly | yes | yes (summary band and 12 rows) | yes | yes | Second attempt. Row heights still vary (38 to 51 px); pipe characters in the AI backends rows. |
| `R2-4-inbox-light` | yes | partly | yes | yes (16 rows) | yes | yes | Row heights vary; the right gutter is 16 px. The navigation came out grey on a near-white page, the reverse of what was asked; it reads better, so the light tokens follow the image. |

The first Sources image failed point 2 (five source names wrapped onto two lines, rows of very different heights, "Pause" offered on sources that cannot run). It was made again and the first file is kept locally only.

The image tool does not hold an exact row height or exact colours. The static page does, so points 2 and 4 are settled there:

## The static page, measured

`round2/screens.html` at 1440 by 900 in the browser pane, with Instrument Sans and Geist Mono loaded (2026-12-01):

- **Inbox, list:** 17 whole rows visible, every row 44 px; the 143-character title complete on two lines (title column 474 px); no cell cut; no sideways scroll.
- **Inbox, search:** 16 whole rows; title column 490 px, no title cut; the note is one line.
- **Trace:** the title on two lines; above the fold are the lookup line, the header, the status, Events, Links, Evidence, Screens, Identifiers and sources, Versions and Observations. The page is 1,030 px tall; "Record as missed" starts at 885 px.
- **Sources:** the summary band and 12 whole rows of 44 px; one cell cut after two lines (an error of 47 characters in a 149 px column; the whole text is in its tooltip).
- **Contrast** (WCAG 2 ratio, computed from the token values). Dark: text on page 16.2, grey text on page 7.4, grey text on a raised row 6.3, accent on page 11.1, text on the accent 9.5. Light: text on page 17.4, grey text on page 5.9, grey text on a raised row 5.1, accent on page 5.2, white on the accent 5.3.

Not verified:

- The token file was not run through Tailwind, because nothing under `web/` may change. The two new theme names (`--color-border-subtle`, `--leading-tight`) are untested in the build.
- Widths other than 1440 px. Below about 1,200 px the tables scroll sideways.
- The fallback faces. Segoe UI is wider than Instrument Sans, so without the web font a long title is cut earlier.
- Behaviour (one click opens a row, a type-ahead source list): described below, not built.
- The edge of a control has a contrast of 1.4 to 1 against the page, under the 3 to 1 that WCAG asks of a control's boundary.

## What each readability note gets

"Inside" means the change is in `tokens.css` or inside a primitive. "View" means a file under `web/src/features/` or `web/src/routes/` changes too. "Server" means it is not a matter of design.

**Inbox**

| Note | Answer | Where |
|---|---|---|
| Title clips early | A title takes two lines of the same size in a 44 px row, then cuts with an ellipsis; the whole title is in a tooltip. The title column takes the room the others leave. | Inside (DataTable), view (width words) |
| Dates are cut | Fixed column steps; a date with a time has 144 px, in the mono face. | Inside, view (width words) |
| State is cut; no sign of sideways scroll | The table fits at 1440 px without scrolling sideways. A sign for narrower windows is not designed. | Inside; open |
| Identifiers repeat | One chip (scheme in grey, value in mono) and "+N"; `url` is never shown in the list; chips have a gap. All identifiers are in the Trace. | View (`columns.tsx`), inside (Badge) |
| A wall of grey badges | One state per row: a solid dot with "embedded", a hollow ring with "stored" in grey. No fills. | View, inside (StatusDot) |
| One click only selects | One click opens the row. | Inside (DataTable) |
| Filters reset on the way back | Not a matter of styling. The Trace stays a page, so the filters go into the address. | View (`useInbox`) |
| 56 sources in one list; kinds go stale | The select becomes a type-ahead list from about a dozen options, grouped by role. The list of kinds should come from the server. | Inside (Select), view (groups), server (kinds) |
| A search adds three lines | One grey line: the sentence, then the vector note as a state. Rank heads are one line ("KW rank", "Vec rank"). While searching, the ranks take the place of "First seen". | View |
| "N new" moves the table | The counter and "Reload" sit in the header line. Nothing moves. | View |
| Title and description take 60 px | One line of 32 px. | Inside (PageHeader) |

**Trace**

| Note | Answer | Where |
|---|---|---|
| Amber for an expected state | The status is a neutral block with a grey rule and a track of stages (solid: done; ring: not yet). Amber is for "lost" only. The view cannot tell the two apart today. | Inside (Notice, StatusDot), server and view (a flag for "not yet") |
| The sentence appears twice | An empty Screens panel is one line: "Not screened yet." | View |
| Empty panels cost height | An empty panel is one line (title and reason). Panels stand in two columns: records that need width on the left, short facts on the right. | Inside (Panel, Split), view |
| Raw JSON | Each common event is a sentence with a grey detail line; a value is text. The page shows the target; the sentences are work in `traceModel.ts`. | View |
| Minute precision | The time column has room for seconds (144 px, mono). | View (`format.ts`) |
| Cells are cut | The short record tables of the Trace wrap: a row is as tall as its text. | Inside (DataTable, new option), view |
| Narrow note field; the form stays | The field takes the width of the row. Locking the form after a record is behaviour. | Inside (TextField in a FilterBar), view |
| The lookup field is empty | The field shows the reference of the item on the page. | View |
| The external link is easy to miss | It sits in the line under the title, in the text colour, underlined, with an arrow. | Inside (ExternalLink), view (placement) |

The build warning about chunk size is not a matter of design and is left alone.

## Applying round two (kept for the record)

The round-two candidate maps onto the design layer as follows.

1. **`round2/tokens.candidate.css` replaces `web/src/design/tokens.css`.** Every property of the current file is there under the same name. Five are new: `--tnl-border-subtle`, `--tnl-line-height-tight`, `--tnl-row-height-compact`, and the theme names `--color-border-subtle` and `--leading-tight`. The two faces would come as files with the app (two font packages under the SIL Open Font License), not from a network.
2. **The inside of each primitive is rewritten to match its block in `round2/primitives.candidate.css`.** The blocks are in the order of the folder and name their file. Seven blocks need something a primitive does not have yet (marked ADDS in the file):
   - `StatusDot`: an option to show its label beside the dot. This is how every state is shown.
   - `Badge`: an identifier variant (scheme and value) and the "+N" chip.
   - `DataTable`: column width words in six steps (64, 88, 116, 144, 176 px and "the rest") in place of three; a `wrap` option; one click opens.
   - `Panel`: a count beside the title; a one-line form for an empty panel; a title variant for the item's own title.
   - `KeyValue`: a `mono` option.
   - `Select`: a segmented form for up to four options; type-ahead from about a dozen.
   - A `Columns` layout (three equal columns with a rule between them).
3. **View edits.** They are small and listed in the tables above. In short: `inbox/columns.tsx` (identifier chip, one state, width words, rank heads, no "First seen" while searching), `inbox/InboxView.tsx` (counter into the header, one search line), `trace/TraceView.tsx` (two columns, which panel goes where, empty panels, state track, link placement), `trace/traceModel.ts` (event sentences, seconds), `sources/SourcesView.tsx` (summary band above the tables, backends as one line each, state as dot and word), `routes/__root.tsx` (the word "Live" beside the dot).

Steps 1 and 2 alone already give the palette, the type, tables without boxes, two-line titles, one-line header and filter bar, panels without boxes and the new timeline. The tuned column widths, the single state and the Trace in two columns come with step 3.

## What remained for the owner to decide in round two

These questions are overtaken by round three, except the typefaces (2), "done" without a colour (3), the accent (4) and the light theme (5), which round three keeps as proposed.

1. **The direction.** Workbench with a one-line filter bar instead of the facet column, and a Trace page without the section index. Yes, no, or what to change.
2. **The typefaces.** Instrument Sans for words and Geist Mono for identifiers, dates and figures, carried as files with the app. Both are free under the SIL Open Font License; they add two packages to `web/`.
3. **"Done" without a colour.** There is no green: a finished state is a solid dot in dimmed white, "not yet" a hollow ring. Amber means "waits for you", red means lost or failing, the accent means "running now".
4. **The accent.** Cyan `#5cd4f0` on dark, `#08758e` on light.
5. **The light theme.** The page is the lightest surface and the navigation a step darker, as in `R2-4`.
6. **While searching, "First seen" gives its place to the two ranks.** Without this a 140-character title is cut at about 120 characters in search results at 1440 px.
7. **The Trace status.** Showing "not yet" in neutral and "lost" in amber needs the server to say which one it is.
8. **Sources.** Backlog, coverage gaps and AI backends as a band above the source tables, not below 56 rows.
9. **The edges of controls** have less contrast than WCAG asks of a boundary (1.4 to 1). Raising it to 3 to 1 makes every field and button more present.
10. **The list of view edits.** Applying the design is more than the token file and the primitives; the edits in "Applying it" belong to the same step.

Not designed in this round: windows narrower than about 1,200 px, the phone layout (step 6 of the build order), and the labelling page.

## Round one (2026-11-30)

Three directions that differ in layout, not in colour, each as two images (Inbox and Trace), dark.

**A. Ledger.** A full-width table under a slim one-line filter bar; the trace opens as a wide pane over the list, which stays in reach on the left. It is the most direct answer to "show me everything": the most rows per screen and every column at once. Its risk is that it stays closest to the table look that was judged a dense internal tool.

**B. Reader.** List and detail side by side at all times. The list uses two-line rows (title, then one quiet line of metadata and badges); the right column reads like a page. It is the calmest and the most readable, and it feels most like a product rather than a tool. It pays for that with fewer visible rows and with columns folded into the metadata line, so sorting by a column is less obvious.

**C. Workbench.** A slim navigation rail and a facet column with counts beside the full table; the trace is its own page, with a section index on the left and the timeline as the spine. Filters, table and panels are the most clearly separated of the three, and the counts on the facets tell the reader where the items are before they filter. It is the most structured, and it needs care so that the facet column does not become a second crowded table.

Checked by the lead against the brief's checklist (1 hierarchy, 2 rhythm, 3 readability, 4 density, 5 separation, 6 finish). "Yes" means the image meets the point; the notes say where it is weakest.

| Image | 1 | 2 | 3 | 4 | 5 | 6 | Weakest points |
|---|---|---|---|---|---|---|---|
| `A1-ledger-inbox` | yes | yes | yes | yes (19 rows) | yes | yes | The accent is used on every source name, and the status dots are brighter than the rule allows. |
| `A2-ledger-trace` | yes | yes | yes | yes | yes | yes | The list behind the pane is not dimmed; the timeline shows no times. |
| `B1-reader-inbox` | yes | yes | yes | yes (16 rows) | yes | yes | Made twice: the first version showed 14 rows and failed point 4. Rows are tight; the metadata line is small. |
| `B2-reader-trace` | yes | yes | yes | yes | yes | yes | The selected row's title differs from the detail title (a slip of the mock-up). |
| `C1-workbench-inbox` | yes | yes | yes | yes (17 rows) | yes | yes | The eight identifier badges are too small to read; the second line of a long title is set smaller; the image is 1487 × 1058, not 16:10. |
| `C2-workbench-trace` | yes | yes | yes | yes | yes | yes | Two type faces mix in the status and screens lines; the rules between blocks are a little strong. |

All six were made with Codex's image tool on 2026-11-30, one image per task, and recorded as references. The round-one recommendation was C with three corrections: identifier badges at a readable size (a few and "+N"), one title size per row, and lighter rules between the trace blocks. Round two carries out all three.

## Owner's verdict

- **2026-12-01, on the Inbox and Trace images:** an improvement, but still internal engineering tools and not a premium product. Keep the Trace timeline. Design the shell and the information architecture of the whole product instead of single screens. The full text is in the brief; round three answers it.
- **2026-12-01, on round three:** the shell and the information architecture are approved, with eight decisions (Shell A; the four groups with Trace in the navigation; sans titles by default; a click opens the panel; cyan provisionally; comfortable by default; sources that need attention first; the order of work accepted). The visual identity is not approved: "cleaner now, but it remains somewhat plain". Paper Review is to make its actions distinguishable and the state of saving always clear. Seven checks are required before integration. The full text is in the brief.
- **On round four (the identity candidates):** not given yet.
