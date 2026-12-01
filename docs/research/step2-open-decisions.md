# Step 2 — the eleven open decisions

Written 2026-12-01 for the owner's review, before the Step 2 plan (`docs/superpowers/plans/2026-12-01-step2-discovery-lab.md`) is approved. D12 (intake corrections belong to step 1) is already decided and is not repeated here.

> **Answered by the owner on 2026-12-01.** D1, D4, D7, D10 accepted. D2, D3, D5, D9, D11 accepted with conditions. D6 accepted with resource-management requirements. D8 answered with the owner's six interest areas. The answers and where each lives are in the plan's section "Decisions, answered by the owner on 2026-12-01". The text below is the review as it was put to the owner and is kept unchanged.

**Nothing below lowers an acceptance criterion.** The four criteria of the design stand as written. D1 to D5 fix how each is *computed*, because the design left that open and a reading chosen after a result is seen would be worth nothing.

**Evidence marks.** *Measured* = a number read on this project's data or from a source's own page. *Simulated* = computed under stated assumptions. *Published* = from the research reports in `step2-research.md`, about other tasks and models. *Assumption* = chosen, not shown. *Untested* = nobody has measured it for this project.

**What does not exist yet:** any measurement of how well any channel, screen or ranking finds what you would call relevant. Every recommendation here rests on arithmetic, on published work about other tasks, or on step 0's easy test set.

| # | Decision | Recommendation | Who settles it |
|---|---|---|---|
| D1 | What "held-out recall at 50 a day ≥ 0.80" is measured on | The literal reading, unchanged; the figure at 300 a day as a diagnostic only | You |
| D2 | How "screen sensitivity ≥ 0.90" is judged, and how many labels a day | Point estimate ≥ 0.90 as written, 20 labels a day, the audit continues after the gate | You (your time) |
| D3 | Which positives the benchmark recall counts | arXiv positives in the gate figure; the inclusive figure printed beside it | You |
| D4 | A discipline with fewer than 5 held-out positives | Not judged and not claimed; listed as an open risk | You |
| D5 | What "beats every baseline (paired test)" means | Higher recall and p < 0.05 against each baseline separately | You |
| D6 | GPU budget, hours, and backlog after downtime | 3 hours a day, 8 while catching up, nothing skipped | You for the two budgets; the pilot measures the rest |
| D7 | Where E5 runs | Step 2, after shadow mode | You (your time) |
| D8 | The interest statements | The six seeds, your wording | You |
| D9 | "Low attention" thresholds | Under 10 Hacker News points and under 50 stars at 30 days; the stricter "no repository" subset also reported | You |
| D10 | The lab day's boundary | 12:00 UTC | The pilot; you only say when you want the list |
| D11 | The parked step 1 findings | One stays in Step 2; two move to step 1's close-out; three stay parked | You |

---

## D1 — What the held-out recall criterion is measured on

**Question.** The criterion reads "held-out recall at 50 candidates a day ≥ 0.80 overall, ≥ 0.60 on the low-attention subset, no discipline below 0.50". The held-out years are 2023–2024. Which system is asked to meet it?

**Why it is open.** The design says language models cannot be tested on history. *Measured:* Gemma 4 12B's model card states a pretraining cutoff of January 2025 (the card was fetched twice on 2026-12-01, by the research task and by a separate check); Qwen 3.5 9B's card states none. So on 2023–2024 only the channels without AI (C1 rules, C2 retrieval) can be scored. *Measured:* one day of the configured arXiv categories held 1,084 papers (25 November 2026), so 50 is under 5% of a day; a random order reaches a recall of about 0.05 at 50 and 0.28 at 300.

**Alternatives.**
- **A. Literal.** The system without AI must put 80% of the held-out positives (60% of the low-attention ones) into the first 50 of their day.
- **B. Nomination budget.** Judge the channels without AI at 300 a day (what they hand to the screen), same thresholds; judge the list of 50 on live intake.
- **C. An added post-cutoff set.** Positives that first appeared from February 2025 on, so that Gemma's screen and the ranking can be scored on history too. Hindsight is at most 22 months, so "later proved important" is weak; Qwen still cannot be scored.

**Recommendation: A, unchanged.** B swaps the budget from 50 to 300 and is a weaker test under the same words, so it is not recommended as the gate; its figure is printed as a diagnostic, because it shows whether a miss happened at nomination or at ranking. C is not a substitute; it can be added later as a reported figure if E1 shows the channels without AI fall well short.

**Evidence.** *Untested:* the recall of C1 or C2 on any dated positive. *Measured, small:* on 266 items the vector channel put the expected item first for all five fixed queries. *Published:* nothing on this task.

**Trade-offs and risks.** A is hard: rules and similarity to interest statements must do what the screen was designed for. The gate may fail while the full system works. Under A the benchmark tests a system that is not the one that will run.

**If the recommendation is wrong.** The gate fails on G1. The cost is iteration on the channels without AI, which are the independent recall channels the design wants anyway, and a later step 3. It shows early: E1 runs on the development years before shadow mode starts, weeks before the held-out set is opened. If development recall at 50 is far from 0.80, that is reported to you then, with the design's own fail path (iterate on development data, or narrow scope). You are not asked to lower the bar.

**Reversible?** Until the held-out set is opened (Task 24). After that the reading is fixed.

**Who settles it.** You. E1 informs it but cannot decide it.

**Impact.** Low-attention recall and Recall@K are measured on history for C1 and C2 only. False negatives of the screen are measured on live intake only (D2).

## D2 — How screen sensitivity is judged, and the labelling load

**Question.** "Prospective screen sensitivity ≥ 0.90 on your labels": on which number is the verdict taken, and from how many labels?

**Alternatives.**
- **1.** Point estimate ≥ 0.90 from the stratified sample, 15 labels a day (7 of them on rejects).
- **2.** The same with 20 labels a day (11 on rejects).
- **3.** The same with 30 labels a day (20 on rejects).
- **4.** Require the interval's lower bound to pass 0.90.
- **5.** Two stages: judge after 28 days only when the estimate is clearly above or below; otherwise label 14 more days and judge all 42.

**Recommendation: 2, and the human reject audit continues after the gate** so the estimate keeps narrowing. If 20 a day is too much of your time, 1.

**Evidence.** *Simulated* (assumed: 1,500 items and 45 relevant a day, misses spread as in `step2-research.md`; 20,000 runs each). Share of 28-day runs in which the estimate comes out at 0.90 or more:

| True sensitivity | 15 a day | 20 a day | 30 a day |
|---|---|---|---|
| 0.95 | 84% | 82% | 87% |
| 0.90 | 63% | 59% | 57% |
| 0.85 | 41% | 34% | 26% |
| 0.80 | 24% | 17% | 9% |
| 0.71 | 6% | 2% | 0% |

*Published:* a 95% interval of half-width 0.10 needs about 1,000 labels at this prevalence; with no miss among 420 random rejects up to 257 misses stay possible. *Untested:* the true prevalence (your 60 labels give the first figure), and whether the second reader concentrates the misses (if it catches none, a screen at 0.80 passes in 30% of runs at 15 a day).

**Trade-offs and risks.** The criterion as written cannot be *demonstrated* in four weeks. A screen truly at 0.90 fails the reading about four times in ten; one at 0.80 passes one time in six at 20 a day. More labels cut the false passes, not the false fails. Alternative 4 would fail every screen, good or bad, so it tests nothing. Alternative 5 is untested arithmetic.

**If the recommendation is wrong.** A false pass: the screen loses more than a tenth of what you want, and step 3 is built on it; the continuing audit would show it within weeks, and C1, C2, C5 and C6 still nominate what the screen rejects. A false fail: iteration on the screen that was not needed.

**Reversible?** The sample size until the freeze (Task 21). The reading until the report.

**Who settles it.** You: it is your time (*assumption:* 15 to 20 minutes a day for 20 labels; the pilot measures it).

**Impact.** False negatives: this is the only direct measurement of them. Ranking reliability and precision: 4 labels a day from the list of 50 in every design, half-width about 0.09. Recall@K on live intake stays wide in every design (a true 0.31 is estimated between 0.16 and 0.70), because it depends on how many relevant items a day exist.

## D3 — Which positives the benchmark recall counts

**Question.** A benchmark positive must be replayed on its day. Only arXiv gives every paper of a past day in its first version. What happens to a positive that first appeared elsewhere (a part announcement, a product page, a paper never on arXiv)?

**Alternatives.** (a) Gate figure over arXiv positives; the others on a coverage list. (b) Count every unreplayable positive as a miss in the gate figure.

**Recommendation: (a), with both figures printed side by side.** The inclusive figure goes to the source-registry work as its list of what to add.

**Evidence.** *Measured:* the sources that would carry parts, patents and filings are blocked or wait for a key (`step1-intake.md`). *Assumption:* enough arXiv positives exist in every discipline. *Untested:* the share of real positives that never touched arXiv; for constraint-removing parts it may be most of them.

**Trade-offs and risks.** (a) judges the detector on what intake can see; a pass says nothing about parts, patents or products. (b) would fail the gate for a reason no Step 2 task can fix.

**If wrong.** The gate passes while a whole class of opportunity is invisible. The coverage list makes that visible in the same report; it does not hide it.

**Reversible?** Yes, until the held-out set is opened; both figures are computed either way.

**Who settles it.** You: it defines the denominator.

**Impact.** Application-space arbitrage and commercial potential depend most on the classes that are off arXiv. This decision does not weaken them; it reports them as a source gap, not as a detector score.

## D4 — A discipline with too few positives

**Question.** "No discipline below 0.50": what if a discipline has fewer than 5 held-out positives after collection?

**Alternatives.** (a) Reported, not judged. (b) Judged whatever its count. (c) Collection continues until every discipline has 5.

**Recommendation: (a), read strictly: not judged means not claimed.** The report says discovery is unproven for that discipline. The target stays 5 or more per discipline; the set is never padded with weaker cases to reach it.

**Evidence.** *Measured arithmetic:* 3 of 5 has a 95% interval of 0.23 to 0.88; with 2 or 3 cases one paper decides the verdict. *Untested:* how many real positives each discipline yields.

**Trade-offs and risks.** (b) lets one paper pass or fail a discipline. (c) invites weak cases. (a) may leave IoT or materials unjudged.

**If wrong.** A discipline you care about carries no verdict. That is visible, and more cases can be added for a later run on a fresh held-out period.

**Reversible?** Yes. **Who settles it.** You.

## D5 — What "beats every baseline (paired test)" means

**Question.** Seven baselines, about 30 held-out low-attention positives. What must hold for each?

**Alternatives.** (a) Higher recall than each baseline, and an exact one-sided McNemar test at p < 0.05 for each separately; Holm-corrected values reported. (b) The Holm-corrected values must pass.

**Recommendation: (a).** The claim is a conjunction: every baseline must be beaten. For a conjunction, testing each at 0.05 already keeps the chance of a false overall claim at or below 0.05; a correction for multiple tests guards the opposite kind of claim ("beats at least one"). This is a standard result (intersection–union testing); I did not check it against a source in this session.

**Evidence.** *Measured arithmetic:* 5 wins and no loss gives p = 0.031 (passes (a)); 8 wins and 2 losses gives 0.055 (fails); under (b) the first threshold is 0.00625, which needs 8 wins and no loss. *Untested:* every baseline's recall. The strongest is likely plain embedding similarity, which is also the system's own C2 channel.

**Trade-offs and risks.** (b) can fail a system that is better than every baseline, for lack of cases. (a) on 30 cases still needs a clear margin over each baseline.

**If wrong.** Under (a), a system that is only slightly better is not certified; no false pass beyond the 5% level.

**Reversible?** Until the held-out set is opened. **Who settles it.** You.

**Impact.** Low-attention discoveries: this is the criterion that addresses your main fear directly, and it is not softened.

## D6 — GPU budget, hours, and the backlog after downtime

**Question.** How much model time a day, at which hours, and what happens after the PC was off for days or weeks?

**What changed in the plan on your instruction.** The first draft skipped later phases when a day's budget was reached. That weakens quality to fit a budget, so it is gone. Now:

- **Nothing is skipped.** At the budget the work waits and goes on when time frees up. Every item gets every phase.
- **Persistent and resumable.** A day's progress is in the database per phase; a killed job resumes the batch it was in, with the same neighbours; a finished model call is never paid twice (the governor's cache).
- **Each missed day gets its own list.** After an outage, items the sources deliver late are assigned to the day they were published on, inside the outage. Fourteen days off give fourteen lists of 50, not one list for 24,000 items.
- **Order without starvation.** The newest closed day goes first, so today's list is not held up; then the oldest unfinished day. At least half of every 24 hours' budget is kept for the oldest days while a backlog exists. Old days are worked in two rounds: first one screen and the second reader for every missed day, so nothing sits unscreened; then the remaining orderings and ranking arms.
- **Two budgets.** A normal one, and a larger one that applies only while a backlog exists.
- **Visible.** The dashboard and Sources show backlog days, items waiting, and the estimated days to clear. A warning shows when that estimate passes 7 days (*assumption*).
- **Outage days do not count toward the 28 shadow days** and get no label sample: their items are dated by publication, an approximation. The shadow clock pauses and resumes; it does not restart.

**Alternatives for the budgets.** Normal: 3 hours (default). Catch-up: 3, 8 or 24 hours a day. Hours: any, or a night window.

**Recommendation: 3 hours normal, 8 hours while catching up, any hour.**

**Evidence.** *Measured:* Gemma 0.60 to 0.86 s an item, Qwen 0.91 to 1.00 s (step 0); 1,470 to 1,670 items a weekday (step 1). *Computed:* a full shadow day at 1,700 items is about 2 h 20 min. Time to clear a backlog, with each new day's own work done first:

| Outage | At 3 h a day | At 8 h a day | At 24 h a day |
|---|---|---|---|
| 3 days | 11 days | 1.2 days | 8 hours |
| 14 days | 49 days | 5.8 days | 1.5 days |
| 30 days | 105 days | 12 days | 3.2 days |

Round one alone (every missed item screened once and read by the second model) takes about 36 minutes per missed day: 14 days in about 1.5 days at 8 hours. *Untested:* speeds under your daily use of the PC; whether intake itself can serve a gap of weeks (step 1's correction work; the arXiv connector today reads back 5 days).

**Trade-offs and risks.** At the normal budget a long outage never clears; the catch-up budget costs GPU hours you may want for other work. Dating late items by publication shifts a paper by a day or two against normal operation.

**If wrong.** A backlog drains slowly and old lists arrive late. No item is lost and no phase dropped; the budget is one setting.

**Reversible?** Yes, any time before the freeze; the budgets also after it (they change when work runs, not what it produces).

**Who settles it.** You for the two budgets and the hours. The pilot measures real times and may show the numbers need changing.

**Impact.** GPU use as above. Subscription use: none; Step 2's product code calls only the local models. One Codex task labels the benchmark draft blind (the weekly Codex allowance stood at 72% used on 2026-12-01).

## D7 — Where E5 runs

**Question.** E5 checks 100 extracted claims, abstract against full text, and needs you to mark each. Step 2 (the build order) or step 3 (the verification list)?

**Alternatives.** Step 2 after shadow mode; step 3.

**Recommendation: Step 2, after shadow mode.** Its 100 items are drawn from the real lists of 50, which exist only then, and its result decides whether step 3 fetches full text at all.

**Evidence.** *Measured, not the same thing:* Gemma copied its claim word for word in 89 to 94% of cases and invented no number in 1,109 claims (step 0). Whether the copied sentence is the *right* claim is untested. *Assumption:* about 2 hours of your time.

**Trade-offs and risks.** Two more hours after four weeks of labelling. It gates nothing in Step 2.

**If wrong.** Step 3 starts without knowing whether full text is worth fetching and measures it then.

**Reversible?** Yes. **Who settles it.** You (your time). **Impact.** Evidence quality only; none on recall or ranking.

## D8 — The interest statements

**Question.** C2 ranks items by similarity to written interest statements. Which statements?

**Alternatives.** The six seeds in Task 4 (IoT, embedded, edge AI, electronics, software tools, physical products); your own wording; more or fewer.

**Recommendation: start from the six and edit them in your words.**

**How interests act: as a signal, never a filter.** C2 holds 10 of the 50 places. C1 and the screen do not read the statements at all. At least 13 of the 50 places are reserved for items outside the interest profile. The screen's question and your labels ("technical advance", "product potential") are independent of personal interest, which is recorded apart.

**Evidence.** *Measured, small:* a paraphrase with no shared key term was ranked first by the vector channel and sixteenth by keywords (step 1). *Untested:* what C2 adds; E1 measures its unique recall on the development years, and rule R1 drops it if it adds under 10% and misses 0.5 on the low-attention subset.

**Trade-offs and risks.** Narrow statements pull the list toward what you already know; broad ones add noise. The quota caps either.

**If wrong.** Ten places a day are spent poorly; E1 and the ablation show it.

**Reversible?** Until the freeze; a change after it restarts the shadow clock (rule R8).

**Who settles it.** You: they are your interests. The wording may be tuned on development data only.

## D9 — What "low attention" means

**Question.** The design says "no repo, negligible stars or Hacker News at 30 days". Which numbers?

**Alternatives.** (a) Under 10 Hacker News points and under 50 stars at 30 days (a repository may exist). (b) Strict: no repository at 30 days and under 10 points. (c) Other numbers.

**Recommendation: (a) as the gate subset, with (b) reported beside it.** The thresholds are fixed before any candidate is listed.

**Evidence.** *None measured.* *Published:* Hacker News exposes today's points only; that they stop changing within 30 days is an assumption. Stars at 30 days need a `github_token`; without one, a positive with a known repository has unknown attention and is left out of the subset.

**Trade-offs and risks.** Looser numbers make the subset easier and larger; stricter ones make it truer to your fear and smaller (wider intervals, and D5 gets harder to pass).

**If wrong.** The "low-attention" figure describes papers that were in fact noticed. The strict subset beside it limits that.

**Reversible?** Until collection starts (Task 11). Changing it after seeing results would not be honest.

**Who settles it.** You. The distribution of attention among candidates may be looked at first; it reveals nothing about any system.

**Impact.** Low-attention discoveries: this defines the subset of criteria G1 and G2.

## D10 — The lab day's boundary

**Question.** At which hour does a day of intake close and its list get built?

**Alternatives.** 12:00 UTC (15:00 your time; list ready about 17:20); another hour.

**Recommendation: 12:00 UTC, confirmed or changed by the pilot.**

**Evidence.** *Measured, one day:* arXiv's announcement of 1 December became visible in stages between 03:58 and 07:04 UTC; a boundary at 12:00 keeps one announcement inside one day. *Pending:* the arrival times of the 24-hour run.

**Trade-offs and risks.** A boundary inside an announcement splits it over two lists; nothing is lost, the lists are uneven.

**If wrong.** Uneven days. One setting.

**Reversible?** Until the freeze. **Who settles it.** The pilot. You only say at what time of day you want the list.

## D11 — The parked step 1 findings

**Question.** Six findings were parked "to step 2" in `step1-decisions.md` (rows 34 and 36). Where does each go, given your rule that known discovery-critical ingestion issues belong to step 1?

**Recommendation.**

| Finding | Recommended place | Why |
|---|---|---|
| "Why not?" can call a run coverage for a repository or site it did not read, and does not map arXiv groups (19) | Step 2, Task 19 | Task 19 rewrites that code to name the failing stage of a missed item |
| Replaying an old rejected record can overwrite an item's current text (row 34) | Step 1 close-out | It is an ingestion correctness fault; the screen reads that text |
| A worker that cancels its own task leaves health stale | Step 1 close-out | With a PC that is often off, a stopped intake that looks healthy is a silent gap |
| A record whose id equals a configured value is rejected | Stay parked | Rare, and visible as a rejected record |
| A GitHub redirect to another host leaves that host open after a 429 | Stay parked | Politeness, not loss |
| A key or address under 8 characters is not hidden | Stay parked | Documented; use full-length values |
| Sources can miss a run that ends as its event stream connects (21) | Stay parked | A display fault; the data is right |

**Evidence.** *Measured:* each was shown by a review with a reproduction or a code path (`step1-decisions.md`). None has occurred in the live run so far (*measured:* 0 rejected records, no replay run).

**Trade-offs and risks.** Moving two items adds to step 1's close-out list. Until you decide, the plan keeps the row 34 fix in Task 19, so it is not dropped by either side.

**If wrong.** A parked item bites: each is visible when it does, except the stale health, which is why it is recommended for step 1.

**Reversible?** Yes. **Who settles it.** You: it moves work between the two steps.
