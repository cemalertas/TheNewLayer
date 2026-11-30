# Step 0 — E0: AI backend measurements

Status on 2026-11-30: **all four backend types measured at least once.** Local models have their own, much larger report: [local-model-benchmark.md](local-model-benchmark.md).

Task: screen 10 real arXiv abstracts from 2026-11-25 (5 categories) with the first screen-all prompt and schema (`server/src/tnl/e0.py`), one result per item. Run with `uv run tnl e0`. Raw output: `server/var/e0/` and `server/var/e0-claude-raw.json`.

## Measured

One run each. These are single observations, not averages.

| Backend | Model that ran | Batch | Calls | Time | Tokens in | Tokens out | Items returned | Schema-valid |
|---|---|---|---|---|---|---|---|---|
| Ollama (local) | qwen3:0.6b | 1 | 10 | 82.0 s | 6,535 | 3,978 | 10 of 10 | yes |
| Ollama (local) | qwen3:0.6b | 10 | 1 | 4.0 s | 3,529 | 1,439 | **3 of 10** | yes |
| Antigravity | default | 10 | 1 | 113.3 s | 13,982 | 14,511 | 10 of 10 | yes |
| Claude CLI | Fable 5.2 (asked for Sonnet) | 10 | 1 | 32.8 s | 10,064 | 2,467 | 10 of 10 | yes |
| Codex CLI | default | 10 | 1 | 243.7 s | 22,903 | 11,768 | 10 of 10 | yes |

For comparison, the local models in the benchmark screen the same kind of batch in 4 to 10 seconds (0.43 to 0.98 s per item) and returned every id.

### What the verdicts show

| Item | Category | qwen3:0.6b (single) | Antigravity | Codex | Claude (Fable ran) |
|---|---|---|---|---|---|
| Embedded posture monitoring system | cs.AR | yes | no | yes | maybe |
| Differential computing accelerator for LLM inference | cs.AR | yes | yes | yes | maybe |
| Spectrum adaptation of autoencoder communications | cs.NI | yes | maybe | maybe | maybe |
| Sliding-window detection of hidden regimes | math.PR | yes | no | maybe | no |
| "Tokenisation is not in APX" (complexity theory) | cs.CL | yes | no | no | no |
| Can image generation help visual reasoning? | cs.LG | yes | no | no | no |
| Brightening interlayer excitons | cond-mat.mes-hall | yes | no | maybe | no |
| Measuring a buried Bi2Te3 film | cond-mat.mtrl-sci | yes | maybe | yes | no |
| DexLink dexterous behaviours | cs.RO | yes | maybe | yes | maybe |
| MERLoc robot localization | cs.RO | yes | yes | yes | maybe |

Nobody has labelled these ten items, so the table shows disagreement, not correctness. Antigravity kept 5 of 10, Codex 8 of 10 and Claude 5 of 10 (all five as "maybe"). Antigravity and Codex agree on keep or reject for 7 of the 10.

- **qwen3:0.6b is not usable as a screen.** It said "yes" to all ten and, in a batch of ten, returned only three ids.
- **Antigravity** spent about 14,000 output tokens and 113 seconds on one batch, on top of roughly 12,500 fixed input tokens per call. On-demand second opinion only.
- **Codex** is the slowest: 244 seconds for one batch, with 19,442 fixed input tokens on even a ten-word prompt. It cannot do bulk screening. It can do a small number of second looks a day.

## Claude CLI: works, but two things block scheduling it

A real success was captured after sign-in (`tests/llm/fixtures/claude_ok.json`); the adapter parsed it without changes. After the branch review the adapter changed in three ways that have **not** been run against the real Claude CLI since (the same changes to the Codex and Antigravity adapters were re-run with one small real call each and work): the system prompt goes in a file (`--system-prompt-file`, confirmed to exist) instead of on the command line, the call runs in an empty temporary folder, and variables that select API billing (such as `ANTHROPIC_API_KEY`) are removed from the child's environment.

1. **The model flag was not honoured.** The call passed `--model sonnet`. The response's `modelUsage` lists `claude-fable-5-2` (2,491 output tokens) and `claude-opus-5-5` (215 output tokens), and no Sonnet. Why is NOT verified. A likely cause: both test calls were started from inside a Claude desktop session and inherited about twenty of its `CLAUDE_CODE_*` environment variables. A call from a plain terminal has not been made.
2. **The response reports a cost.** `total_cost_usd` was 0.084 for a ten-word prompt and **0.278 for one 10-item screen**. Whether that figure is charged against a credit pool, or only reported for information on a subscription, is NOT verified.

At 0.278 per ten items, 50 second looks a day would report about 1.39 a day. **No Claude call is scheduled until both points are settled.** The owner can settle point 2 by checking the usage page after these two calls.

## Codex CLI

A real success was captured (`tests/llm/fixtures/codex_ok.jsonl`); the adapter parsed it without changes. The limit error seen twice earlier today is covered by `codex_limit.jsonl`, including the reset time.

Allowance cost per screening call was not isolated. One separate research task (24 requests) moved the 5-hour window by 4 points on the Plus plan, per Codex's own session log.

## Proposed daily budgets

These are starting caps for step 1, to be replaced by measured allowance use. The governor enforces them and stops on any limit error; it never retries into paid usage.

| Backend | Role | Cap | Basis |
|---|---|---|---|
| Local (Ollama) | Screen-all, audits | No cap; limited by time | 0.6–1.0 s per item measured; 5,000 items is about 1 to 1.4 hours per pass |
| Codex CLI | Second look on disagreements; blind labelling | **50 items a day, in 5 calls**, outside the owner's working hours | 244 s per 10-item call measured; allowance per call not yet measured |
| Claude CLI | Deep pass | **0 until the model and billing questions are answered** | Reported cost 0.278 per call; wrong model ran |
| Antigravity | On-demand second opinion | 0 scheduled | 113 s and ~26,000 tokens per call; long reports lost twice |

Consequence for the design: the deep pass (30–60 items a day) has no confirmed carrier yet. If Claude stays blocked, it falls to Codex at a lower volume, to a larger local model, or to pull mode from an interactive session.

## Observations that changed the next experiments

- Small reasoning models spend most of their time thinking before the answer. The local benchmark therefore runs with reasoning off wherever the model allows it.
- Batch behaviour differs sharply by model. Every screening call checks that the returned ids equal the ids sent and re-asks for missing ones. A schema with one required property per id removed dropped ids for the mid-size models entirely.
