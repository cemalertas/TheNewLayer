# Working screens: notes from building Task 22

Written 2026-12-01 for Task 26. These are things that were hard to read, scan or use in the Inbox and Trace screens when they were checked in the browser pane against the owner's real intake data (about 10,000 items, mostly arXiv preprints; `uv run tnl serve --no-worker`; viewport 1440 by 900, and the pane's own smaller width). Nothing was restyled in Task 22: the look is still the provisional tokens.

## Inbox (route `/`)

- **Title column clips early.** At 1440 wide a title is cut after about 40 characters, with no tooltip and no second line. A title of 140 characters cannot be read in the list at all. The row height is fixed, so wrapping needs a decision about density.
- **Dates are cut.** The "First seen" column shows `2026-12-…` because its width is automatic and the wide columns take the room. A date with a time needs a fixed width. "Published" fits only because it is date only.
- **State is cut at the right edge.** The state badges (`no vector`, `screened`) are clipped, and the table has no visible sign that it also scrolls sideways. At the narrow pane width the Identifiers and State columns are mostly out of sight.
- **Identifiers repeat themselves.** Every arXiv item carries both `arxiv:…` and a `url:https://arxiv.org/abs/…` badge that says the same thing. Badges sit against each other with no gap. An item with many identifiers is clipped silently: there is no "+3" marker. Task 26 should decide which schemes the list shows (probably not `url`) and how overflow is shown.
- **Badge tones.** `no vector` and `not screened` are grey, `embedded` is green. In the current data almost every row says `no vector`, so the column is a wall of grey. A quiet marker for "not yet" and a stronger one for "done" may read better than a badge on every row.
- **A single click only selects a row.** Opening the trace needs Enter or a double click. A reader expects one click to open. This is how the `DataTable` primitive of Task 21 is built.
- **Filters are reset when the reader comes back from a trace.** The filter state, the search text, the pages loaded and the scroll position are all lost on the way back. A split view (list stays, trace beside it) would avoid it; so would keeping the filters in the address.
- **Source filter.** There are 56 sources in a single list ordered by role and then by key, not by name, and it scrolls. It needs grouping by role, or a type-ahead. The kind filter is a fixed list of the kinds the connectors store and will go stale when a connector adds a kind.
- **Search shows up to three lines above the table.** While the box is filled there is the note that source and kind are not used, and the search note (for example "7707 items have no vector yet and can only be found by keywords") in a box; together they push the table down by roughly a hundred pixels. The rank columns have headers that wrap to two lines ("Keyword rank"), which makes the header row taller than in the list.
- **The "N new" notice** (shown only when an event arrived; checked in tests, not in the live run because no worker ran) sits in the stack between the filters and the table, so when it appears the table moves down. The list's own rows do not move, but the notice shifts the whole table. A place that does not shift the table, such as inside the filter bar, would be better.
- **The page title and description above the filters** take about 60 pixels of the 900 that the table could use.

## Trace (routes `/trace` and `/trace/$itemId`)

- **The status box is amber for an expected state.** An item that is stored and embedded but not screened yet (every item in step 1) has `fell_out_at = "screen"`, so the status box uses the warning tone beside the sentence "Not screened yet: screening starts in step 2." That reads as a problem. The tone should tell "not yet" from "lost".
- **The same sentence appears twice** on an unscreened item: in the status box and again in the Screens panel (by design: the panel shows the explanation instead of an empty table). Seen together it is repetition.
- **Empty panels cost a lot of height.** Versions, Links and Evidence are empty for most items and each still draws a panel with a table header and a "No … recorded" line. The page is long (seven panels one under the other) and the interesting ones are below the fold. Empty panels could collapse to one line, or the panels could go into two columns.
- **Raw JSON in two places.** The event detail (`{"source":"arxiv","external_id":"2611.36186"}`, `job 27 · {"model":"BAAI/bge-small-en-v1.5",…}`) and the observation value (`{"all":["cs.GR","cs.AI"],"primary":"cs.GR"}`) are shown as compact JSON text. It is exact but hard to scan. Common event types need their own short sentence.
- **Times have minute precision only**, so two events in the same minute cannot be told apart by the time column.
- **Table cells are truncated**, as in the Inbox, so a long evidence quote or observation value is cut and cannot be read in full.
- **The Note field of "Record as missed" is as narrow as a default text input** and its text scrolls out of sight after about 15 characters. After a successful record the form stays as it was; pressing the button again records the same miss a second time. The green confirmation is clear, but the form should lock or clear.
- **The lookup field keeps what was typed** after the result appears, which is right, but after opening an item from the Inbox the field is empty and the page title says only "Trace", so a reader cannot tell which reference or item the page is about except from the item's title panel.
- **The external link** (the item's own page) uses the accent colour; it is the only blue on the screen apart from the primary button, and in a long page it is easy to miss.

## Build

- `npm run build` prints a warning that one chunk is larger than 500 kB (646 kB, 202 kB gzipped). It is the React Aria and router code in the entry chunk; the design pass may want to split it.
