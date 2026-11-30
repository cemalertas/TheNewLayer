# Working screens, round one

Reference images for the working-screen design pass (Task 26 of the step 1 plan, Track D). The brief, with the owner's six requirements and the checklist, is [`docs/design/working-screens-brief.md`](../../docs/design/working-screens-brief.md). Open `index.html` in this folder to see the images side by side.

Nothing of the visual layer is implemented before the owner's verdict on these images.

## The three directions

**A. Ledger.** A full-width table under a slim one-line filter bar; the trace opens as a wide pane over the list, which stays in reach on the left. It is the most direct answer to "show me everything": the most rows per screen and every column at once. Its risk is that it stays closest to the table look that was judged a dense internal tool.

**B. Reader.** List and detail side by side at all times. The list uses two-line rows (title, then one quiet line of metadata and badges); the right column reads like a page. It is the calmest and the most readable, and it feels most like a product rather than a tool. It pays for that with fewer visible rows and with columns folded into the metadata line, so sorting by a column is less obvious.

**C. Workbench.** A slim navigation rail and a facet column with counts beside the full table; the trace is its own page, with a section index on the left and the timeline as the spine. Filters, table and panels are the most clearly separated of the three, and the counts on the facets tell the reader where the items are before they filter. It is the most structured, and it needs care so that the facet column does not become a second crowded table.

## How each image scores on the six points

Checked by the lead against the brief's checklist (1 hierarchy, 2 rhythm, 3 readability, 4 density, 5 separation, 6 finish). "Yes" means the image meets the point; the notes say where it is weakest.

| Image | 1 | 2 | 3 | 4 | 5 | 6 | Weakest points |
|---|---|---|---|---|---|---|---|
| `A1-ledger-inbox` | yes | yes | yes | yes (19 rows) | yes | yes | The accent is used on every source name, and the status dots are brighter than the rule allows. |
| `A2-ledger-trace` | yes | yes | yes | yes | yes | yes | The list behind the pane is not dimmed; the timeline shows no times. |
| `B1-reader-inbox` | yes | yes | yes | yes (16 rows) | yes | yes | Made twice: the first version showed 14 rows and failed point 4. Rows are tight; the metadata line is small. |
| `B2-reader-trace` | yes | yes | yes | yes | yes | yes | The selected row's title differs from the detail title (a slip of the mock-up). |
| `C1-workbench-inbox` | yes | yes | yes | yes (17 rows) | yes | yes | The eight identifier badges are too small to read; the second line of a long title is set smaller; the image is 1487 × 1058, not 16:10. |
| `C2-workbench-trace` | yes | yes | yes | yes | yes | yes | Two type faces mix in the status and screens lines; the rules between blocks are a little strong. |

All six were made with Codex's image tool on 2026-11-30, one image per task, and recorded as references. The JPEG copies here are tracked; the PNG originals stay local (`ref/.gitignore`).

## Recommendation (a judgement, not a measurement)

**C. Workbench for both screens**, with three corrections before a prototype: identifier badges at a readable size (show three and "+5", the rest on hover or in the trace), one title size per row, and lighter rules between the trace blocks.

- It meets requirement 5 (clearly separated panels, tables and filters) best: the facets, the table and the trace sections each have their own place.
- Its Trace page has the clearest hierarchy of the three: an index of sections with counts, the status in words at the top, and a timeline that reads as the item's history.
- It keeps the full table, so it stays information-dense for daily research.

B is the strongest on finish and reading comfort, and its two-line row could serve as a compact view in C. A is solid but closest to the look that was rejected. The images are here so that you can disagree with this.

## Owner's verdict

(Not given yet.)
