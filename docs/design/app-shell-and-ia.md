# Application shell and information architecture: a proposal

Written 2026-12-01, round three of the design pass. It answers the owner's redirect of the same day (quoted in full in `working-screens-brief.md`): stop redesigning single screens, and design the shell and the information architecture of the whole product. The research it rests on is in `product-research.md`.

Nothing here is applied. It can be judged in three places:

- five reference images, `spikes/working-screens/ref/R3-*.jpg`;
- a working spike, `spikes/working-screens/shell.html`, with the sidebar, the command palette, the detail panel, the density settings and all nine parts;
- the candidate design system it is drawn from: `tokens.candidate.css` and `components.candidate.css` in the same folder.

## The owner's decisions (2026-12-01)

The owner approved the shell and the information architecture, and did not approve the visual identity ("cleaner now, but it remains somewhat plain"). The full text is in `working-screens-brief.md`. The eight decisions, and where each is now in the spike:

| # | Decision | In the spike |
|---|---|---|
| 1 | Shell A, with the sidebar that closes completely and the focus state | As built |
| 2 | The four groups; Trace stays in the navigation | As built |
| 3 | Sans titles by default; serif as a display preference | The default is sans; "Display" offers serif |
| 4 | A click opens the detail panel; the page on Enter and by an explicit action | Changed: a click always opens the panel; Enter, a double click and the panel's first action open the page |
| 5 | Cyan, provisionally | Unchanged |
| 6 | Comfortable by default, compact available | As built |
| 7 | Sources that need attention first | As built ("Needs you" is the first group) |
| 8 | The order of work | Accepted; nothing is integrated yet |

Also asked for, and done in the spike: the decisions of Paper Review can be told apart (each has its own shape, word and key, and the chosen one is filled); the state of saving is always in the header ("All saved · 12:14", "Saving…", "1 decision not saved"); the count of decided papers counts only saved decisions; a failed save puts a red piece on the progress line, a sentence under the decision and a notice with "Try again" that stays until the save succeeds.

Still open, by the owner's own words: the visual identity (three candidates are in `spikes/working-screens/README.md`), and the look of every page the owner has not judged. The checks asked for before integration are in `shell-verification.md`.

Where the sections below describe a click that follows the panel's state, or a serif title as the default, the table above replaces them.

## What was wrong, in the owner's words, and the answer in one line each

| Criticism | Answer |
|---|---|
| A double sidebar | One sidebar. It closes completely. |
| A flat hierarchy | Every thing has three depths: a row, a panel, a page. Each shows more than the one before and nothing twice. |
| Too much technical metadata | A row never shows an identifier, a state or a rank unless the reader turns it on. Technical records sit behind named, counted lines that open on request. |
| An Inbox like an email client, with a mandatory split view | The Inbox is a list of titles with one sentence each. The panel is closed until the reader opens it. |
| Compact rows, repeated metadata | Two densities. Rows are grouped (by day, by role), so the repeated value is said once, in the group's label. |
| An oversized detail panel | The panel opens at 440 px, can be dragged between 360 and 640 px, and closes with Esc. |

## The architecture

### Four groups, nine parts

The parts are grouped by what the reader is doing, and the sidebar shows them in this order.

| Group | Part | What it is | Kind of view |
|---|---|---|---|
| Today | **Edition** | What changed and what needs a decision; the editorial home | Reading |
| Discover | **Radar** | Capabilities, and how the evidence for each is moving | List |
| Discover | **Opportunities** | Opportunity cards with their cheapest proof | List, then a page |
| Discover | **Matches** | A capability set against a problem, constraint by constraint | List |
| Library | **Inbox** | Every stored item | List |
| Library | **Trace** | The whole history of one item; also "why is it not here?" | Page |
| Workshop | **Sources** | The health of the sources and the work waiting | List |
| Workshop | **Discovery Lab** | The benchmark, the experiments and the audits | List |
| Workshop | **Paper Review** | Labelling papers one at a time | Review |

The other screens of the design spec have a place in the same four groups when they are built: Problems under Discover; Theses and triggers, Lab and Scoreboard under Today, beside the Edition; Settings under Workshop. Search is not a screen: it is the command palette. A group of pinned views (a saved filter of a list) can appear above the groups once views can be saved.

### Three depths of every thing

An item, a capability, an opportunity, a match, a source and an experiment are all shown the same way:

1. **Row.** What it is (a title), one sentence that helps decide whether to open it, and at most three short facts. A fact must read without a column head: "2 h", "arXiv", "1,902 in 24 h".
2. **Panel.** Opened for the chosen row. The title in the serif face, where it stands in one sentence, the text worth reading (an abstract), then closed lines for the record ("Identifiers 8", "History 6 events"), and the actions with their keys.
3. **Page.** Everything. For an item this is the Trace: the timeline, kept as the owner asked, and the record in sections that open one by one.

### Four kinds of view

Every part is one of four kinds, so nine parts need four layouts, not nine.

- **List** (Inbox, Radar, Opportunities, Matches, Sources, Discovery Lab): grouped rows, a filter, display options, the optional panel. A list that describes a system (Sources, Discovery Lab) begins with one sentence that says how the system is, with the figures folded under it.
- **Reading** (Edition): one column of at most 720 px with a serif headline of modest size, and the same rows as everywhere else under short section labels.
- **Page** (Trace, later an opportunity card): a reading column with the timeline, and a narrower column for the record.
- **Review** (Paper Review, later the missed-discovery post-mortem): one thing in a centred reading column, decided with single keys, a thin line of progress under the header, the sidebar closed by default, and the criteria in the same optional panel.

## The shell

Three columns: sidebar, view, detail panel. Only the view is always there.

| Region | Open | Closed | How |
|---|---|---|---|
| Sidebar, 216 px | Wordmark, a search trigger, the nine parts in four groups as text, one line of system state | Gone; a toggle and the search trigger move into the header | `[`, the button, or the palette |
| Header, 56 px | Where you are (group / part), how much is here, then Filter, Display and the panel toggle | Always shown | |
| Detail panel, 360 to 640 px | The second depth of the chosen row | Gone; the list takes the room | `]` or Space, Esc, the button; drag the edge or use the arrow keys on it |
| Command palette | Over the page | | Ctrl K |

A click on a row opens the detail panel on it (the owner's decision 4). Enter, a double click and the first action of the panel open the row's page. The panel closes with Esc.

### Three concepts were drawn

| Image | Concept | Verdict |
|---|---|---|
| `R3-1-shell-sidebar` | **A sidebar that folds away.** All nine parts in view, in four groups. | Recommended. |
| `R3-2-shell-focus-peek` | **Focus.** No sidebar; a breadcrumb, the search trigger, and the panel open on a row. | Not a rival: it is concept A with the sidebar closed and the panel open. The spike shows both states of one shell. |
| `R3-3-shell-topbar` | **A top line of four spaces.** No sidebar at all; the parts of a space sit beside the page title. | The calmest image, but only the current space's parts are visible, and a ninth part is two steps away. Kept as the alternative. |

Two more images place other parts in the recommended shell: `R3-4-shell-trace` (the Trace page, with the timeline) and `R3-5-shell-review` (Paper Review).

### The command palette

One input for four jobs, in this order of results: **trace** a pasted reference ("why is it not here?"), **go to** a part, **find** an item by its title, **run** an action (sidebar, panel, density, theme, record a missed discovery). Each action shows its key. Typing `/` in a list filters that list instead.

### Keys

| Key | Does |
|---|---|
| Ctrl K | Opens the command palette |
| `[` and `]` | Close or open the sidebar, the detail panel |
| J, K or the arrows | Move through a list |
| Space | Opens or closes the panel for the chosen row |
| Enter | Opens the page of the chosen row |
| `/` | Filters the list in view |
| Esc | Closes the palette, a menu, then the panel |
| 1, 2, 3, S, J, K, U, ? | Paper Review: decide, top pick, next, back, next undecided, criteria (as today) |

## Progressive disclosure, as rules

1. A row shows no identifier, no state and no rank by default. The reader can turn each on under Display, where they are marked "technical".
2. A state is shown when it is an exception. A source that runs normally shows no state word; one that needs the owner is in the group "Needs you" at the top.
3. A record that is not read every time is a closed line with its name and its count. "Evidence none" is one line, not an empty table.
4. The technical detail of the timeline (job numbers, model names) is hidden behind one control for the whole history.
5. A system is summed up in one sentence before any figure is shown.
6. Nothing is shown at two depths at once: while the panel is open, the row does not grow.

## Density

Two settings, kept apart (the research found the two are often confused).

- **Spacing**: comfortable (the default) or compact, for the whole product. It changes the list only: reading text and controls keep their size. Measured at 1440 by 900: 11 rows in comfortable, 21 of the 21 sample rows in compact with room for about 26.
- **What a row shows**: chosen per view under Display. With every fact on and compact spacing, the Inbox is the dense table of round two, for the days when that is wanted.

## Identity without decoration

- **Graphite and one accent.** Near-black cool graphite, cool white, one cyan. The accent marks four things only: where you are, what is chosen, progress, and keyboard focus.
- **The thread.** The one recurring shape is a thin line with a dot: the marker of the current part, the marker of the chosen row, the timeline of an item, the stages an item went through, the progress of a review. It is the product's idea (follow a thing through time) and it is never ornament.
- **Faces with one job each.** A grotesque sans for the interface, for everything in a list, and (the owner's decision 3) for the title of the thing being read. A mono face for an identifier, a time, a count and a key, never for a sentence. A modern display serif is kept as a display preference for titles only: never larger than 34 px, on cool graphite, not on paper.
- **No decoration.** No gradient, glow, texture, illustration or icon beyond three functional glyphs. Two shadows exist, under the palette and under a menu. The only motion is a panel or the sidebar opening (140 ms), and it is off under "reduce motion".
- The ink motion of the landing and the Edition cover is unchanged and is not part of the shell.

## The design system

**Tokens** (`tokens.candidate.css`): every property of today's `web/src/design/tokens.css` under the same name, plus new ones for a third text level, the serif face, the reading sizes and measure, the title face switch, the list density, the panel's widths, the page margin, a scrim and the two shadows. Density and the title face are switches on the root element that change tokens, so no component knows about them.

**Components** (`components.candidate.css`), with what exists today:

| Component | Today | Change |
|---|---|---|
| AppShell, Sidebar, NavGroup, NavLink | `AppShell`, `NavLink` | Rebuilt: three columns, two of them closable; groups |
| Header | `PageHeader` | One line: breadcrumb, note, controls |
| SearchTrigger, CommandPalette | none | New |
| List, ListGroup, Row, Fact | `DataTable` for everything | New, for browsing. `DataTable` stays for true tables (Discovery Lab results) |
| DetailPanel, Splitter | `Split` | New: optional, resizable, keyboard-operable |
| Disclosure | `Panel` | New. Replaces the boxed panel for records |
| Title, Prose, SectionLabel, Meta | `Text` | New: the reading surfaces |
| Timeline | `Timeline` | Kept; restyled; one control for technical detail |
| Status, Stages | `StatusDot`, `Badge` | A state is a dot and a word; `Badge` for states goes |
| KeyValue | `KeyValue` | Kept; a mono and a right-aligned form |
| Button, IconButton, Chip, Kbd | `Button` | Quiet by default; one primary per screen at most |
| Menu, Segmented, TextField | `Select`, `TextField` | Display options; filter field |
| Choices, Progress, Pager | none | New, for the review kind |
| Sparkline, Summary | none | New |

**Round five (2026-12-01)** reworked the look and added the parts below. Their look is a candidate, like everything else in the spike, and is not approved. Their behaviour follows the approved architecture: the panel opens only on something chosen, and a row measures the view it is in.

| Component | What it is |
|---|---|
| Sheet | The view and the detail panel are sheets on a darker canvas; the gap between them is the splitter. Two tokens (`--tnl-sheet-inset`, `--tnl-radius-xl`) turn them back into flush panes. |
| LiveIntake | The foot of the sidebar: the live run in one line and items per hour over the last day. |
| NavLink count | The count that matters today beside a part, in the attention colour when it waits for the owner; read out with its meaning. |
| Trend, Evidence, Ladder | A capability's two figures: twelve weeks of mentions with the change of the last four, and the four steps from claimed to measured on silicon. |
| Masthead, Figures, Lead, Story, Numbered | The Edition's front page: date and headline, the day in four figures, the one raised lead, stories that open the panel, the numbered under-noticed. |
| MiniList | A few items inside the panel, title and where each came from. |

The Paper Review page (`server/src/tnl/data/label.html`) was read and not changed. Everything it has maps onto these components: header with count and progress (Header, Progress), the list of papers and the criteria (DetailPanel), title and abstract (Title, Prose), decisions with keys (Choices, Kbd), the three questions, reasons and note (Disclosure), back and next (Pager), the lock confirmation (a Summary with one primary Button).

## Where each requirement is met

| The owner asked for | Where |
|---|---|
| Progressive disclosure of technical information | Three depths; the six rules above; Display marks technical facts |
| Collapsible navigation | The sidebar closes to nothing; `[` |
| Optional and resizable detail panels | DetailPanel and Splitter; closed by default |
| Adjustable information density | Spacing for the product, facts per view |
| Refined typography and spacing | Three faces with one job each; a reading measure of 64 characters at a line height of 1.62; a 4 px scale |
| Better hierarchy and scanability | One sentence per row; grouped rows; facts that line up; exceptions first |
| Global search and a command palette | Ctrl K, one input, four jobs |
| Consistent tokens and reusable components | One token file, one component file, four kinds of view |
| A distinctive identity without decoration | Graphite, one accent, the thread, the serif title |
| Neither an internal tool nor a card dashboard | No boxes, cards, badges or pills anywhere; no table for browsing |
| One coherent product; Paper Review in the same system | All nine parts are in the spike in the same shell; the mapping above |

## What is measured, and what is not

Measured in the browser pane at 1440 by 900 with the three faces loaded (2026-12-01): the nine parts render in one shell in both themes; 11 rows visible in comfortable density and 21 in compact; a 143-character title is complete on two lines in the list; the facts of all rows start at the same x position; the panel opens at 440 px and stops at its two limits (tested at 320 and 640 px; the lower limit was raised to 360 px afterwards and not tested again); J and K move the selection, Space opens the panel on the chosen row, the arrow keys on the splitter resize it, Esc closes it, `[` closes the sidebar and moves the search trigger into the header, Ctrl K opens the palette with the cursor in it, typing "wake" finds five items, pasting an arXiv address offers "Trace", and Enter opens the Trace page. There were no script errors.

Not verified:

- Radar, Opportunities, Matches, Discovery Lab and the Edition are not built; their rows are invented to show how they would sit in the shell, and the spike marks them "illustrative".
- The token file was not run through Tailwind (nothing under `web/` may change).
- Windows narrower than about 1,100 px, and the phone layout.
- A screen reader. The roles are in the markup (listbox, separator, dialog, combobox) but were not tested with one.
- Whether saved views, the facet counts or seconds in event times can be delivered by the server.

## What the owner was asked to decide (answered on 2026-12-01, see the top)

1. **The shell**: concept A (a sidebar that folds away, with Focus as its closed state), or concept C (a top line of four spaces).
2. **The four groups and their names**: Today, Discover, Library, Workshop. And whether Trace is a part in the sidebar or only a depth of an item, reached from a row and from the palette.
3. **The serif title**: yes or no. The spike switches between serif and sans under Display. This is the choice most open to taste, and the one closest to the look that was rejected before; it is used on graphite, at modest sizes, and only for the title of the thing being read.
4. **What a click on a row does**: follow the panel (as proposed), always open the page, or always open the panel.
5. **The accent**: cyan, as before.
6. **The default density**: comfortable, with compact one setting away.
7. **Exceptions first in Sources** ("Needs you" above the roles), and no state word on a source that runs normally.
8. **The order of work after a yes**: the tokens and the shell first (AppShell, Header, Sidebar, CommandPalette), then List and DetailPanel, then the Inbox, Trace and Sources moved onto them, then Paper Review.
