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
| Claude CLI, first attempt | Fable 5.2 and Opus 5.5 (asked for Sonnet) | 10 | 1 | 32.8 s | 10,064 | 2,467 | 10 of 10 | yes |
| Claude CLI, safe mode, effort inherited | Sonnet 5.5 | 10 | 1 | 19.5 s | 7,294 | 2,748 | 10 of 10 | yes |
| **Claude CLI, safe mode, low effort** | **Sonnet 5.5** | 10 | 1 | **12.6 s** | 7,299 | 1,779 | 10 of 10 | yes |
| Codex CLI | default | 10 | 1 | 243.7 s | 22,903 | 11,768 | 10 of 10 | yes |

For comparison, the local models in the benchmark screen the same kind of batch in 4 to 10 seconds (0.43 to 0.98 s per item) and returned every id.

### What the verdicts show

| Item | Category | qwen3:0.6b (single) | Antigravity | Codex | Claude (Fable ran) | Claude (Sonnet, safe mode) |
|---|---|---|---|---|---|---|
| Embedded posture monitoring system | cs.AR | yes | no | yes | maybe | maybe |
| Differential computing accelerator for LLM inference | cs.AR | yes | yes | yes | maybe | maybe |
| Spectrum adaptation of autoencoder communications | cs.NI | yes | maybe | maybe | maybe | maybe |
| Sliding-window detection of hidden regimes | math.PR | yes | no | maybe | no | no |
| "Tokenisation is not in APX" (complexity theory) | cs.CL | yes | no | no | no | no |
| Can image generation help visual reasoning? | cs.LG | yes | no | no | no | no |
| Brightening interlayer excitons | cond-mat.mes-hall | yes | no | maybe | no | no |
| Measuring a buried Bi2Te3 film | cond-mat.mtrl-sci | yes | maybe | yes | no | maybe |
| DexLink dexterous behaviours | cs.RO | yes | maybe | yes | maybe | maybe |
| MERLoc robot localization | cs.RO | yes | yes | yes | maybe | yes |

Nobody has labelled these ten items, so the table shows disagreement, not correctness. Antigravity kept 5 of 10, Codex 8 of 10 and Claude 5 of 10 (all five as "maybe"). Antigravity and Codex agree on keep or reject for 7 of the 10.

- **qwen3:0.6b is not usable as a screen.** It said "yes" to all ten and, in a batch of ten, returned only three ids.
- **Antigravity** spent about 14,000 output tokens and 113 seconds on one batch, on top of roughly 12,500 fixed input tokens per call. On-demand second opinion only.
- **Codex** is the slowest: 244 seconds for one batch, with 19,442 fixed input tokens on even a ten-word prompt. It cannot do bulk screening. It can do a small number of second looks a day.

## Claude CLI: wrong model explained and fixed

**What happened.** The first calls passed `--model sonnet`, but Fable 5.2 and Opus 5.5 answered, and one 10-item screen reported a cost of 0.278.

**Cause.** A `claude -p` call loads the owner's user-level customisations like any other session: installed plugins and their hooks, skills, `CLAUDE.md`, and the default model in `~/.claude/settings.json` (here `opus[1m]`). One of the installed plugins routes requests to a model of its own choice. The model flag was therefore overridden, and each call also carried the plugins' context.

**Evidence.** The same trivial call, same flags plus `--safe-mode` (which the CLI describes as starting with CLAUDE.md, skills, installed plugins, hooks and MCP servers disabled, while sign-in and model selection work normally):

| | Models that ran | Input tokens | Reported cost | Time |
|---|---|---|---|---|
| Without `--safe-mode` (capture in `claude_ok.json`) | Opus 5.5 and Fable 5.2 | 4,203 | 0.084 | 9.5 s |
| With `--safe-mode` | Sonnet 5.5 only | 1,547 | 0.0067 | 0.9 s |

I did not isolate which plugin or setting caused it; safe mode removes all of them at once.

**Fix in the adapter** (`server/src/tnl/llm/claude_cli.py`), each with a test, and run for real afterwards:

- `--safe-mode` on every call.
- `--effort low` unless the caller asks for more. Without it the call inherits the effort of the session that started it; that alone cost 55% more output tokens on the 10-item screen (2,748 against 1,779).
- The system prompt goes in a file (`--system-prompt-file`), the call runs in an empty temporary folder, and variables that select API billing are removed from the child's environment.

**Still open.** Whether the cost the CLI reports is charged against a paid balance or only shown. The reported figure is now about 0.006 for a trivial call. Only the owner's usage page can answer this.

## Choosing model and effort to protect the subscription

| Work | Carrier | Why |
|---|---|---|
| Screening every item, reject audits | Local: Gemma 4 12B, Qwen 3.5 9B | No quota. 0.6 to 1.0 s per item |
| Deep pass on the daily shortlist | Claude CLI, **Sonnet, low effort** | 12.6 s and about 9,000 tokens per 10 items measured. Raise effort only for items the first pass could not resolve |
| Second look from another provider, blind labelling | Codex CLI, default model, medium effort | 244 s per 10 items; slow, so small volumes |
| Adversarial critique of a few top opportunities a week | Claude CLI, Opus, high effort | The only place a larger model is worth its cost. Not built yet |
| On-demand second opinion | Antigravity | Not scheduled |

Fable is never requested by scheduled work. Every call states its model and effort explicitly, and results are cached by content hash and prompt version so nothing is paid for twice.

## Codex CLI

A real success was captured (`tests/llm/fixtures/codex_ok.jsonl`); the adapter parsed it without changes. The limit error seen twice earlier today is covered by `codex_limit.jsonl`, including the reset time.

Allowance cost per screening call was not isolated. One separate research task (24 requests) moved the 5-hour window by 4 points on the Plus plan, per Codex's own session log.

## Proposed daily budgets

These are starting caps for step 1, to be replaced by measured allowance use. The governor enforces them and stops on any limit error; it never retries into paid usage.

| Backend | Role | Cap | Basis |
|---|---|---|---|
| Local (Ollama) | Screen-all, audits | No cap; limited by time | 0.6–1.0 s per item measured; 5,000 items is about 1 to 1.4 hours per pass |
| Codex CLI | Second look on disagreements; blind labelling | **50 items a day, in 5 calls**, outside the owner's working hours | 244 s per 10-item call measured; allowance per call not yet measured |
| Claude CLI | Deep pass | **60 items a day in 6 calls, Sonnet at low effort; 0 until the owner confirms how the reported cost is billed** | 12.6 s and about 9,000 tokens per call measured |
| Antigravity | On-demand second opinion | 0 scheduled | 113 s and ~26,000 tokens per call; long reports lost twice |

Consequence for the design: the deep pass (30–60 items a day) fits Claude on Sonnet technically: about one and a half minutes of calls a day. It waits only on the billing answer. If that answer is bad, it falls to Codex at a lower volume, to a larger local model, or to pull mode from an interactive session.

## Observations that changed the next experiments

- Small reasoning models spend most of their time thinking before the answer. The local benchmark therefore runs with reasoning off wherever the model allows it.
- Batch behaviour differs sharply by model. Every screening call checks that the returned ids equal the ids sent and re-asks for missing ones. A schema with one required property per id removed dropped ids for the mid-size models entirely.
