# Step 2 — Discovery Lab: research notes

Written 2026-12-01, before any Step 2 code. These notes list the questions the Step 2 design depends on, what outside evidence says about them, and what that evidence decides in the plan (`docs/superpowers/plans/2026-12-01-step2-discovery-lab.md`). Nothing here was measured on this project's data except where a line says **Measured**.

## How this was researched

1. **Three research tasks on Codex** (gpt-6.2-sol, medium effort, read-only, with web access, 2026-12-01): `codex-1796109884125-1` (ranking), `codex-1796110149272-2` (measurement), `codex-1796110468809-3` (benchmark and missed log). The unedited reports are on the owner's PC in `C:\Users\certa\.claude\pixel-office\runs\` (`agy-1796110149242.json`, `agy-1796110468782.json`, `agy-1796110822041.json`, key `response`).
2. **Marks.** `[read]` = the research task opened and read the source. `[snippet]` = it saw only a search snippet or an abstract. **Unverified** = no source confirmed it. I did not open the sources myself; a `[read]` mark is the research task's statement, not mine.
3. **My own arithmetic**, in "Calculations" below: a simulation of the labelling design, the screening time per day, and interval and test numbers. The script is printed at the end so every figure can be reproduced.
4. **Project measurements** are quoted from `local-model-benchmark.md`, `step1-intake.md` and `step1-volume-investigation.md`, with the file named.

## The open questions

| # | Question | Needs outside evidence? | Answered in |
|---|---|---|---|
| Q1 | The screen keeps 31–40% of papers. What turns about 500 kept items a day into a list of 50? | Yes | A |
| Q2 | One decision in ten flips with the batch neighbours. Is the flip rate a usable ranking signal, and do anchors stabilise it? | Yes | A |
| Q3 | Rank fusion or per-channel quotas for combining channels? | Yes | A |
| Q4 | Can "screen sensitivity ≥ 0.90" be shown with about 420 labels? Which sampling design and estimator? | Yes | B |
| Q5 | How is Recall@50 a day estimated when most items are never judged? | Yes | B |
| Q6 | Which paired test compares the system with eight baselines on 40 to 150 positives, and what can such a test detect? | Yes | B |
| Q7 | May a model from another provider stand in for the owner's labels? | Yes | B |
| Q8 | One rater: how is the reliability of the labels checked? | Yes | B |
| Q9 | What does "≥ 1 estimated miss per week in a stratum" mean at 5 human audits a day? | Yes | B |
| Q10 | Where do dated positives come from, and which lists already exist? | Yes | C |
| Q11 | Can first-version texts and day-30 attention be rebuilt for a past date, free and by script? | Yes | C |
| Q12 | How are random same-day negatives drawn, and what about hidden positives among them? | Yes | C |
| Q13 | Which items may test the language models (training cutoffs)? | Yes | C |
| Q14 | How does the missed-item log become benchmark cases without spoiling the estimates? | Yes | C |
| Q15 | How is "lead time to mainstream" defined? | Yes | C |
| Q16 | What does "recall at 50 candidates a day" mean on a benchmark whose days hold a handful of items? | No: a definition | Design consequences 6 |
| Q17 | How much GPU time does a shadow day take at the measured intake? | No: arithmetic | Calculations |
| Q18 | Which Step 1 measurements does the plan still wait for? | No | The plan, "Inputs still pending from Step 1" |

## A. From a coarse screen to a list of 50

**Reranking with small open models** (all figures are nDCG@10 on TREC DL19/DL20, a web-search task, not this task)
- Pointwise scoring costs one call per item and does not depend on the order of the candidates. An 11B model's yes/no token likelihood scored .644/.632. In a GPT-3.5 comparison, a verbal 0–10 score did worse (.546/.554) than the token likelihood (.625/.634). https://arxiv.org/html/2310.09497 [read] · https://arxiv.org/html/2406.11678 [read]
- Pairwise comparison of all pairs costs 249,500 to 3,998,000 calls for 500 to 2,000 items. With a heap it is 1,898 to 5,098 calls for the first 50, and scored .708/.699 at 11B. https://arxiv.org/html/2310.09497 [read] · https://arxiv.org/html/2306.17563 [read]
- Listwise sliding windows (20 items, stride 10) cost 49 to 199 calls a pass but depend on the input order: shuffling dropped RankGPT-3.5 from .6855 to .6158; a 7B model trained for it lost little (.7420 to .7378). https://arxiv.org/html/2312.02724 [read] · https://arxiv.org/html/2309.15088 [read]
- Setwise comparison (pick the best of 4) with a heap: about 130 calls for 100 candidates at 11B, .706/.688, close to the pairwise heap at half the calls, and more robust to order than listwise. For 150 candidates and the first 50: at most 399 calls. https://arxiv.org/html/2310.09497 [read]
- Tournament ranking with an 8B model beat sliding windows (.712/.668 against .595/.545) but lost to them at 13B. https://arxiv.org/html/2406.11678 [read]
- Ollama documents top-token log probabilities in its generate API. https://docs.ollama.com/api/generate [read]. **Unverified:** that this works with Gemma 4 12B, Ollama 0.40.19 and this prompt on this PC.

**Agreement across repeated screens as a score**
- Agreement between sampled answers was studied as a confidence signal; the paper reports "notable improvements" with 3 to 5 samples and saturation after 15 to 20, measured on GPT-3.5. **Corrected by the independent check:** it compared agreement with verbal confidence on closed models only; for open models it compared against token probabilities. The earlier line here (a 7B model, Brier .216 against .384) is not supported. https://arxiv.org/html/2402.13904
- A 2026 text-classification study: vote share "was not generally a better error detector than single-call token probabilities", with mixed results by model (a 3B model: token probability better on all three datasets; a 7B model: vote share better on one). The small models used 3 repeats. https://www.mdpi.com/2078-2489/17/11/1115 (checked independently)
- Aggregating rankings over shuffled inputs helped one model on DL19 (.6683 to .6870) and hurt with a stronger first stage (.7459 to .7413). https://aclanthology.org/2024.naacl-long.129.pdf [read]
- **Unverified:** that the share of orderings in which this screen keeps an item tracks the owner's relevance. No source measured that.

**Batch effects**
- Batching lowers accuracy and results depend on position and order. BoolQ with GPT-4: 90.6% one item at a time, 87.8% at batch 32 without voting, 90.9% with voting over 9 permuted rounds, at 27.4% of the tokens. With GPT-3.5 voting did not recover the loss (86.8% single, 70.0% at batch 32, 77.8% after 9 rounds). **Corrected by the independent check:** the earlier figures here (72.8% at batch 64; 15.7% of the calls) were not found. https://arxiv.org/html/2309.00384
- Mixing items of different quality in a batch helped scoring; added negative examples made it worse; subtracting the batch's mean score gave 6–8% on two Google models. https://aclanthology.org/2024.acl-long.846.pdf [read] · https://research.google/blog/batch-calibration-rethinking-calibration-for-in-context-learning-and-prompt-engineering/ [read]
- **Unverified:** that identical anchor items in every batch stabilise a verdict. No source tested it.

**Combining channels**
- Reciprocal rank fusion rewards agreement by construction. With k = 60, an item at rank 1 in one channel and absent from the others scores 0.0164; an item at rank 50 in two channels scores 0.0182 and passes it. https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf [read]. A 2026 preprint found fusion worse than the better of its two components on 13–48% of queries (checked independently; the earlier "20–40%" was wrong). https://arxiv.org/pdf/2610.30612 [read]
- **Measured here** (step 1 plan session): with the five fixed search queries, the best vector match for one query fell to rank 6 after fusion, behind items that were mediocre in both lists.
- Fixed quotas and round-robin with duplicates removed reserve places per channel. The published evidence for interleaving is about comparing rankers through clicks, not about recall. https://www.microsoft.com/en-us/research/wp-content/uploads/2016/06/ftir-online-evaluation-final-journal.pdf [read]. **Unverified:** an offline winner between quotas, round-robin and fusion for a list like this one.
- A one-weight blend of lexical and semantic scores, tuned on few labels, beat rank fusion. https://arxiv.org/abs/2210.11934 [snippet]
- Diversification: MMR penalises similarity to what is already chosen; xQuAD rewards coverage of aspects. https://aclanthology.org/X98-1025.pdf [read] · https://terrierteam.dcs.gla.ac.uk/publications/ecir2010_rodrygo_div.pdf [read]

**Learning from labels (systematic-review screening)**
- Active learning reached 95% recall after screening 38.3% of one review (naive Bayes). https://pmc.ncbi.nlm.nih.gov/articles/PMC13032669/ [read]
- A zero-shot 70B model with a reranker found 34.1% / 59.3% / 72.0% of the relevant records in the first 1% / 5% / 10%. https://aclanthology.org/2025.findings-acl.412.pdf [read]
- A preprint reports work saved at 95% recall of .786 for active learning, .805 for a zero-shot model and .830 for the two combined. https://www.medrxiv.org/content/10.64898/2026.10.09.26365173v2.full.pdf [snippet]
- **Unverified:** whether a classifier on sentence embeddings matches a zero-shot model at 100 to 400 labels and a prevalence of a few percent. The closest comparison used TF-IDF. https://link.springer.com/article/10.1186/s13643-026-03199-6 [read]

## B. Measuring misses

**Screen sensitivity from a stratified sample**
- Draw probability samples from strata of known size; estimate the relevant total of a group as the sum of each sampled label divided by its inclusion probability; sensitivity is the ratio of the kept total to the kept-plus-rejected total. The totals are unbiased; the ratio has a small-sample bias. https://arxiv.org/html/1202.2880 [read]
- Worked example of the research task (56,000 items in 28 days, 35% kept, prevalence 3%, true sensitivity 0.90): rejects then hold 168 positives among 36,400 items (0.46%). A 95% interval of half-width 0.10 needs **813 reject labels and 192 kept labels**. The best split of 420 labels (340 reject, 80 kept) gives half-width **0.156** and expects 1.57 confirmed misses. A result of 2 misses in 340 rejects and 6 relevant in 80 kept has a conservative interval of [0.354, 0.994]. **"≥ 0.90" cannot be demonstrated with 420 labels drawn this way.** https://arxiv.org/html/1202.2880 [read] · https://link.springer.com/article/10.1186/s13643-020-01521-4 [read]
- With no miss in n random rejects the 95% upper limit of the miss rate is about 3/n. Measured directly on known positives, even zero misses needs 29 positives to put the miss rate below 0.10. https://www.medicine.mcgill.ca/epidemiology/hanley/c607/ch08/zero_numerator.pdf [read] · https://edrm.net/resources/project-guides/edrm-statistical-sampling-applied-to-electronic-discovery/ [read] · https://arxiv.org/html/2108.12746 [read]

**Recall@50 with incomplete judgments**
- Judge random samples of the daily first 50, of the lower-ranked keeps and of the rejects, and estimate numerator and denominator with inverse-probability weights. Treating unjudged items as not relevant, or judging only what the systems returned, favours the systems that fed the pool. https://arxiv.org/html/1202.2880 [read] · https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=51236 [read]
- The inferred measures of the retrieval literature (infAP, infNDCG, statAP, bpref) target average precision, nDCG or preferences, not recall at a budget. https://www-nlpir.nist.gov/projects/tv2006/infap/inferredAP.pdf [read] · https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=150469 [read] · https://www.khoury.northeastern.edu/home/jaa/papers/drafts/statAP.pdf [snippet]

**Paired comparison on few positives**
- Per baseline: b = positives only the system has within the budget, c = positives only the baseline has. The exact McNemar test treats b as Binomial(b + c, 0.5). A paired bootstrap gives the interval of the difference; when several positives share a day, whole days are resampled. Holm's method corrects for eight comparisons, starting at 0.05/8 = 0.00625. https://pmc.ncbi.nlm.nih.gov/articles/PMC3716987/ [read] · https://www.academia.edu/2666446/A_comparison_of_statistical_significance_tests_for_information_retrieval_evaluation [read] · https://www.academia.edu/77036515/A_Simple_Sequentially_Rejective_Multiple_Test_Procedure [read]
- Interval widths: 24 of 40 (0.60) is [0.446, 0.737] by Wilson and [0.433, 0.751] by Clopper–Pearson; 104 of 130 (0.80) is [0.723, 0.860] and [0.721, 0.865]. https://arxiv.org/html/1303.1288 [read]

**A model as a stand-in labeller**
- Automatic judges ranked whole systems like human judges (Kendall τ above 0.90 on TREC 2023 data, 0.929 at TREC 2024) while agreeing poorly item by item (κ about 0.18), and disagreeing on which system differences are significant; a submission built for the purpose inflated its automatic score. https://arxiv.org/html/2502.13908 [read] · https://arxiv.org/html/2411.08275 [read] · https://arxiv.org/html/2411.13212 [read] · https://arxiv.org/html/2412.17156 [read]
- Prediction-powered inference keeps human labels as the truth and uses model labels to narrow the interval: reported reductions of about 20 to 35% on three benchmark examples. It needs probability-sampled human labels across the whole frame. https://www.stat.ubc.ca/~john/papers/AngelopoulosScience2023.pdf [read] · https://arxiv.org/pdf/2406.04291 [read]

**One rater**
- Pilot the rubric before freezing it; hide verdict, rank and nomination; mix blind repeats of earlier items into later days after a fixed delay; report raw agreement and Cohen's κ. For "uncertain" labels report the two bounds that count them as relevant and as not relevant. https://acilci.net/wp-content/uploads/2014/02/Guidelines-for-reporting-reliability-and-agreement-studies-GRRAS-were-proposed.pdf [read] · https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-04 [read]

**The reject audit**
- A week's estimate for a stratum is the sum over days of (stratum size × misses found ÷ sample size). At 35 human audits in 9,100 weekly rejects, one true miss is seen with probability 0.385%; one observed miss estimates 260; zero observed leaves an upper limit of 745. **The rule "≥ 1 estimated miss a week" therefore fires on any single confirmed miss and has almost no power to see one true miss a week.** https://link.springer.com/article/10.1186/s13643-020-01521-4 [read]
- Two-phase sampling is the fitting design: a second model reads rejects, the human labels random samples of both what it kept and what it rejected, and each label is weighted by the product of the two sampling fractions. https://www150.statcan.gc.ca/n1/en/pub/12-001-x/2003002/article/6787-eng.pdf [read]

## C. The benchmark and the missed log

**Existing lists of dated positives.** None covers 2018–2024 with first-appearance dates in the fields this project needs.
- Disruption index: 45 million papers, cohorts to 2010, CC BY 4.0; citation inflation drives it. https://www.nature.com/articles/s41586-022-05543-x [snippet] · https://zenodo.org/records/7258379 [read]
- Sleeping beauties: papers from 1893 to 2011, selected by delayed citations. https://arxiv.org/pdf/1505.06454 [read]
- Test-of-time awards honour papers about ten years old (the 2021–2024 SIGCOMM awards: papers of 2010–2014). https://www.sigcomm.org/awards/acm-sigcomm-test-of-time-paper-award [read]
- MIT Technology Review's yearly ten are editorial picks; an audit of 40 picks from 2001–2005 found 4 above $10 billion in sales by 2015, while 8 technologies it had omitted passed that mark. Usable as dated hype controls, not as positives. https://pmc.ncbi.nlm.nih.gov/articles/PMC5552300/ [read]
- SciSciNet (134 million papers, CC0) links papers to patents, trials and news. https://pmc.ncbi.nlm.nih.gov/articles/PMC10235093/ [read]
- Method precedents: a benchmark that freezes evidence at a date and scores later outcomes (https://arxiv.org/html/2601.07606v1 [read]); a walk-forward evaluation of trend detectors against 22 documented events, in which a simple peak baseline matched or beat the detectors (https://www.mdpi.com/2078-2489/17/11/1139 [read]).

**Rebuilding a past date**
- arXiv first versions: the Atom API with `id_list=<id>v1` returns that version's title, abstract and submission time; a bare id returns the latest. One connection, one request per three seconds; metadata reuse is allowed. https://info.arxiv.org/help/api/user-manual.html [read] · https://info.arxiv.org/help/api/tou.html [read]. **Measured here** (`step1-volume-investigation.md`): a `submittedDate` range query returned a whole group-day in one answer (`max_results=2000`), 1,084 distinct papers for one day over the six configured groups.
- Hacker News: Algolia exposes current points and filters by posting time (`numericFilters=created_at_i…`), 10,000 requests an hour, no key. https://hn.algolia.com/api [snippet]. Points as of day 30 are not stored anywhere. **Assumption:** a story's points today equal its points at day 30, because voting on a story ends within weeks. Unverified.
- GitHub: the stargazers endpoint returns `starred_at` with the media type `application/vnd.github.star+json`, for stars that still exist; 60 requests an hour without a token, 5,000 with one. Removed stars cannot be recovered. https://docs.github.com/en/rest/activity/starring [read] · https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api [read]
- Wikipedia: the earliest visible revision of an article (`prop=revisions&rvdir=newer&rvlimit=1`), no key; moves and redirects must be checked. https://www.mediawiki.org/wiki/API%3ARevisions [snippet]
- Citations by year: OpenAlex `counts_by_year` covers the last ten years. https://help.openalex.org/data/works/attributes/ [read]. The project's rule keeps OpenAlex off until a contact address is set.
- The Kaggle arXiv snapshot (1.8 GB zipped, latest abstract only) is over the 100 MB download rule and is not needed.

**Random same-day items**
- Draw without replacement from a frozen day and source. A sampled candidate set can rank systems differently from the full set (shown for recommenders with 100 sampled candidates). https://arxiv.org/pdf/1708.05031 [read] · https://ijcai.org/proceedings/2021/0651.pdf [read]
- A relevant item discovered among the random ones is judged by the same rubric and then counts in the denominator. https://trec.nist.gov/pubs/trec19/papers/LEGAL10.OVERVIEW.pdf [read]

**Training cutoffs**
- Models judge what they have read about differently: forecasting accuracy kept a 52% gap between simulated and true ignorance across nine models; a review-prediction study found 69% accuracy before the cutoff against 66% after. https://ijcai.org/proceedings/2026/650 [read] · https://doi.org/10.1038/s41586-026-10265-5 [snippet]
- **Gemma 4 12B: pretraining cutoff January 2025** (model card; fetched a second time on 2026-12-01 by a separate check, which read "with a cutoff date of January 2025"). So the held-out years 2023–2024 are inside its training data. https://huggingface.co/google/gemma-4-12B-it [read]
- **Qwen 3.5 9B: no cutoff stated** on its model card. https://huggingface.co/Qwen/Qwen3.5-9B [read]. Only live intake is safely after it.

**The missed log**
- Store each miss as a replayable case: identifier and source, first-public and discovery times, the text as it was, the signals as they were, the configuration, the first failing stage, causes, the fix and whether it also helps similar cases. Precedents: behavioural test suites (https://aclanthology.org/2020.acl-main.442/ [read]), residual sampling in legal review (https://trec.nist.gov/pubs/trec19/papers/LEGAL10.OVERVIEW.pdf [read]), post-mortems with a timeline (https://sre.google/sre-book/postmortem-culture/ [read]).
- An item found elsewhere first has already drawn attention, so the log under-represents quiet misses. Logged cases belong in a regression suite; the frozen held-out set stays the source of the headline numbers, because a test set that is reused adaptively overfits. https://arxiv.org/abs/1506.02629 [read]

**Lead time**
- Elapsed time from the first actionable alert to a marker fixed in advance; cases that have not crossed the marker by the cut-off date are right-censored, not dropped. Marker choice shapes the result. https://arxiv.org/pdf/2606.12828 [read]

## Design consequences

Each line names the finding it rests on. The plan fixes these before any measurement.

1. **The list of 50 is built by quotas per channel, with rank fusion as a compared arm, not the default.** Fusion can bury an item only one channel ranks highly (A: the formula; the step 1 measurement). The spec already asks for quotas. Whether quotas win is unverified, so the first experiment compares them on the development set.
2. **Several ranking arms run side by side during shadow mode; one is named the primary arm before it starts.** No published result settles which method works for a 12B model on a vague criterion (A). The arms: screen score from three orderings and a strict prompt; a token-likelihood score (A: likelihood beat verbal scores, and beat vote share in one study); a setwise rerank of the first 150 (A: half the calls of pairwise at similar quality). All are computed from the same day's data, so they cost GPU minutes, not labels.
3. **Anchor items are not built.** No evidence supports them (A). Batch sensitivity is handled by three orderings.
4. **A learned ranker is an exploratory analysis at the end, never part of the frozen shadow configuration.** Shadow mode needs frozen prompts (spec), and the evidence at this label count is thin (A).
5. **The sensitivity criterion gets an operational reading and an honest statement of what 420 labels can show** (B, and the simulation below). The second reader stratifies the rejects so that the owner's reject labels go where misses are likelier (B: two-phase sampling).
6. **"Recall at 50 a day" on the benchmark is measured against a whole announcement batch**: every arXiv paper of the configured categories that the arXiv schedule puts in the same announcement as the positive, about 1,000 on a weekday, not ten sampled ones (C: sampled candidate sets can mislead; and with ten negatives a list of 50 holds everything). The batch is reconstructed from submission times and is an approximation, measured in the plan's Task 11. The spec's "about 10× random items" is kept as the minimum.
7. **The language models are never scored on the benchmark.** The held-out years are inside Gemma's training data and Qwen's cutoff is unknown (C). The benchmark tests the channels without AI and the baselines; the models are judged on live intake only.
8. **Model labels never replace the owner's.** A second provider labels the benchmark draft blind and the owner settles disagreements (spec). During shadow mode only owner labels count (B: item-level agreement is poor).
9. **Blind repeats measure the owner's own consistency** (B).
10. **"≥ 1 estimated miss a week" is read as: any confirmed miss opens a post-mortem** (B: the rule cannot be read any other way at this audit rate).
11. **Missed items become regression cases and stay out of every headline estimate** (C).
12. **Benchmark positives are drafted by hand against written rules**; no existing list covers the years and fields (C).

## Calculations

### What 420 labels can show (simulation)

Assumed population, per day: 1,500 screened items, 45 relevant (3%), first-pass sensitivity 0.90. Six strata, with the relevant items spread as in the script. 20,000 simulated 28-day runs each. "Range of the estimate" is the 2.5th to 97.5th percentile of the stratified estimate, so it shows what the estimate does when the truth is known.

| Design (labels a day by stratum S1…S6) | Labels | True sensitivity | Range of the estimate | Runs with no confirmed miss |
|---|---|---|---|---|
| A: 3 / 3 / 3 / 2 / 2 / 2 | 420 | 0.90 | 0.61 – 1.00 | 13.7% |
| **B: 2 / 2 / 2 / 2 / 3 / 4** (the plan's) | 420 | 0.90 | 0.66 – 1.00 | 8.7% |
| C: 2 / 2 / 2 / 3 / 5 / 6 (20 a day) | 560 | 0.90 | 0.71 – 0.99 | 2.3% |
| D: design B, the second reader catches nothing | 420 | 0.90 | 0.64 – 1.00 | 25.3% |
| E: design B, 15 relevant a day (1%) | 420 | 0.88 | 0.53 – 1.00 | 35.4% |
| F: design B, a poor screen | 420 | 0.72 | 0.43 – 0.94 | 0.1% |

Strata: S1 primary arm's first 10; S2 its places 11–50; S3 in another arm's first 50 only; S4 nominated or kept but in no list; S5 rejected by the screen and kept by the second reader; S6 rejected by both.

Reading:
- With a true sensitivity of 0.90 the estimate lands anywhere between about 0.66 and 1.00. A point estimate of 0.90 or more is therefore weak evidence; a poor screen (row F) is told apart only because its range ends at 0.94.
- Moving labels to the rejects (A to B) narrows the range a little and costs nothing on the ranking estimates. Twenty labels a day (C) narrows it further.
- **Prospective Recall@50 depends on how many relevant items a day there are, which nobody has measured.** At 45 relevant a day a list of 50 cannot hold 80% of them unless 36 of its 50 are relevant. In the same simulation a true Recall@50 of 0.31 is estimated anywhere in 0.16 – 0.70. The owner's 60 labels give the first prevalence figure.
- Precision of the list is well measured: 4 labels a day from the first 50 give 112 labels, a half-width of about 0.09.

### How often the point-estimate reading of "≥ 0.90" passes (simulation)

Same assumed population. Share of 28-day runs whose stratified estimate is 0.90 or more, 20,000 runs each.

| True sensitivity | 15 a day (2/2/2/2/3/4) | 20 a day (2/2/2/3/5/6) | 30 a day (2/2/2/4/8/12) |
|---|---|---|---|
| 0.95 | 84% | 82% | 87% |
| 0.90 | 63% | 59% | 57% |
| 0.85 | 41% | 34% | 26% |
| 0.80 | 24% | 17% | 9% |
| 0.71 | 6% | 2% | 0% |

If the second reader catches none of the misses, 15 a day gives 58% at a true 0.90 and 30% at a true 0.80. More labels cut the false passes; they do not cut the false fails of a screen that is exactly at 0.90.

```python
"""How often does the point-estimate reading of "sensitivity >= 0.90" pass, for a given true sensitivity?
Population per day: 1,500 screened items, 45 relevant. Misses M = 45 * (1 - s) are spread
11% S3, 11% S4, 39% S5, 39% S6 (the spread of step2-research.md, design B)."""
import numpy as np

rng = np.random.default_rng(1)
DAYS = 28
SIZES = (10, 40, 60, 565, 90, 735)


def strata(s: float, reader_share: float = 0.39):
    m = 45 * (1 - s)
    rest = 0.78 - reader_share
    return [
        (10, 4.0, 4.0), (40, 10.0, 10.0), (60, 6.0, 6.0 - 0.11 * m),
        (565, 25.0 - 0.78 * m + 0.11 * m, 25.0 - 0.78 * m),
        (90, reader_share * m, 0.0), (735, rest * m, 0.0),
    ]


def passes(s: float, alloc, reps: int = 20000, reader_share: float = 0.39) -> tuple[float, float]:
    st = strata(s, reader_share)
    N = np.array([x[0] for x in st]) * DAYS
    P = np.round(np.array([x[1] for x in st]) * DAYS).astype(int)
    K = np.round(np.array([x[2] for x in st]) * DAYS).astype(int)
    n = np.array(alloc) * DAYS
    ok = 0
    for _ in range(reps):
        tk = ta = 0.0
        for h in range(6):
            d = rng.multivariate_hypergeometric([K[h], P[h] - K[h], N[h] - P[h]], n[h])
            w = N[h] / n[h]
            tk += w * d[0]
            ta += w * (d[0] + d[1])
        ok += ta > 0 and tk / ta >= 0.90
    return K.sum() / P.sum(), ok / reps


for name, alloc in (("15 a day 2/2/2/2/3/4", (2, 2, 2, 2, 3, 4)), ("20 a day 2/2/2/3/5/6", (2, 2, 2, 3, 5, 6)),
                    ("30 a day 2/2/2/4/8/12", (2, 2, 2, 4, 8, 12))):
    for s in (0.95, 0.90, 0.85, 0.80, 0.70):
        true, p = passes(s, alloc)
        print(f"{name}: true sensitivity {true:.2f} -> estimate >= 0.90 in {p:.0%} of runs")
print("second reader catches no miss (all misses among stable rejects):")
for s in (0.90, 0.80):
    true, p = passes(s, (2, 2, 2, 2, 3, 4), reader_share=0.0)
    print(f"15 a day: true sensitivity {true:.2f} -> estimate >= 0.90 in {p:.0%} of runs")
```

### Clearing a backlog after downtime

A full shadow day at 1,700 items is about 140 minutes of model time (below). With each new day's work done first, the spare time per 24 hours is the budget minus 140 minutes. Days to clear: 3 hours a day: 11 (3 days off), 49 (14 days), 105 (30 days). 8 hours a day: 1.2, 5.8, 12. 24 hours a day: 0.3, 1.5, 3.2. Round one alone (one screen and the second reader, about 37 minutes per missed day) covers 14 days in about 1.5 days at 8 hours.

### Interval and test figures used in the plan

Wilson 95% intervals (computed with `tnl.bench_screen.wilson`): 56 of 70 → [0.69, 0.88]; 18 of 30 → [0.42, 0.75]; 14 of 20 → [0.48, 0.86]; 3 of 5 → [0.23, 0.88]; 57 of 63 → [0.81, 0.96].

Exact one-sided McNemar p for b wins against c losses: (5, 0) 0.031; (6, 0) 0.016; (8, 0) 0.0039; (9, 1) 0.011; (10, 1) 0.0059; (8, 2) 0.055. On 30 held-out low-attention positives, beating a baseline at the Holm-corrected first threshold (0.00625) needs about 8 wins and no loss, or 10 wins and 1 loss.

### GPU time of a shadow day

Speeds from `local-model-benchmark.md`: Gemma 4 12B 0.60 to 0.86 s an item at batch 10 (0.72 used), 1.16 s at batch 1; Qwen 3.5 9B 0.91 to 1.00 s (0.95 used). Volume from `step1-volume-investigation.md`: 1,470 to 1,670 distinct items on an ordinary weekday (1,250 on a US holiday), of which the technology sources give about 1,600 at most (**assumption** until the 24-hour run reports items by first sight).

| Work per day at 1,600 items | Calls or items | Minutes |
|---|---|---|
| Gemma, inclusive prompt, three orderings | 4,800 items | 58 (48–69) |
| Gemma, strict prompt, one ordering | 1,600 items | 19 |
| Qwen, inclusive prompt, one ordering (second reader and audit) | 1,600 items | 25 |
| Token-likelihood arm on kept items (40%), one item a call | 640 calls | 12 |
| Setwise rerank of 150 | ≤ 399 calls, 2 s assumed | ≤ 13 |
| **Total** | | **about 2 h 10 min** |

The owner accepted the measured volume on 2026-12-01; the earlier estimate of 3,000 to 6,000 items a day is not a target and no budget is sized on it. Step 1's intake corrections (`step1-intake-corrections.md`) add about 30 `math.NA` papers a day and the late-announced papers, so about 1,700 is the upper working figure: about 2 h 20 min. The 3-hour budget is passed at about 2,200 items a day. Embedding stays on the CPU (67 ms an item, `step1-intake.md`).

### The simulation script

```python
"""Expected precision of the shadow-mode estimates under an assumed population.
Strata per day: (N, positives, positives kept by the first screen pass, in top 50, in top 10)."""
import numpy as np
rng = np.random.default_rng(0)
DAYS = 28
def run(name, strata, alloc, reps=20000):
    N = np.array([s[0] for s in strata]) * DAYS
    P = np.round(np.array([s[1] for s in strata]) * DAYS).astype(int)
    K = np.round(np.array([s[2] for s in strata]) * DAYS).astype(int)
    n = np.array(alloc) * DAYS
    top50 = np.array([s[3] for s in strata]); top10 = np.array([s[4] for s in strata])
    sens, r50, r10, zero_miss = [], [], [], 0
    for _ in range(reps):
        tk = ta = t50 = t10 = 0.0; misses_seen = 0
        for h in range(len(N)):
            draw = rng.multivariate_hypergeometric([K[h], P[h] - K[h], N[h] - P[h]], n[h])
            w = N[h] / n[h]
            tk += w * draw[0]; ta += w * (draw[0] + draw[1]); misses_seen += draw[1]
            t50 += w * (draw[0] + draw[1]) * top50[h]; t10 += w * (draw[0] + draw[1]) * top10[h]
        zero_miss += misses_seen == 0
        if ta > 0:
            sens.append(tk / ta); r50.append(t50 / ta); r10.append(t10 / ta)
    q = lambda a: np.percentile(a, [2.5, 50, 97.5]).round(3)
    print(name, n.sum(), round(K.sum() / P.sum(), 3), q(sens), f"{zero_miss / reps:.1%}", q(r50), q(r10))
enriched = [(10, 4.0, 4.0, 1, 1), (40, 10.0, 10.0, 1, 0), (60, 6.0, 5.5, 0, 0),
            (565, 21.5, 21.0, 0, 0), (90, 1.75, 0.0, 0, 0), (735, 1.75, 0.0, 0, 0)]
run("A", enriched, (3, 3, 3, 2, 2, 2))
run("B", enriched, (2, 2, 2, 2, 3, 4))
run("C", enriched, (2, 2, 2, 3, 5, 6))
flat = [enriched[0], enriched[1], enriched[2], (565, 21.5, 21.0, 0, 0), (90, 0.38, 0.0, 0, 0), (735, 3.12, 0.0, 0, 0)]
run("D", flat, (2, 2, 2, 2, 3, 4))
low = [(10, 3.0, 3.0, 1, 1), (40, 6.0, 6.0, 1, 0), (60, 2.0, 1.8, 0, 0),
       (565, 2.5, 2.4, 0, 0), (90, 0.75, 0.0, 0, 0), (735, 0.75, 0.0, 0, 0)]
run("E", low, (2, 2, 2, 2, 3, 4))
bad = [enriched[0], enriched[1], (60, 6.0, 5.0, 0, 0), (565, 21.5, 18.25, 0, 0), (90, 5.0, 0.0, 0, 0), (735, 5.0, 0.0, 0, 0)]
run("F", bad, (2, 2, 2, 2, 3, 4))
```

Run with `uv run python -I <file>` from `server/` (NumPy is already a dependency).

## Independent check of the load-bearing claims (2026-12-01)

A separate helper (Claude Sonnet, not the provider that did the research) fetched the source of fifteen claims the plan leans on and compared the page with the claim. Its marks: supported, partly, not supported, could not check.

| Claim | Result |
|---|---|
| arXiv announcement schedule | **Corrected.** The page's table: Monday 14:00 to Tuesday 14:00 Eastern is announced Tuesday 20:00, likewise Wednesday and Thursday; Thursday 14:00 to Friday 14:00 is announced Sunday 20:00; Friday 14:00 to Monday 14:00 is announced Monday 20:00. The plan's `batch_window` follows this |
| arXiv API: a version by `id` + `vN`; a 3-second delay | Supported ("appending `vn` to the id"; "incorporate a 3 second delay in your code"). That a bare id returns the latest version was paraphrased by the fetch, not quoted |
| Setwise paper's figures (pointwise .644/.632 at 100 calls; setwise heap .706/.688 at about 130; pairwise heap .708/.699 at about 240) | Supported (its Table 2) |
| Recall intervals paper (arXiv 1202.2880) | Partly: it is about recall confidence intervals from a random sample, not a stratified one. The stratified estimator in section B is standard survey sampling, and the plan's own simulation is what its numbers rest on |
| Batching hurts accuracy; position matters; voting recovers | Supported for GPT-4, not for GPT-3.5 (figures corrected in section A) |
| Agreement between samples as a confidence signal | **Not supported as first written** for open models (corrected in section A) |
| Sampled ranking metrics can reorder systems | Supported ("do not persist relative statements ... not even in expectation") |
| Ollama returns token log probabilities | Supported by the documentation (`logprobs`, `top_logprobs`). Still untested on this PC |
| Hacker News search by date with `created_at_i` and `points` | The documentation page could not be read; one live request with both filters worked and returned `points` and `created_at_i`. No rate limit was confirmed |
| GitHub stargazer timestamps | Partly: the media type "includes a timestamp of when the star was created"; the field name was not on the page |
| Adaptive reuse of a holdout overfits | Supported |
| A conjunction of tests needs no multiplicity correction | **Could not be checked**: no citable page was fetched. The plan's gate test does not depend on it for its level per baseline; it matters only for not applying Holm |
| `bge-small-en-v1.5` | Released 2023 (the card's news entry of 12 September 2023 for the v1.5 models); its training data is not stated |
| Hypergeometric stopping rule paper | Supported from a search result; the publisher's page was not read |
| Vote share against token probabilities; fusion against its components | Supported, with the corrections in section A |

Gemma 4 12B's cutoff (January 2025) and Qwen 3.5 9B's missing cutoff were checked the same way earlier the same day.

## Not verified

- Every figure in sections A to C comes from other tasks, models and data. None says how well any method ranks this project's items.
- Ollama token log probabilities with Gemma 4 12B on this PC.
- That Hacker News points stop changing within 30 days.
- Qwen 3.5 9B's training cutoff.
- That a second reader concentrates the screen's misses (row D of the simulation shows what happens if it does not).
- The assumed prevalence of 3% and the spread of relevant items over the strata. The simulation shows the method's precision, not this project's numbers.
- How many real low-attention positives from 2018–2024 can be found. The plan sets a target and a rule for a shortfall.
- The `[snippet]` sources above were not read in full by anyone.
