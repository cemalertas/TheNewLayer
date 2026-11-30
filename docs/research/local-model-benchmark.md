# Step 0 — Local model benchmark for the screen-all channel

Date: 2026-11-30. Hardware: RTX 5070 Ti, 16 GB. Runtime: Ollama 0.40.19. Harness: `uv run tnl bench-screen` (`server/src/tnl/bench_screen.py`). Tables: `uv run python bench/analyse.py "var/bench/*_s1.json" "var/bench/*_s2*.json" "var/bench/*_s3*.json"`. Raw run files are in `server/var/bench/` (not committed).

## Answer in short

- **Use Gemma 4 12B as the screen**, in batches of 10, with a schema that requires one answer per id, reasoning off. Across three runs it kept 78 or 79 of 80 positives and all 30 quiet ones, at 0.6 to 0.9 seconds per item.
- **Keep Qwen 3.5 9B as the second reader** from a different model family, for reject audits and second looks. It performs the same within the error of this test.
- **LFM3-1.7B does not work for this task, alone or as a first pass.** It kept 55 to 61 of 80 positives and missed up to half of the quiet ones. Every way of fixing that costs more than running Gemma alone.
- **No two-model design beat Gemma alone by more than one item**, which is inside the noise.
- **The unsolved problem is volume, not recall.** The best screens keep 31% to 40% of random recent arXiv papers. At 5,000 items a day that is about 2,000 kept, against a deep-pass budget of 50. The yes/no verdict cannot be the shortlist. Ranking has to do that work.
- **These results come from an easy, partly artificial test set.** They are enough to drop bad options. They are not enough to say discovery works.

## What was tested

**Task.** Each item is a title and abstract. The model answers yes / maybe / no to "could this be a real technical advance worth a closer look", and extracts one claim (task, metric, the claimed improvement copied word for word, hardware class, evidence type). The prompt is inclusion-biased: "maybe" when unsure. An item counts as kept when the verdict is yes or maybe.

**Test set** (`server/bench/screen_v0.json`, 266 items):

| Part | Items | What it is | Labels |
|---|---|---|---|
| Known papers | 30 | First-version abstracts of papers that later proved important | positive, assigned by me from memory |
| Constructed | 100 | Written by a Sonnet helper to a brief: 50 advances, 50 non-advances | 50 positive, 50 negative |
| Recent | 136 | arXiv papers from 2026-11-25 to 2026-11-27 | none |

Of the 50 constructed positives, 30 are "quiet": understated wording, no hype. 15 state no numbers. Of the 50 negatives, 25 are written loudly.

**Models** (ten, chosen after a search for current models that fit 16 GB):

| Model | Quantisation | Download | Reasoning |
|---|---|---|---|
| LFM3 1.7B | Q8_0 | 1.8 GB | off; also tested on |
| MiniCPM5 2B | Q8_0 | 2.7 GB | off |
| Nemotron 3 Nano 4B | Q4_K_M | 2.8 GB | off |
| Granite 4.2 8B | default | 5.3 GB | off |
| Ministral 3 8B | Q4_K_M | 6.0 GB | none |
| Qwen 3.5 9B | Q4_K_M | 6.6 GB | off |
| Gemma 4 12B | Q4_K_M | 8.0 GB | off |
| gpt-oss 20B | library build | 13 GB | low (cannot be switched off) |
| LFM2.5 24B | Q4_0 | 13 GB | always on |
| gpt-oss 20B, Hugging Face file | MXFP4 | 12 GB | — returned empty answers under Ollama in every mode tried; excluded |

**Runs.** Stage 1: every model once at the baseline (batch 10, per-id schema). Stage 2: batch 1 and 30, list-shaped schema, reasoning on. Stage 3: the baseline again with two other batch orderings, for four models. 31 runs in total, 30 with results. Temperature 0 throughout.

## Results: single models at the baseline

| Model | Recall of 80 | 95% interval | Known (30) | Quiet (30) | Negatives passed (50) | Recent passed (136) | s/item | Peak VRAM |
|---|---|---|---|---|---|---|---|---|
| Gemma 4 12B | 79 | 93–100% | 29 | 30 | 6% | 40% | 0.72 | 11.9 GB |
| LFM2.5 24B | 79 | 93–100% | 29 | 30 | 12% | 39% | 3.97 | 15.8 GB |
| Qwen 3.5 9B | 78 | 91–99% | 28 | 30 | 4% | 36% | 0.91 | 9.5 GB |
| MiniCPM5 2B | 78 | 91–99% | 29 | 30 | 30% | 62% | 0.43 | 5.9 GB |
| Ministral 3 8B | 77 | 90–99% | 27 | 30 | 16% | 49% | 0.85 | 10.7 GB |
| Nemotron 3 Nano 4B | 75 | 86–97% | 29 | 30 | 42% | 70% | 0.53 | 5.9 GB |
| Granite 4.2 8B | 73 | 83–96% | 23 | 30 | 14% | 43% | 0.89 | 10.1 GB |
| gpt-oss 20B | 73 | 83–96% | 24 | 30 | 6% | 22% | 0.61 | 15.2 GB |
| **LFM3 1.7B** | **56** | **59–79%** | 23 | **18** | 12% | 64% | 0.55 | 5.0 GB |

- Peak VRAM is the whole card, including 2 to 4 GB used by the desktop and browser at the time. All models ran fully on the GPU.
- "Recent passed" is not a false-positive rate. Nobody has labelled those 136 papers. It is the volume the screen lets through.
- Timing varies between identical runs: Gemma measured 0.60, 0.72 and 0.86 s/item on three runs.

## How much is noise

Three runs of the same model with the same settings. Only which items share a batch changes.

| Model | Recall per run (of 80) | Recent passed per run | Decisions that agree between two runs |
|---|---|---|---|
| Gemma 4 12B | 79, 79, 78 | 40%, 35%, 40% | 89–93% |
| Qwen 3.5 9B | 78, 77, 79 | 36%, 31%, 38% | 92% |
| MiniCPM5 2B | 78, 78, 78 | 62%, 69%, 67% | 82–83% |
| LFM3 1.7B | 56, 61, 55 | 64%, 53%, 48% | 68–76% |

**About one decision in ten flips when an item is screened next to different neighbours**, even for the best models at temperature 0. Recall totals stay within one or two items, because the flips are mostly on unlabelled and borderline items. Three consequences:

- Any difference of one to three positives between two configurations in this report is not evidence.
- A reject is partly a matter of which batch the item landed in. Re-screening rejects in a fresh batch (the planned audit channel) is a real second chance, not a repeat.
- The trace must record which items shared a batch.

## Batch size and schema

| Model | Batch 1 | Batch 10 | Batch 30 | Batch 10, list schema |
|---|---|---|---|---|
| Gemma 4 12B — recall | 78 | 78–79 | 76 | 79 |
| Gemma 4 12B — s/item | 1.16 | 0.60–0.86 | 0.54 | 0.64 |
| Qwen 3.5 9B — recall | 75 | 77–79 | 77 | 78 |
| Qwen 3.5 9B — s/item | 1.39 | 0.91–1.00 | 0.94 | 0.91 |
| MiniCPM5 2B — recall | 77 | 78 | 76 | 76 |
| LFM3 1.7B — recall | 80 | 55–61 | 50 | 63 |
| LFM3 1.7B — recent passed | 96% | 48–64% | 54% | 62% |

- **Batch 10 is the choice.** One item per call is 1.5 to 2 times slower and no better. Batch 30 is not reliably faster and Gemma's three extra misses at 30 were all known papers.
- **The rule fixed in advance** (E2: the largest batch within 3 points of single-item recall) **is met by batch 30** for Gemma and Qwen. I recommend 10 anyway, for the reason above. That is my judgement beyond the rule.
- **Completeness.** With the per-id schema and reasoning off, every model returned every id on the first call in every run: 0 dropped, 0 unresolved, 0 failed calls. With a list schema, MiniCPM dropped 3% of ids and LFM3 0.4% on the first call; re-asking recovered all of them.
- **LFM3 at batch 1 accepts almost everything** (96% of recent papers, 48% of the negatives). Its 80 of 80 there is not a screen.

## Copied claims

Share of extracted "claimed improvement" strings that appear word for word in the item's own text, and share containing a number that is not in the text.

| Model | Word for word | With a number not in the text |
|---|---|---|
| Gemma 4 12B (6 runs) | 89–94% | 0 of 1,109 claims |
| Qwen 3.5 9B (6 runs) | 77–88% | 0 of 670 claims |
| Granite 4.2 8B | 82% (only 17 extracted) | 0% |
| Nemotron 3 Nano 4B | 78% | 2% |
| LFM2.5 24B | 73% | 2% |
| MiniCPM5 2B (6 runs) | 20–85% | 0–1% |
| gpt-oss 20B | 45% | 1% |
| Ministral 3 8B | 9% | 5% |
| LFM3 1.7B (6 runs) | 3–12% | 4–8% |

A number counts as "not in the text" when that exact number does not appear in the title or abstract. This checks copying, not correctness. A copied string can still be the wrong sentence. Whether the extracted claim is the right one is experiment E5 and needs a person.

## LFM3-1.7B as a first pass

You asked whether LFM3 could screen first, with a stronger model reviewing uncertain results and auditing rejects.

| Design | Recall of 80 | Quiet (30) | Recent passed | Share Gemma still reads | s/item | Against Gemma alone |
|---|---|---|---|---|---|---|
| Gemma alone | 78–79 | 30 | 35–40% | 100% | 0.72 | 1.00× |
| LFM3 alone | 55–61 | 15–21 | 48–64% | 0% | 0.55 | 0.76× |
| LFM3, then Gemma on every "maybe" and "no" | 79 | 30 | 63% | 51% | 0.92 | 1.27× |
| LFM3, then Gemma on every "no" | 79 | 30 | 69% | 44% | 0.87 | 1.21× |
| LFM3 keeps, Gemma must confirm (filter) | 56 | 18 | 35% | 56% | 0.95 | 1.33× |
| LFM3 with reasoning on | 80 | 30 | 52% | 0% | 10.68 | 14.8× |
| LFM3, three orderings, keep if any kept | 73 | — | 82% | 0% | 1.82 | 2.5× |

Every two-model row here and below is composed from the single-model runs: no cascade was actually executed. A reviewer's speed on a selected subset may differ from its speed on the full set, so the cost column is an estimate.

- **It loses on every axis.** LFM3 is not much faster than Gemma per item (0.55 against 0.72), because it writes more output (34,000 tokens against 21,000) and both are bound by the batch, not the model size. A first pass only pays when it is much cheaper than the reviewer. Here it is not.
- **Its misses are the ones that matter.** In the baseline run, 12 of its 24 misses were quiet positives and 7 were known papers. Across three runs it missed 38 different positives at least once, and 7 in all three.
- **It is not selective either.** It passes more recent papers than Gemma while keeping fewer positives.
- **Reasoning on** recovers recall but 22 of 71 calls failed and had to be split, it wrote 446,000 tokens, and it took 47 minutes for 266 items (10.68 s per item by the clock, failed calls included).
- **What was not tested:** other quantisations, a prompt written for LFM3, or fine-tuning. A model this small is cheap to fine-tune once labelled screens exist. That is a possible later experiment, not a reason to use it now.

Other small models as a first pass, with Gemma reviewing every "no":

| First pass | Recall of 80 | Negatives passed | Recent passed | Share Gemma reads | s/item |
|---|---|---|---|---|---|
| Nemotron 3 Nano 4B | 80 | 46% | 74% | 28% | 0.74 |
| MiniCPM5 2B | 79 | 32% | 64% | 33% | 0.67 |

They match Gemma's recall at about the same cost, and nearly double the volume let through. No gain.

## Two readers

Two different models, where the second reads only what the first rejected. An item is kept if either keeps it.

| First, then second | Recall of 80 | Negatives passed | Recent passed | s/item |
|---|---|---|---|---|
| Gemma alone | 78–79 | 6–8% | 35–40% | 0.72 |
| Gemma, then Qwen | 79 | 10% | 46% | 1.16 |
| Gemma, then Ministral | 80 | 18% | 54% | 1.13 |
| Gemma, then gpt-oss | 79 | 12% | 44% | 1.02 |

And the opposite rule, where both models read everything and an item is kept only if both keep it:

| Pair | Recall of 80 | Negatives passed | Recent passed | s/item |
|---|---|---|---|---|
| Gemma and Qwen | 78 | 0% | 30% | 1.63 |
| Gemma and gpt-oss | 73 | 0% | 18% | 1.33 |
| Gemma, three orderings, all must keep | 78 | 2% | 27% | 2.2 |

- A second reader added **at most one positive** here. That is inside the noise, so this test neither supports nor rejects the design's second pass.
- The one item the best models keep missing is the Whisper abstract (A029). Gemma rejected it in all three runs and Qwen in all three. Ministral and LFM2.5 kept it. It reads as a scaling study with no headline claim. This is the kind of miss the design worries about, and the test set has too few like it.
- Requiring agreement cuts the negatives passed to zero and the volume by a quarter, for one lost positive. That is a possible lever for ranking, not for rejecting.

## Against the decision rules fixed in advance

| Rule | Outcome |
|---|---|
| E2: largest batch within 3 points of single-item recall | Met by batch 30. Batch 10 recommended; see above. |
| E3: cheapest configuration with recall ≥ 0.90 at a pass rate ≤ 15% | **Not met by anything tested, all with the inclusion-biased prompt.** The lowest pass rates with recall ≥ 0.90 were 18% (kept only if Gemma and gpt-oss both keep, 73 of 80), 21% (Qwen, one item per call, 75 of 80) and 22% (gpt-oss, 73 of 80). The rule's fallback applies: accept the volume. |
| E3: strict prompt against inclusion-biased prompt | **Not run.** Only the inclusion-biased prompt was tested. |
| E3: 2–3 local models | Run with 9. |

## What this does not show

- **The constructed items were too easy.** Five of nine models kept all 50 constructed positives. They do not separate good screens from each other.
- **The known papers are famous.** Every model has read about them. Recall on them is inflated by memory, and still not perfect.
- **My labels on the known papers are from memory**, and three are debatable as "recognisable on day one" (Whisper, Diffusion Policy, the distillation paper).
- **80 positives.** The interval on 79 of 80 is 93–100%. The top five models cannot be ranked on recall.
- **No labels on recent papers.** So there is no measured precision, and no measured miss rate on real, unknown work. This is the largest gap.
- **One prompt, one quantisation per model, one runtime.**
- **AI components cannot be judged on history at all**, as the design says. This benchmark removes bad options; the 4-week shadow run with your labels is the real test.

## What follows for step 2

1. **Screen-all runs on Gemma 4 12B**, batch 10, per-id schema, reasoning off. Budget: 5,000 items is 50 to 72 minutes.
2. **Qwen 3.5 9B is the second reader**: the daily audit of about 300 rejects takes about 5 minutes; a full second read of Gemma's rejects takes about 36 minutes more.
3. **The verdict is a coarse cut, not the shortlist.** It removes about 60% of items. Getting from about 2,000 kept items a day to 50 is the job of the other channels and of ranking by facets.
4. **Benchmark v1 needs:** real low-attention positives found by date instead of constructed ones; a strict-prompt arm; and a labelled sample of recent papers.
5. **A cheap next measurement that needs you:** label 60 of the 136 recent papers (30 that Gemma kept, 30 it rejected), blind to its verdict. About 30 minutes. It gives the first real estimate of precision and of misses.
6. **Disk.** The downloaded models take about 72 GB. Only Gemma, Qwen and the tiny `qwen3:0.6b` need to stay. Nothing has been deleted.
