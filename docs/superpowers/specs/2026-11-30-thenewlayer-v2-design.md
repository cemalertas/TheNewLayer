# TheNewLayer v2 — design and build plan (revision 2)

## Context

**Purpose.** A personal technology intelligence, opportunity discovery and entrepreneurial research system. It should show you what is worth building before that is obvious to everyone else: something you can start validating alone and cheaply, and that could grow into a differentiated technology company. Interests (IoT, embedded, edge AI, electronics, software, physical products) are preferences, not filters. No pay-per-token API billing. One local app, no Docker.

**What stays from revision 1** (you agreed with these): capability-centric model, evidence grading, primary sources, application-space arbitrage, staged validation, one Python process with one SQLite file, the Edition as home. The look itself was revised on 2026-11-30 (see Look and motion).

**What this revision changes**, after seven research reports and an audit of the old system:
1. Discovery is rebuilt around **not losing things**: independent recall channels, an AI screen over *everything*, audits of rejects, and a queue that re-examines old items when new evidence arrives. The cascade of cheap filters in revision 1 is gone.
2. Discovery becomes a **gated R&D phase with a benchmark**. Nothing downstream (matching, opportunity cards) is built until it passes criteria fixed in advance.
3. A second, independent intake: **problems and demand**, from primary sources, with an evidence ladder that AI cannot inflate.
4. **Two-way matching** (capability → problem and problem → capability) on numeric constraints, and **problem-anchored fusion** of several capabilities.
5. **Hardware feasibility** and **IP/licence** assessments, each field labelled measured / AI estimate / human only.
6. A **source registry that improves itself**.

**What I could not do in planning mode:** run experiments. The "experimental evidence" you asked for does not exist yet. This plan defines the experiments, their decision rules and acceptance criteria before any result is seen, and makes them the first real work.

## Audit of the old detection system

**Verified** (code, plus the scheduler state file `Backend/celerybeat-schedule`):
- It ran for about 30 hours in total: 6 scrape runs, 30 hourly classify runs, 3 trend-detection runs, 3 idea runs, last on 2026-07-12. It was never observed long enough to judge, and nothing recorded what it found.
- A "trend" was 3+ near-duplicate articles within 7 days, from sources that are mostly news and blogs (`Backend/app/agents/trend_tasks.py`). Ranking was mean novelty × log(article count). **It selected for what was already widely covered, and could not surface a single uncorroborated item by construction.**
- "Novelty" was a 1–10 guess by a small fast model from a title and 2,000 characters, with no prior work to compare against (`Backend/app/agents/prompts.py:16`). Research since shows such scores are near chance and reward self-promotional wording.
- Embeddings were of the model's own 2–3 sentence summary, with a general-purpose model. An embedding failure still marked the article "classified", leaving permanent holes.
- The clustering threshold was hand-tuned after the first value "never formed a single cluster in practice" (`Backend/app/core/config.py:66`).
- Classification was capped at 4 articles/minute while intake was thousands, and the backfill re-queued duplicates.
- **No evaluation of discovery quality existed.** All 172 tests cover scrapers and helpers.
- No history: trends expired after 7 days, no time series, no record of rejected items.

**Hypotheses, not verified** (the data is in the old Postgres volume; Docker is not running): how many articles were ever classified, how many trends formed, how the scores were distributed. If you start Docker Desktop once, step 0 reads that database without changing it.

**Root cause, stated plainly:** the old system's failures were mostly *structural* (wrong sources, wrong unit, a detector that rewards coverage, no measurement), not algorithmic. Swapping in better algorithms would not have fixed it. This is why the new plan leads with measurement.

## Design changes, with reasons

| Change | Why (evidence) | Trade-off | How it is validated |
|---|---|---|---|
| Union of independent recall channels instead of a filter cascade | In screening research, ad-hoc filtering and stopping rules are the largest source of misses (one common heuristic missed its recall target 39% of the time). One pass by a model, or by a human, misses 10–25% | More items reach AI screening; more compute | Benchmark: unique recall per channel by ablation; recall on the low-attention subset |
| AI screens every item, on a **local model** | Your PC has an RTX 5070 Ti (16 GB) and Ollama installed. Published results: local 8–9B models reach 0.90–0.997 sensitivity on abstract screening at under a second per record; two independent passes in union reached 1.00 in one large study. Costs no subscription quota | Local model quality must be proven on *your* criterion, which is vaguer than a systematic-review criterion | Experiments E2/E3 on newly published items you label |
| No LLM novelty score, no composite score | LLM novelty judgements are near chance against experts and rise with novelty-claim wording; composite indices hide trade-offs | You read a facet profile, not one number | Facets shown separately; ranking by rank fusion with per-channel quotas |
| Extract the paper's **own claimed delta** ("3.2× lower power than [ref]") rather than computing cross-paper baselines | Automatic result extraction is 44–69% correct in the wild; no study validates automatic cross-paper numeric comparison | Baseline ledger is small and you confirm entries | E5: correctness of extracted (value, unit, hardware, baseline) on 100 items |
| Topic clustering, temporal knowledge graphs, literature-based discovery, reference-combination novelty, embedding outliers as primary: **rejected** | No validation at a usable alert budget; clustering needs volume, which is attention; this is what failed before | Emerging *clusters* are shown as weekly context only | Kept as baselines in the benchmark, so the rejection is tested, not assumed |
| Continuous **problem library** | Demand evidence needs repetition over time and cannot be rebuilt later; notices expire; user-generated content was at least as good as interviews for finding needs (Timoshenko & Hauser) | 9 more connectors to maintain | Weekly sample of 20 problems rated by you; target ≥30% "worth one customer call" by week 8; a source is dropped below 10% useful |
| Two-way matching on numeric constraints | Innovation studies favour a coupled push-pull model over either alone; in open-innovation data, solutions came more often from *distant* fields | Constraints must be extracted with units; unknowns are common | Retrospective SBIR test: hide the award, match topic to capabilities built from pre-award text, measure recall@10 against simple baselines |
| Fusion only **anchored on a real problem**, deferred | 500 capabilities make ~125,000 pairs; unanchored generation is noise; evidence favours one unusual pairing on a conventional base | Arrives later | Blind rating: anchored combinations vs random pairs vs free AI brainstorm, 30 each |
| Hardware feasibility sheet, IP flags | Prototype ease ≠ commercial ease: in a study of 114 crowdfunded hardware products, 32% shipped on time; top causes were manufacturing quality, sourcing, design-for-manufacture | Many fields stay "human only" | Estimated vs actual figures logged per experiment |
| Self-improving source registry | The first registry is a guess | Trial sources cost polling budget | Per-source unique yield and lead time; weekly retirement list |

**Your proposals I am narrowing, deferring or rejecting**
- *Economic shifts, business-model changes, consumer behaviour, underserved segments as feeds:* **rejected as standalone feeds.** No primary machine-readable source; they would make this a news aggregator. Underserved segments emerge from problem clusters instead. Macro and energy prices: deferred until a specific problem has an energy-cost constraint.
- *Open-ended cross-disciplinary combination:* **deferred** until the ledger holds ≥100 capabilities with numeric constraints and ≥20 problems with repeated evidence.
- *Customer-need extraction by prompting a model:* **narrowed.** A 2025 study found an off-the-shelf LLM "not sufficiently accurate or specific" for this. Needs are found by a cheap classifier and clustering over verbatim quotes; a model only phrases what is already quote-backed.
- *Automatic patent/licence conclusions:* **flags only**, with fixed wording.
- *Full-scale opportunity generation now:* **held behind the discovery gate**, as you asked.

## Discovery subsystem

### Principles
1. **Nothing is discarded.** Every item is stored permanently with its full decision trace.
2. **Channels nominate independently; the union goes forward.** No single score, threshold, embedding model or popularity metric can remove an item.
3. **Attention is displayed, never used as a gate.**
4. **Every rejection can be revisited** by audit or by new evidence.

### Channels
| Channel | AI? | What it does |
|---|---|---|
| C0 Ingest | no | Normalise, link by ID, store everything |
| C1 Constraint-delta rules | no | Patterns for quantified improvements and newly-possible claims: `N×`/`-fold`/orders of magnitude, `N% lower/faster/smaller`, energy/memory/latency units, cheap-hardware classes (MCU, Cortex-M, ESP32, CPU-only, single GPU), cost and availability phrases, "for the first time". Per-source rules for parts, patents, standards, filings. A recall channel, not a filter |
| C2 Interest and need retrieval | no | Keyword + local embedding search against your interest statements and the problem library, fused by reciprocal rank |
| C3 Screen-all | **local model** | Every item with text, batched and shuffled, inclusion-biased prompt. Output: yes / maybe / no plus a one-line structured claim (task, metric, claimed delta, hardware class, evidence type). Second pass with a different prompt on anything not a clear no; result is the union |
| C4 Disagreement second look | subscription CLI | Items C1 or C2 nominated but C3 rejected, re-screened by a different provider |
| C5 Audit | local + you | ~300 stratified rejects/day re-screened (oversampling borderline items, each discipline, each source type); ~5 random rejects/day shown to you |
| C6 Re-entrant queue | on trigger | An old item is re-screened when it gains: a new version, code or model release, first citation from another field, a velocity jump, part moving to production, a mention in a patent, standard or filing. Weekly "second look" list |
| Deep pass | subscription CLI | Shortlist only (~30–60/day): full-text claim extraction, facets, proposed capability-ledger entries for you to confirm |

High-volume adoption feeds (GitHub events, package registries) are not screened item by item; they attach as observations to items and fire C6 triggers.

If AI budget runs short, screening is ordered (C1/C2 nominees first), the unscreened backlog is visible on the Sources screen, and nothing is silently dropped.

### Signal types kept separate
Six facets, each with its own evidence, never merged: **technical delta** (claimed ratio, hardware class), **credibility** (measured vs simulated, prototype, code/data released, replication), **attention** (stars, HN, downloads), **implementation readiness** (licence, repo activity, part status, price), **commercial signals** (company authors, patent filed, grant, clearance), **application opportunity** (match to a problem). Views: daily list by rank fusion with a fixed quota per channel; filter or sort by any facet; a Pareto view on delta × credibility × readiness. Your feedback reorders *within* quotas and never gates until a held-out check validates it.

### Observability
- **Trace** per item: which channels nominated it, each screen verdict with the model, prompt version and batch, facet values with their evidence, rank position per day, and why it was not shown.
- **"Why not?" lookup:** paste any paper, repo or part; see whether it was ingested, what each channel said, and where it fell out.
- **Missed-discovery post-mortem:** when you find something elsewhere first, log it; the system records the failing stage and it becomes a benchmark case.
- Channel dashboard: nominations, pass rates, unique contribution, audit miss estimates, drift over time.

### Evaluation (Discovery Lab)
**Benchmark.**
- Positives, ~120–150, each with first-appearance date and source: historical breakthroughs; overlooked or slow-recognised technologies; niche innovations; constraint-removing parts and algorithms; realistic commercial opportunities. A **low-attention subset** (no repo, negligible stars/HN at 30 days) tests your main fear directly.
- Negatives and controls: incremental improvements, failed hype, popular-but-irrelevant items, and ~10× random items from the same days.
- Spread across IoT, embedded, embedded AI, electronics, robotics, software, materials and others.
- Inclusion rules are written before collection. I draft the set, a second model from another provider labels blind, you review disagreements.

**Point-in-time discipline.** First-version texts only; attention and citation data reconstructed by date; development split 2018–2022, held-out 2023–2024, held-out opened once.

**AI components cannot be tested on history** (models already know which technologies won). They are tested only on items published after the model's cutoff and **prospectively**: 4 weeks in shadow mode with frozen prompts on live intake, with a stratified sample labelled by you (about 15 items a day).

**Baselines:** random, recency, star rank, HN score, venue prior, plain embedding similarity to your interests, and **the old system's method replayed** (its clustering and heat functions are pure and already tested, so they port directly).

**Metrics:** recall at a fixed candidate budget; precision at a fixed alert budget; false-negative and false-positive rates; lead time to the mainstream marker; breakdown by discipline and source type; low-attention subset recall; compute time and subscription calls used; ablation of each channel. Confidence intervals reported; systems compared with paired tests.

**First experiments and decision rules**
| # | Experiment | Rule |
|---|---|---|
| E0 | Cost per call and failure shapes for each AI backend, local and CLI | Sets daily budgets before any schedule runs |
| E1 | C1, C2 and all baselines on the development set, no AI | Keep a channel if it adds ≥10% unique recall or reaches ≥0.5 recall on the low-attention subset |
| E2 | Local-model batch size 1 / 10 / 30, two orderings, on post-cutoff labelled items | Largest batch within 3 points of single-item sensitivity |
| E3 | Strict vs inclusion-biased vs two-pass union; 2–3 local models | Cheapest configuration with sensitivity ≥0.9 at a pass rate ≤15%; else use the union and accept volume |
| E4 | 4-week stratified reject audit | Any stratum with ≥1 estimated miss per week gets a new rule or channel |
| E5 | Claim extraction on 100 shortlisted items, abstract vs full text, checked by you | Fetch full text only if it adds ≥15 points; automate ledger comparison only for task classes ≥90% correct |

**Acceptance criteria (proposed now, fixed before the held-out set is opened; you can change them at approval):**
- Held-out recall at 50 candidates/day ≥ 0.80 overall, ≥ 0.60 on the low-attention subset, no discipline below 0.50.
- Beats every baseline, including the old system's replay, on low-attention recall (paired test).
- Prospective screen sensitivity ≥ 0.90 on your labels.
- Runs within the measured daily budget on this PC.

**If the gate fails:** iterate channels on the development set only. If no configuration reaches the low-attention target, I report that with the numbers and we narrow scope (fewer disciplines or sources) rather than build downstream on a detector that does not work.

**Known limits:** positives are rare, so intervals stay around ±0.1 for months; ground truth carries hindsight; some breakthroughs are not recognisable on day one by anyone, and only the re-entrant queue catches those, late; silent model updates change behaviour, so E2/E3 re-run quarterly.

## Problem and demand intake

**Sources (9, no AI at ingest):** SBIR/STTR solicitation topics (and awards, as the matcher's test set); SAM.gov sources-sought, special and pre-solicitation notices; EU funding calls; regulations.gov comments on ≤10 watched dockets; Federal Register and EUR-Lex dates for ≤20 watched acts (EU Cyber Resilience Act first: main obligations apply 11 Dec 2027); Stack Exchange trade and engineering sites; GitHub issues on ≤30 embedded and edge-AI repos; CPSC recalls and FDA device reports, clustered; a watched list of ≤200 parts for price and availability. Checked by hand, no connector: YC Requests for Startups, prize challenges.

**Demand evidence ladder**, computed from stored evidence rows, never set by a model:
| Level | Meaning | Rule |
|---|---|---|
| L1 | one observed statement | verbatim quote, URL, content hash |
| L2 | repeated | ≥3 independent authors and domains, spread over ≥30 days |
| L3 | workaround spend | a quantity extracted: hours, money, units |
| L4 | posted budget | tender, solicitation topic, prize |
| L5 | commitment to you | letter of intent, pre-order, paid pilot (you enter it) |

AI-generated assumptions live in a separate **Hypothesis** table, are always displayed as such, and can never raise a level.

**Non-technology triggers included:** regulation effective dates, part price and availability changes, and derived cost crossings ("this capability's cost just fell below that problem's budget").

## Matching and fusion (built only after the discovery gate)

- **Shared representation.** A problem carries `requires` lines; a capability carries `offers` and `consumes` lines, in the same units (power, cost, RAM, flash, latency, temperature range, certification regime).
- **Matching, both directions from one index:** numeric feasibility per parameter (pass / fail / unknown) with no AI → purpose similarity → mechanism distance as a bonus for cross-field matches. Top matches get an AI critique, stored as a hypothesis.
- **Anchored fusion** (once thresholds are met): start from a problem at L2 or higher; find the constraints its current workaround fails; pull capabilities that relax each; form pairs, triples only if no pair closes all constraints, never more than three; sum what they consume against the problem's budget; keep combinations with exactly one rarely co-occurring pairing; send the top 5 a week for critique.

## Opportunity assessment

**Card** (no blank fields; every field tagged *observed*, *AI estimate* or *human needed*): capability and evidence grade · removed constraint with date · problem with its demand level and quotes · who pays · prior attempts and why they failed · adversarial section · **staged path**: cheapest proof of concept (hypothesis, metric, kill threshold, cost, time), MVP resources, commercial-product resources, share AI agents can do, what needs human expertise, physical work or investment.

**Start small vs become a company are scored apart.** *Validation cost* (how cheaply can the core assumption be tested) is separate from *company potential* (market reach, defensibility, recurring revenue, capital intensity, certification burden, sales cycle, buyer type). Ranking does not reward simplicity; an ambitious opportunity with a cheap first test ranks above an easy one with no ceiling. Nothing is hidden for needing a team or funding; it is tagged.

**Hardware feasibility sheet.** From parts data: prices at 1/100/1k/10k, lifecycle status, stock and lead-time history, alternates and single-source risk, MCU fit against a model's flash and RAM footprint. AI estimates, labelled: cost of goods, battery life from a duty-cycle model, tooling class, proof-of-concept cost and time, certification regimes that probably apply. Human only: tooling and lab quotes, tariffs, RF and EMC risk, mechanical fit, supplier terms. A fixed list of what agents cannot do (assembly, bring-up, RF tuning, EMC debugging, supplier negotiation) appears on every hardware card. Parts-data access is thin (Nexar free tier 100–1,000 parts; no official JLCPCB parts API found), so this starts with a small watched list.

**IP and licence flags:** *clear / check / blocker / needs counsel*, from objective triggers (detected licence, non-commercial terms on code, weights or data, patent family found, university assignee, custom model licence). Allowed wording: "no match found in X on date Y", "appears to". Never: "safe to use", "does not infringe". Every card states that this is a preliminary automated check and not legal advice.

## Source registry that improves itself
For every item that proved valuable, record where it *first* appeared; if that venue is not in the registry, add it on trial. Mine outbound links and venues of valuable items for more trial candidates. Reserve 10–20% of polling for trial sources. Promote a trial source if its precision and unique yield beat the median; retire an active source after sustained zero unique yield or breakage. Ranked by outcomes, never by popularity. A weekly list of additions and retirements is shown to you.

**Starting technology sources:** arXiv (whitelisted categories across cs, eess, physics, cond-mat, quant-ph), bioRxiv/medRxiv, OpenReview, Hugging Face daily papers, GitHub via GH Archive and REST, IETF drafts, NSF, NIH RePORTER, SBIR awards, USPTO and EPO patents, FCC equipment filings, chip-vendor part and SDK releases. Linking and confirmation: OpenAlex, Semantic Scholar, Crossref, DBLP, PyPI, crates.io, Zenodo, SEC Form D, openFDA. Attention meter only: Hacker News and a ~12-outlet panel from the old list. Dropped as content: general tech news and trade press.
*Unverified until step 0:* USPTO API (migrated and partly paused in 2026), SBIR API (under maintenance when checked), FCC (no official bulk feed), EU/UK grants, most standards bodies, volume estimates (3,000–6,000 items/day).

## Screens
- **Edition** (home): fired triggers on your theses → experiments and decisions due → top under-noticed capabilities → new posted needs that match capabilities you hold → one wildcard outside your interests → second-look list → lead-time strip.
- **Radar** (capabilities), **Problems**, **Matches**, **Opportunity**, **Theses & triggers**, **Lab**, **Search**, **Trace / Why not?**, **Discovery Lab** (benchmark results, channel ablations, audits), **Sources**, **Scoreboard**, **Settings**.
- Not built: news feed, article summaries, idea of the day, single composite score, chat-with-papers, star leaderboards, autonomous "AI scientist", social features.

**Look and motion** (revised 2026-11-30; the first prototype, washi paper with sumi brush strokes, was rejected). One product, three roles, taken from the concepts in `spikes/visual-concepts/`:
- **Landing (Edition cover):** Diffusion. Organic ink scrubbed by the scroll; each beat reveals something, transforms it or hands over to the next section, and the motion ends where work begins.
- **Identity:** Signal Field: a strong, modern dark identity. Proposed, for the design pass to confirm: its near-black graphite, cool white and single accent, and a light mode as well.
- **Working screens:** Trace's structure, the most practical and usable of the three (tables with inline figures and sparklines), rethought to meet the requirements below.
- Kept from the approved identity: monochrome with one accent, editorial typography, ink as the identity, modest headlines. Nothing Japanese-themed: no paper fibres, seals or brush calligraphy.
- Calm mode after the first open of the day; reduced motion and browsers without scroll timelines or WebGL get still frames.
- How Diffusion's ink and Signal Field's palette meet is settled by the design pass's reference images (Codex image tasks, recorded with the router), then a prototype you judge, before the design system is built.

**Working screens: requirements** (owner, 2026-11-30). The current working-screen direction (the workspace images of the three concepts) was judged too crowded, visually heavy and not refined enough: more a dense internal tool than a polished product. It must improve significantly, whichever concept is chosen. Working screens stay information-dense and practical for serious daily research, and must also have:
- a clear visual hierarchy;
- consistent spacing and layout rhythm;
- readable, scannable text and tables;
- balanced density: neither empty or overly minimal, nor cramped or cluttered;
- clearly separated panels, tables and filters;
- a refined, premium finish: a sophisticated technology intelligence product, not a utilitarian admin dashboard.

These are explicit product design requirements. The working screens get their own design pass, established by reference images before any implementation and judged by you. No decorative animation on working screens.

**One design system for every page.** The paper labelling page (`tnl label`) works but looks poor. Once the design system exists it is redesigned with the product's visual language, typography, spacing and interaction style, so that it feels like a page of TheNewLayer, not a disconnected developer utility; the same holds for any later tool page. This is part of the product design scope. Until then the labelling page stays as it is: function and correctness first, and nothing may block the benchmark workflow.

**Never blocking.** Visual design runs beside steps 1 and 2 and never blocks them, the benchmark workflow included. Step 1's interface is built so that the design system can be applied when it arrives.

## Architecture

One Python process, one SQLite file, one built SPA. Start: `uv run tnl`. Bound to `127.0.0.1`; the scheduler catches up after sleep.

| Area | Choice |
|---|---|
| Runtime | Python 3.13, `uv`, Ruff, mypy, pytest |
| Web | FastAPI + Uvicorn (one worker), SSE with replay |
| Store | SQLite (WAL), SQLAlchemy 2 sync sessions in threads, Alembic; schema portable to Postgres |
| Search | FTS5 + `sqlite-vec` exact KNN, reciprocal-rank fusion; NumPy fallback |
| Jobs | asyncio worker over a leased `work_queue` table plus `schedules`; no Celery, Redis, Beat, Flower |
| Fetching | shared HTTPX client, feedparser, Selectolax, Trafilatura; per-host politeness; ETag |
| Embeddings | FastEmbed (ONNX), `bge-small-en-v1.5`, model and revision stored per vector |
| Frontend | Vite 8, React 19 + Compiler, TanStack Router/Query/Virtual, Orval, Tailwind 4, React Aria, Motion, Observable Plot, regl-scatterplot (lazy), Biome, Vitest, Playwright |

**AI layer, no API billing.** One interface, four backends:
- **Local (Ollama, RTX 5070 Ti 16 GB)** — screen-all, audits, embeddings. Model chosen by E2/E3. No quota.
- `claude -p --output-format json --json-schema … --tools ""`
- `codex exec --output-schema FILE --json --sandbox read-only --ephemeral`
- `agy -p --output-format json --json-schema …` (on-demand only)

Subscription CLIs do the narrow, hard work: second looks, deep pass, critiques, adversarial review. A governor enforces per-backend daily caps and quiet hours, parses reset times from limit errors, pauses and resumes, and never retries into paid overage. Results are cached by content hash and prompt version. A **pull mode** over an MCP server lets an interactive agent session work the queue under normal subscription limits.

Caveats, from secondary sources and not confirmed on official pages: `claude -p` on Pro/Max reportedly draws from a separate monthly credit and stops when it is used up unless paid "extra usage" is enabled — **keep extra usage off**; Codex `exec` uses your ChatGPT allowance (it ran out during this planning session); forum answers conflict on unattended scheduled use of Antigravity. If the CLIs cannot carry the load: shrink the shortlist, shift to pull mode, and only with your explicit yes add a paid backend.

**Core tables:** `sources`, `items`, `item_ids`, `links`, `observations`, `traces`, `screen_results`, `capabilities`, `capability_params`, `evidence`, `problems`, `problem_params`, `demand_evidence`, `hypotheses`, `matches`, `opportunities`, `feasibility_sheets`, `ip_flags`, `theses`, `triggers`, `experiments`, `decisions`, `outcomes`, `benchmark_cases`, `benchmark_runs`, `llm_calls`, `work_queue`, `schedules`.

**Reused from the old code:** `Backend/app/scrapers/base.py`, `extraction.py`, `rss_scraper.py`, `html_scraper.py` with their tests and fixtures (`test_extraction.py`, `test_rss_scraper.py`, `test_html_scraper.py`, `test_scraper_registry.py`, `conftest.py`, `tests/fixtures/*`); the `Backend/app/core/seed.py` parser as the registry loader; `Backend/app/services/clustering.py` and `heat_score` from `trend_tasks.py` as the **old-system baseline**; `playwright_scraper.py` as an optional extra; the prompt-export idea in `Frontend/lib/ideaPrompt.ts` as the build-kit export. Everything else is not carried over; `spec.md` moves to `docs/legacy/`.

**Repository:** new branch `v2`; new `server/` (package `tnl`) and `web/`. `Backend/`, `Frontend/` and `docker-compose.yaml` stay until their reused parts are ported and verified, then are removed in one commit. Old Postgres data is not migrated; the Docker volume is left alone.

## Build order

**0. Proving ground.** Scaffold; commit this design to `docs/superpowers/specs/2026-11-30-thenewlayer-v2-design.md`; write the detailed task plan for steps 0–2. SQLite, FTS5, `sqlite-vec` and FastEmbed smoke test on this PC. E0: cost and failure shapes of every AI backend. Probe every source endpoint. Old-database forensics if Docker is started. Design spike: reference images and one scroll-scrubbed Edition-cover prototype (done; rejected on 2026-11-30 and replaced by the direction in Look and motion).

**1. Spine and intake.** Schema, work queue, scheduler, first technology connectors, **problem connectors** (started early because demand evidence only accumulates with time), ID linking, embeddings, search, decision traces, API with live progress, minimal UI (Inbox, Trace / Why not?, Sources) built to take the design system when it exists; the working-screen design pass runs alongside and does not block this step. Ported scraper tests pass.

**2. Discovery Lab — the gate.** Build the benchmark. Implement C1, C2, C3, C5, C6 and all baselines including the old-system replay. Run E1–E5 and the ablations. Run 4 weeks of shadow mode on live intake with your labels. Deliver a written results report. **Gate review with you against the acceptance criteria.**
*Allowed in parallel during the 4 weeks:* design system and UI shell once its prototype is judged (including the labelling page's move into it, without interrupting labelling), source-registry metrics, problem-intake quality checks. *Not allowed before the gate:* matching, fusion, opportunity cards.

**3. Capabilities.** Deep pass, facet extraction, capability ledger with parameters, re-entrant triggers in production, Radar.

**4. Matching and assessment.** Constraint extraction for problems, two-way matching with the SBIR retrospective test, opportunity cards, hardware feasibility sheet, IP flags, validation cost vs company potential.

**5. The loop.** Theses and triggers, Lab, decisions feeding ranking within quotas, Scoreboard, source self-improvement, anchored fusion once its thresholds are met.

**6. The Edition.** The landing's ink motion (working screens stay free of decorative motion), all screens, phone layout, calm mode, accessibility.

**7. Agent-native and finish.** MCP server, build-kit export, remaining connectors, packaging, docs, removal of legacy folders.

**Who does what.** I design, implement the core and review everything. Codex: research, reference images, bounded implementation in separate worktrees, independent review, blind benchmark labelling. Antigravity: browser and visual checks, short second opinions (its long reports were lost twice in this session). Claude helpers: tests and routine fixes.

## Verification

- **Every step:** `uv run pytest`, `ruff`, `mypy`; `web`: typecheck, Vitest, Biome.
- **Step 0:** smoke script output; a saved transcript per AI backend with schema-valid JSON, latency and usage; a probe table of sources; prototype judged by you (it was rejected; see Look and motion).
- **Step 1:** `uv run tnl` starts with no Docker; kill and restart mid-run with no lost or duplicated job; per-connector counts on Sources; "Why not?" returns a full trace for a known item; 5 fixed search queries return expected items.
- **Step 2:** the Discovery Lab report — every metric above with confidence intervals, per-channel ablation, baselines including the old system, audit miss estimates, budget used — checked against the pre-fixed criteria.
- **Step 3:** E5 correctness figures; a re-entrant trigger demonstrably resurfaces a previously rejected item.
- **Step 4:** SBIR retrospective recall@10 vs TF-IDF and plain-embedding baselines; a card whose every field carries a provenance tag; IP wording check.
- **Step 5:** blind rating of anchored fusion vs random vs free brainstorm; source trial and retirement log.
- **Steps 6–7:** browser walk-through of the full path, Playwright flows for keyboard and phone, reduced-motion and no-WebGL fallbacks, scroll performance on the Edition cover, an agent session completing a work packet through the MCP server, clean-machine start from the README.
- **Ongoing:** lead time to mainstream, missed-discovery log, source hit rates, estimated vs actual effort, quarterly re-run of E2/E3.

## Calls I made (correct any of them)
1. Localhost only; phone access over the network is an opt-in later.
2. "Mainstream" = earliest of an HN story at 100 points, first mention in the outlet panel, first Wikipedia article.
3. Interest profile seeded from what you told me, then adjusted by decisions; a quarter of daily slots go to items outside it.
4. Your labelling load during shadow mode is about 15 items a day for 4 weeks.
5. The candidate budget is 50 items/day for the deep pass and about 10 on the Edition.
6. Services that ask for a contact address in requests (OpenAlex, Crossref, SEC) stay anonymous or off until you enter one in Settings.

## Honest limits
- No experiment has been run yet; every effectiveness claim above is from published work on other tasks, and several figures came from search snippets, not full papers.
- AI stages can only be judged going forward, so the first trustworthy numbers on them arrive after the 4-week shadow run.
- Deep-tech fields have 10–15 year lags; they are tracked for the moment their outputs become buyable components.
- Parts data, certification costs and tariff data are thin or unverified; hardware sheets will show many "human needed" fields at first.
- This is a multi-month build. A usable intake and trace tool arrives at step 1; trustworthy discovery at the step 2 gate; opportunity cards at step 4; the full Edition at step 6.
