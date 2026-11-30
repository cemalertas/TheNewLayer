# Owner labels for recent papers

The first human ground truth for the screening benchmark: 60 of the 136 recent arXiv papers in `../screen_v0.json`, labelled by the owner without seeing what any model decided.

## Start it

From the `server` folder:

```
uv run tnl label
```

A browser tab opens at `http://127.0.0.1:8765/`. Stop with Ctrl+C. Run the same command again to continue; every change is saved the moment it is made. The page is reachable from this computer only.

## What you decide

**Relevant** means: *I would want this on my daily shortlist for a closer look, because it may be a real advance that a product could be built on.* Judge from the title and abstract, as on the day the paper appeared.

Three questions are recorded apart, because the benchmark must measure discovery, not taste:

| Question | Meaning |
|---|---|
| Technical advance | Something newly possible, or much better, with some evidence |
| Product potential | A product or company could be built on it within a few years, by someone |
| Personal interest | You would want to work on it yourself |

The main decision follows the first two. Personal interest is recorded but does not decide it.

- **Uncertain** is a real answer: evidence too thin, or a field you cannot judge.
- **Top pick** marks the few relevant papers you would put in a top-ten list for the day. It gives ranking a ground truth, not only screening.
- Reasons and notes are optional.

Keys: `1` `2` `3` decide, `S` top pick, `T` `P` `I` the three questions, `J`/`K` or arrows to move, `U` next undecided, `N` note, `O` open the paper, `?` criteria.

## Blindness

Before you lock, the page receives the papers and your own labels and nothing else. The models' verdicts, the sampling group of each paper and the extracted claims stay in the program (`public_state` in `src/tnl/labelling.py`; a test checks that none of those fields is sent). The papers are in random order.

**Do not open `recent_v0.sample.json` before you lock.** It holds each paper's sampling group, which tells you how the models treated it.

**Submit and lock** is possible once all 60 have a decision. After it, labels cannot be changed, and the page shows the models' verdicts and the estimates.

## The sample

`recent_v0.sample.json`, made by `../make_label_sample.py` with seed 0. It records the design and, per paper, the group and weight.

Papers were grouped by what the two selected screening models did over three batch orderings each:

| Group | Meaning | In the 136 | Drawn | Each label stands for |
|---|---|---|---|---|
| stable_keep | Gemma kept it every time | 37 | 17 | 2.18 papers |
| unstable | Gemma kept it once or twice | 31 | 15 | 2.07 papers |
| contested_reject | Gemma never kept it, Qwen did at least once | 4 | 4 | 1 paper |
| stable_reject | Neither ever kept it | 64 | 24 | 2.67 papers |

Rejected papers are 28 of the 60, so misses can be estimated, not only precision.

## What the labels can and cannot show

From the weighted labels, for each model's first run: precision (share of kept papers that are relevant), recall, and the number of relevant papers it rejected. Each is given as a range, counting "uncertain" as not relevant and as relevant.

Limits:

- 60 labels. Expect the true values to differ from the estimates by ten points or more.
- One labeller. The labels encode one person's judgement on one day.
- Three days of arXiv in whitelisted categories. Not parts, patents, repositories or filings.
- If no relevant paper turns up among the 24 sampled stable rejects, that still allows up to 6 misses among the 64 (95% bound).

## Files

| File | Tracked | Content |
|---|---|---|
| `recent_v0.sample.json` | yes | The 60 papers with title, abstract, field, date, link, group, weight |
| `recent_v0.labels.json` | yes, once it exists | Your labels: decision, top pick, the three answers, reasons, note, time of last change, lock time, and a fingerprint of the sample they belong to |

The labels file is benchmark data. Commit it when you have locked it.
