# Product research for the application shell

Written 2026-12-01 for the design pass. The owner asked for the design quality and interaction principles of Linear, Raycast, Arc and modern scientific research platforms to be studied, and for principles to be taken from them, not layouts.

**How it was done.** One Codex research task (read-only, with web access) on 2026-12-01. Every source below is marked VERIFIED: the page was fetched in that run and says what is claimed. Two addresses failed in the run (a Linear keyboard page answered 404, a VS Code page timed out); other pages covered both claims. Nothing here was tested in the products themselves. The last section of each group, "What we take", is this project's own conclusion.

## 1. Linear: a dense tool that stays calm

| Principle | How the product carries it | Source |
|---|---|---|
| The work dominates the shell. | Inactive sidebar entries are dimmed, separators softened, tabs made more compact, so navigation recedes once a view is reached. | [Behind the latest design refresh](https://linear.app/now/behind-the-latest-design-refresh) VERIFIED |
| Colour is used sparingly and content stays crisp. | Less tint in neutral surfaces, more contrast for text and icons; themes are generated from a base colour, an accent and a contrast value. | [How we redesigned the Linear UI](https://linear.app/now/how-we-redesigned-the-linear-ui) VERIFIED |
| A dense list is configurable per view. | Display options control the properties shown, the order and the grouping; the choice persists. | [Display options](https://linear.app/docs/display-options) VERIFIED, [changelog 2024-03-20](https://linear.app/changelog/2024-03-20-new-linear-ui) VERIFIED |
| Useful cuts of the data are kept. | A filtered list is saved as a named view; rows are grouped by a property and groups collapse; recurring views are pinned in the sidebar. | [Custom views](https://linear.app/docs/custom-views) VERIFIED, [Favorites](https://linear.app/docs/favorites) VERIFIED |
| Inspection is reversible. | Space toggles a preview of the chosen row; holding it previews only while it is held. | [Custom views](https://linear.app/docs/custom-views) VERIFIED |
| The keyboard is learnable. | One shortcut opens a searchable command menu, another the search; menus show the shortcut beside each action. | [Invisible details](https://linear.app/now/invisible-details) VERIFIED, [Search](https://linear.app/docs/search) VERIFIED |

**What we take.** A sidebar of text that dims when it is not in use and can be closed. Rows grouped by a property (the day, the role), so that a value is said once in a group label and not on every row. Display options per view: which facts a row shows, and how dense it is. A preview on Space. Shortcuts printed beside the actions they run.

## 2. Raycast: the command palette

| Principle | How the product carries it | Source |
|---|---|---|
| One place to start typing. | One focused input finds applications, commands, files and links; arrows move, Enter runs. | [Search bar](https://manual.raycast.com/search-bar) VERIFIED |
| Ranking adapts to use. | Fuzzy matching, exact aliases first, favourites in the empty state. | [Search bar](https://manual.raycast.com/search-bar) VERIFIED |
| Every result has an obvious first action. | Enter runs the first action; a second shortcut opens the other actions of the chosen result, grouped, each with its key. | [Action panel](https://manual.raycast.com/action-panel) VERIFIED, [ActionPanel API](https://developers.raycast.com/api-reference/user-interface/action-panel) VERIFIED |
| Detail is revealed when it helps a decision. | A list can toggle a detail pane for the chosen item; Raycast recommends moving a row's accessories into that pane while it is open. | [List API](https://developers.raycast.com/api-reference/user-interface/list) VERIFIED, [Detail API](https://developers.raycast.com/api-reference/user-interface/detail) VERIFIED |
| Speed is part of the interaction. | A background index keeps search responsive; nothing stale is shown when the window appears. | [A technical deep dive](https://www.raycast.com/blog/a-technical-deep-dive-into-the-new-raycast) VERIFIED |

**What we take.** One palette for four jobs: go to a part, find an item, trace a pasted reference, run an action. Results in groups, each action with its key at the right. A detail pane that is a toggle, and a row that does not repeat what the open pane already says.

## 3. Arc: chrome that gets out of the way

| Principle | How the product carries it | Source |
|---|---|---|
| Navigation yields its room to content. | A shortcut or a button toggles the sidebar; dragging its edge resizes it and can close it. | [Find deep focus](https://start.arc.net/find-focus) VERIFIED, [macOS release notes](https://resources.arc.net/hc/en-us/articles/20498293324823-Arc-for-macOS-2024-2026-Release-Notes) VERIFIED |
| Commands stay in reach when the chrome is gone. | The command bar can switch context, toggle the sidebar or add a split, also with the sidebar hidden. | [Command bar actions](https://start.arc.net/command-bar-actions) VERIFIED |
| A quick check gets a light surface. | A link can open in a peek that is dismissed with a click outside, or promoted to a tab or a split. | [Windows release notes](https://resources.arc.net/hc/en-us/articles/22513842649623-Arc-for-Windows-2023-2026-Release-Notes) VERIFIED |
| Side-by-side work is deliberate and can be undone. | A split is made on purpose and removed without losing what was in it. | [Find deep focus](https://start.arc.net/find-focus) VERIFIED |
| Navigation is grouped by working context. | Named spaces hold their own sets of tabs. | [Cure tab overload](https://start.arc.net/cure-tab-overload) VERIFIED |

**What we take.** The sidebar closes completely, and a search trigger appears in the header when it does. The detail panel is never the default state of a list: it is opened, resized and closed by the reader. The nine parts are grouped by what the reader is doing (reading today's edition, discovering, looking things up, tending the machine), not listed flat.

## 4. Scientific research platforms: metadata in steps

| Product | In the row | One step away | Source |
|---|---|---|---|
| Consensus | Title, year, citation count, authors, journal and a key takeaway; a compact view drops the takeaway. | A sidebar for the chosen paper with extracted methods and sample information. | [Results views](https://help.consensus.app/en/articles/12334514-how-to-change-your-results-view) VERIFIED, [Study snapshot](https://help.consensus.app/en/articles/10065008-using-the-study-snapshot) VERIFIED |
| Paperpile | Title, short authors, year, type. | The abstract opens inline on a click or a key; a separate control shows the full record with DOI and publication details. | [Library guide](https://paperpile.com/h/view-navigate-library/) VERIFIED |
| Zotero 7 | Title, creators, attachments. | An item pane with a header and sections that open and close one by one. | [Sorting and columns](https://www.zotero.org/support/sorting) VERIFIED, [Zotero 7](https://www.zotero.org/blog/zotero-7/) VERIFIED |
| Elicit | The decision and the criterion that failed. | Per-criterion decisions with the quotes they rest on; a quote opens from a table cell. | [Systematic reviews](https://support.elicit.com/en/articles/14759154-systematic-reviews-in-elicit) VERIFIED |

**What we take.** No research product puts identifiers in the row. A row carries what identifies the thing and one sentence that helps decide whether to open it. The full record is a second step, in sections that open one by one. Evidence is shown next to the decision it supports.

## 5. General guidance

| Principle | Mechanism | Source |
|---|---|---|
| Disclose by how often something is needed. | Frequent facts and actions on the first surface; the rest behind a visible, specifically named entry. | [NN/g, Progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/) VERIFIED |
| Density is one shared spacing scale. | A comfortable default and a compact mode across components, with more room kept for help, alerts and constrained controls. | [Cloudscape, Content density](https://cloudscape.design/foundation/visual-foundation/content-density/) VERIFIED |
| The scope of a palette is legible. | One fuzzy input with a visible way to tell commands from other results. | [VS Code editor tutorial](https://code.visualstudio.com/docs/editing/getting-started/editor-tutorial) VERIFIED |
| A panel can be resized and closed with the keyboard. | A named, focusable separator; arrow keys resize, Enter closes or restores. | [W3C APG, Window splitter](https://www.w3.org/WAI/ARIA/apg/patterns/windowsplitter/) VERIFIED |
| Reading stays comfortable on a dark page. | Lines of about 80 characters or fewer, line spacing of 1.5, and text contrast of at least 4.5 to 1 against the surface it is on. | [WCAG, Visual presentation](https://www.w3.org/WAI/WCAG20/Understanding/visual-presentation.html) VERIFIED, [WCAG, Contrast minimum](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html) VERIFIED |

## What these products do not do

- Tinted neutral surfaces and a separator at every boundary (Linear).
- A row full of badges that the pane beside it repeats (Raycast).
- A compulsory split for a quick look (Arc).
- A results list that carries the full abstract and every identifier of every item (Paperpile).
- Compact spacing applied to reading text and to small controls as well (Cloudscape).

## Where the sources disagree, and what we chose

| Question | The two sides | Our choice |
|---|---|---|
| A permanent inspector or detail on demand? | Zotero keeps an item pane; Paperpile opens the abstract inline; Arc offers a peek that goes away. | On demand. The panel is closed until the reader opens it, and then it stays until they close it. Paper Review is the exception: it shows one paper at a time by its nature. |
| Density for the whole app or per view? | Cloudscape: one setting for the app. Consensus and Linear: per view. | Both, kept apart. Spacing (comfortable or compact) is one setting. Which facts a row shows is chosen per view. |
| One input or separate shortcuts? | Raycast: one input. Linear: one for commands, one for search. | One input (Ctrl K) for everything, and `/` to filter the list in view. |

## Limits

- The research read what these companies publish about their own products. It did not measure how people use them.
- The scientific platforms were read from their help pages; none was opened and used in this run.
- "What we take" is judgement. The owner's verdict on the reference images and the spike decides.
