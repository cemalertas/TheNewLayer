# Step 0 — E0: AI backend measurements (PARTIAL)

Status on 2026-11-30: **two of five intended backends measured.** Claude and Codex could not be run, and no suitable local model is installed. This report records what was measured and what blocks the rest. It will be completed, not replaced.

Task: screen 10 real arXiv abstracts from 2026-11-25 (5 categories) with the first screen-all prompt and schema (`server/src/tnl/e0.py`), one result per item. Run with `uv run tnl e0`. Raw output: `server/var/e0/`.

## Measured

| Backend | Model | Batch | Calls | Time | Tokens in | Tokens out | Items returned | Schema-valid |
|---|---|---|---|---|---|---|---|---|
| Ollama (local) | qwen3:0.6b | 1 | 10 | 82.0 s | 6,535 | 3,978 | 10 of 10 | yes |
| Ollama (local) | qwen3:0.6b | 10 | 1 | 4.0 s | 3,529 | 1,439 | **3 of 10** | yes |
| Antigravity | default | 10 | 1 | 113.3 s | 13,982 | 14,511 | 10 of 10 | yes |

Times for the local model include its first load. One run each; no repeats, so these are single observations, not averages.

### What the verdicts show

| Item | Category | qwen3:0.6b (single) | Antigravity |
|---|---|---|---|
| Embedded posture monitoring system | cs.AR | yes | no |
| Differential computing accelerator for LLM inference | cs.AR | yes | yes |
| Spectrum adaptation of autoencoder communications | cs.NI | yes | maybe |
| Sliding-window detection of hidden regimes | math.PR | yes | no |
| "Tokenisation is not in APX" (complexity theory) | cs.CL | yes | no |
| Can image generation help visual reasoning? | cs.LG | yes | no |
| Brightening interlayer excitons | cond-mat.mes-hall | yes | no |
| Measuring a buried Bi2Te3 film | cond-mat.mtrl-sci | yes | maybe |
| DexLink dexterous behaviours | cs.RO | yes | maybe |
| MERLoc robot localization | cs.RO | yes | yes |

- **qwen3:0.6b is not usable as a screen.** It answered "yes" to all ten, including a pure complexity-theory result, and in a batch of ten it returned only three ids. It is the only model installed, so this is a floor, not a verdict on local screening.
- Antigravity gave a spread (2 yes, 3 maybe, 5 no) and returned every id. Nobody has labelled these ten items, so this says nothing yet about whether it is *right*.
- Antigravity spent about 14,000 output tokens (mostly reasoning) and 113 seconds on one 10-item batch, on top of a fixed overhead of roughly 12,500 input tokens per call seen in the capture run. It is too slow and heavy for bulk screening; it stays an on-demand second opinion, as designed.

## Not measured, and why

| Backend | Blocker | What unblocks it |
|---|---|---|
| Claude CLI (`claude -p`) | `Failed to authenticate: OAuth session expired and could not be refreshed` (exit 1) | The owner signs the standalone `claude` CLI in again |
| Codex CLI (`codex exec`) | `You’ve hit your usage limit … try again at 3:38 AM.` | Wait for the reset |
| Local models that could actually screen | Only `qwen3:0.6b` (0.5 GB) is installed | Owner approval to download candidates |

The Claude and Codex adapters are tested against their real *failure* output and against success envelopes built from observed field names. Their real success output has not been seen. Expect a parser fix on first real success.

## Local model candidates for this PC (RTX 5070 Ti, 16 GB)

Sizes are from the Ollama registry today. The list comes from my own knowledge of models that fit 16 GB; newer families may exist that I have not checked.

| Model | Download | Why try it |
|---|---|---|
| qwen3:8b | 5.2 GB | fast; leaves room for long batches |
| gemma3:12b | 8.2 GB | different family, for a two-model union |
| qwen3:14b | 9.3 GB | stronger reasoning, still fits with context |
| gpt-oss:20b | 13.8 GB | largest that might fit; little VRAM left for context, so it may spill to CPU |

## Observations that change the next experiments

- qwen3 models reason before answering by default. That is most of the 8 seconds per item above. E2/E3 must test with reasoning switched off (`think: false`), since a screen needs throughput.
- Batch behaviour differs sharply by model: the tiny model dropped 7 of 10 ids. Every screening call must check that the returned ids equal the ids sent and re-ask for the missing ones; the harness already reports this (`ids_match`).

## Proposed daily budgets

**Not proposed yet.** A budget needs measured cost per call on the backends that will actually carry the work (a real local model, Claude, Codex). Setting numbers from the two measurements above would be guessing.
