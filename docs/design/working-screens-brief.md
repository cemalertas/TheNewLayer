# Working screens: design brief

Written 2026-11-30 for Task 26 of the step 1 plan (Track D). It guides the reference images in `spikes/working-screens/ref/`. Nothing of the visual layer is implemented before the owner's verdict on those images.

## The owner's requirements (from the design spec, "Working screens: requirements")

> The current working-screen direction (the workspace images of the three concepts) was judged too crowded, visually heavy and not refined enough: more a dense internal tool than a polished product. It must improve significantly, whichever concept is chosen. Working screens stay information-dense and practical for serious daily research, and must also have:
> - a clear visual hierarchy;
> - consistent spacing and layout rhythm;
> - readable, scannable text and tables;
> - balanced density: neither empty or overly minimal, nor cramped or cluttered;
> - clearly separated panels, tables and filters;
> - a refined, premium finish: a sophisticated technology intelligence product, not a utilitarian admin dashboard.
>
> These are explicit product design requirements. The working screens get their own design pass, established by reference images before any implementation and judged by you. No decorative animation on working screens.

## Direction

- **Structure:** Trace's working screen (tables with inline figures), rethought to meet the requirements above.
- **Identity:** Signal Field's strong, modern dark identity: near-black graphite, cool white, one accent. The palette is a proposal for this pass to confirm, not a decision.
- **Landing only:** Diffusion. None of its ink appears on working screens.
- Monochrome with one accent; editorial typography (a grotesque sans, monospaced figures and identifiers); modest headings.
- Nothing Japanese-themed: no paper fibres, seals or brush calligraphy. No paper texture at all.
- No decorative animation, glow or gradient decoration.

## What was not good enough

The three workspace images of round two, `spikes/visual-concepts/ref/a3-signal-field-workspace.jpg`, `b3-trace-workspace.jpg` and `c3-diffusion-workspace.jpg`, were judged too crowded, visually heavy and not refined: a dense internal tool, not a polished product. The new images must be clearly better on each of the six points below, not variations of those three.

## The real content the images must show

From the step 1 plan (Tasks 22 and 23). Text in the images is invented but must be realistic in length.

**Inbox** (route `/`):
- A filter bar: role (technology, problem, all), source, kind, a text box.
- A table with the columns title, source, kind, published, first seen, identifiers, state (embedded, screened).
- At least one paper title of about 140 characters, and one row whose identifiers column carries eight identifier badges (arXiv id, DOI, GitHub repository, Hugging Face paper, OpenReview id, PubMed id, a version tag, a URL), handled without breaking the row.
- About 30 rows of data in the table (as many as fit; the list scrolls).
- A text search in progress: two extra columns with each hit's keyword rank and vector rank, and a notice such as "Vector half not used for 1,240 items without a vector".
- A "12 new" counter with a button to reload; the list itself does not move.

**Trace / Why not?** (route `/trace/$itemId`):
- A text field that accepts any reference (an arXiv URL, a DOI, a repository URL, a title).
- The item header (title, source, published), a key-value block of identifiers and the sources that have seen it.
- A status line in words, for example "Stored 28 Nov from arXiv and Hugging Face. Embedded. Not screened yet: screening starts in step 2."
- A timeline of events, oldest first.
- Panels for versions, observations, links, evidence and screens. A screen row shows verdict, model, prompt version, batch id and the batch neighbours in order.
- A "Record as missed" form with a note field.

**Sources** (route `/sources`, not in this round's images; listed so that the chosen direction fits it): a table of every source grouped by role (name, state badge, last success, next run, items total and last 24 hours, unresolved rejected records, last run outcome, last error or blocked reason, actions run now, pause, resume); a backlog panel (queue counts by kind and state, dead jobs, items without a vector, items not screened); a coverage panel (gaps per source); an AI backends panel (calls and items today against the caps, pause state).

## Notes from building the screens

`docs/design/working-screens-notes.md` was written on 2026-12-01 in Task 22. Round two answers each of its points; the answers are listed in `spikes/working-screens/README.md`.

## Checklist (each image is checked against all six before it is shown)

1. **Hierarchy.** Within two seconds, is it clear what the screen is, which region is primary (the table, or the trace header and status) and what is secondary (filters, metadata)?
2. **Rhythm.** Do the gaps between regions, rows and controls follow one visible scale, with aligned edges and the same gap for the same relation?
3. **Readability.** Is the 140-character title readable without clipping into nonsense, are figures and dates in aligned columns, and can a column be scanned top to bottom?
4. **Density.** Does the screen show a full working set (Inbox: at least 15 rows visible at 1440 × 900; Trace: header, identifiers, status and at least three panels above the fold) while every row and panel keeps visible breathing room?
5. **Separation.** Are filters, table and panels visibly separate regions (by space, one rule or one surface step) without a box drawn around everything?
6. **Finish.** Would it pass as a polished commercial research product beside the rejected `a3`, `b3` and `c3`: no default-looking controls, no clutter of borders, one consistent type and badge treatment, the single accent used only where it means something?

## The images of this round

Three directions that differ in layout, not in colour, each as two images (Inbox and Trace), dark, 16:10 desktop screenshots at about 1440 × 900:

- **A. Ledger.** A full-width table under a slim one-line filter bar; the trace opens as a wide right-hand pane over the list (split view), so the list stays in reach.
- **B. Reader.** Master and detail side by side at all times: a narrow list of two-line rows (title, then one quiet metadata line with badges) on the left, the selected item's trace on the right.
- **C. Workbench.** A slim navigation rail, a facet column with counts on the left, the full table in the centre; the trace is its own page with a section index on the left and the timeline as the page's spine.

## Round two (2026-12-01)

The owner asked for the design work to continue on the stated requirements. Round two takes one direction, C (Workbench) with a one-line filter bar in place of the facet column, and shows it for all three screens: four images (`R2-1` Inbox dark, `R2-2` Trace dark, `R2-3` Sources dark, `R2-4` Inbox light), checked against the same six points, and a static page drawn from a candidate token file. The light theme has one image, to settle the light palette; all three screens are in both themes on the static page. The choice, the results and the open questions are in `spikes/working-screens/README.md`.

## The owner's redirect (2026-12-01)

Given after the owner reviewed the Inbox and Trace reference images. Where it differs from the text above, it replaces it.

> I reviewed the new Inbox and Trace reference images.
> They are an improvement over the previous overcrowded workspace concepts, but I am still not satisfied with their visual quality.
> The current concepts feel like internal engineering tools rather than a premium, modern technology intelligence product.
> The Trace timeline is a good functional idea and should be preserved. However, the double sidebar, flat information hierarchy, and excessive emphasis on technical metadata need improvement.
> The Inbox feels too much like a traditional email client. Its mandatory split-view layout, compact rows, repetitive metadata, and oversized detail panel make it visually heavy.
> I want the workspace design to explore:
> - Progressive disclosure of technical information.
> - Collapsible navigation.
> - Optional and resizable detail panels.
> - Adjustable information density.
> - Refined typography and spacing.
> - Better visual hierarchy and scanability.
> - Global search and command palette interactions.
> - Consistent design tokens and reusable components.
> - A distinctive visual identity without unnecessary decoration.
>
> Avoid both overcrowded internal tools and generic card-heavy SaaS dashboards.
> The product should feel modern, sophisticated, calm, distinctive, and comfortable to use for extended research sessions.
> Research the design quality and interaction principles of products such as Linear, Raycast, Arc, and modern scientific research platforms. Do not simply copy their layouts.
> Treat Daily Edition, Radar, Opportunities, Matches, Inbox, Trace, Sources, Discovery Lab, and Paper Review as parts of one coherent product.
> The Paper Review interface must eventually use this same design system.
> Explore the overall application shell and information architecture rather than repeatedly redesigning isolated screens.
> The previously approved organic ink animation direction remains unchanged for the landing and editorial experience.
> Do not interrupt the live run or block backend and Discovery Lab progress for visual design work.

## Round three (2026-12-01)

Round three answers the redirect: the research is in `product-research.md`, the proposal for the shell and the information architecture in `app-shell-and-ia.md`, and the five reference images, the working spike and the candidate design system in `spikes/working-screens/` (`ref/R3-*`, `shell.html`, `tokens.candidate.css`, `components.candidate.css`). The round-two files moved to `spikes/working-screens/round2/`. The six-point checklist above was written for single screens; round three is checked against the redirect's own list instead (the table "Where each requirement is met" in `app-shell-and-ia.md`).

## The owner's verdict on round three (2026-12-01)

> I reviewed the new reference images and the application shell proposal.
> This is a significant improvement over the previous working-screen designs, especially in terms of usability, information hierarchy, progressive disclosure, and readability.
> I approve the overall application shell and information architecture direction.
> My decisions:
> 1. Choose Shell A with the fully collapsible sidebar and Focus Mode.
> 2. Keep the four navigation groups: Today, Discover, Library, and Workshop. Keep Trace directly accessible from the navigation because it also serves as an independent investigation tool.
> 3. Prefer modern sans-serif typography by default. Retain serif titles as an optional display preference.
> 4. Clicking an item should open its detail panel by default. Opening the complete page should remain available through Enter and an explicit action.
> 5. Keep the cyan accent provisionally.
> 6. Comfortable density should be the default, with compact density available.
> 7. Prioritize sources that require attention or have errors.
> 8. The proposed implementation order is acceptable.
>
> The Paper Review concept is a particularly significant improvement. Make the evaluation actions visually distinguishable and ensure that save status, evaluation progress, and failed saves are always clear.
> Although I approve the structural and interaction direction, I still think the visual identity could be more distinctive and refined. The interface is cleaner now, but it remains somewhat plain.
> Do not interpret approval of the application shell as unconditional approval of the final visual design.
> Preserve the successful interaction and layout decisions without restarting the entire design process.
> I have not evaluated the final visual designs of the other product pages, so do not make assumptions about my preferences for those pages.
> Before production integration, verify accessibility, fallback fonts, smaller viewport sizes, panel resizing, keyboard interactions, persistent display preferences, and realistic content lengths.
> Preserve the previously discussed organic ink-inspired animation direction.
> Do not interrupt the active live run or compromise the paper labelling workflow. Coordinate production integration with the other development workstreams.
> Continue on v2. Do not push or merge without my approval.

## Round four (2026-12-01)

Round four carries out the decisions in the spike, reworks Paper Review as asked, runs the seven checks asked for before integration (`shell-verification.md`), and offers three candidates for a more distinctive identity on the approved shell (`spikes/working-screens/ref/R4-*`, and live in the spike under "Display"). It changes no layout and no interaction that was approved. Nothing is integrated.


## The owner's verdict on round four, and the permission to integrate (2026-12-01)

Quoted in full, as given.

> I approve the completed application shell improvements and the reported spike verification results.
> I want to visually compare Thread, Ink, and Scale before making the final identity decision. Do not finalize the visual identity yet.
> You may begin production integration of the approved application shell, reusable components, and interaction architecture, provided that:
>
> * The active live run remains completely unaffected.
> * No active server restart, configuration change, or deployment occurs during the baseline.
> * The visual identity remains easily configurable through design tokens.
> * The existing Paper Review interface remains available and unchanged until its replacement is fully verified.
> * Existing labels, evaluation progress, and blind benchmark integrity are preserved.
> * All seven verification checks are repeated against the production components.
> * Screen reader compatibility, Tailwind compilation, and performance with the real dataset are verified.
>
> Do not make further assumptions about the final visual identity until I have reviewed the three candidates.
> Continue on v2. Do not push or merge.

> I reviewed the actual browser-rendered prototype of Edition, Radar, and Inbox.
> The interaction architecture is substantially better than the earlier versions, but I am still not satisfied with the visual execution.
> The earlier generated reference images looked more polished than the actual HTML prototype.
> Specific issues I observed:
>
> * The Edition page feels like a plain document containing lists of text.
> * An empty detail panel occupies a substantial portion of the Edition screen unnecessarily.
> * The Radar layout gives too little space to titles and descriptions, causing excessive truncation.
> * Typography feels too small and lacks a strong visual hierarchy.
> * The sidebar feels generic and visually underdeveloped.
> * The overall composition feels flat and lacks character.
> * The visual identity is not distinctive enough to make TheNewLayer feel like a premium product.
>
> We have moved from an overly crowded interface to one that feels excessively plain. I want a better balance between these extremes.
> Preserve the approved application architecture, collapsible sidebar, optional detail panel, command palette, progressive disclosure, and density controls.
> However, reconsider the visual execution, composition, typography, and overall aesthetic quality.
> Do not restrict yourself to the current token values or styling rules if they prevent a better result.
> I do not want another iteration consisting only of minor CSS adjustments. Use professional creative judgment to achieve a genuinely polished visual experience.
> Compare the actual browser-rendered result against the intended reference images before presenting the next version.
> Do not finalize the visual identity or integrate this styling as the approved production design yet.
> Keep independent engineering work moving without interruption.

The integration was started as its own session the same day, under every condition above, with the look kept in tokens and the spike's styling not ported. The visual rework is round five, in `spikes/working-screens/README.md`.
