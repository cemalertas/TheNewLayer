# Benchmark records

Raw outputs of the step 0 measurements, kept so the reports can be checked and the runs repeated. Nothing here is read by product code.

| Folder or file | What it holds |
|---|---|
| `screen_v0/*.json` | One file per screening run on `../screen_v0.json` (31 runs: stage 1 `_s1`, stage 2 `_s2`, stage 3 `_s3_seed*`). Each has the configuration, the seed, timings, token counts, peak VRAM, the score and every item's verdict and extracted claim. |
| `screen_v0/stage*-console.txt` | The console log of each stage, in run order. |
| `e0/*.json` | The ten-item backend measurements (Ollama, Antigravity, Codex). |
| `probes/*.json` | The last source-endpoint probe run. |
| `screen_v0_arxiv_source.json` | The arXiv records the 30 known papers and the 136 recent papers were taken from. |
| `models.json` | Every local model as installed on 2026-11-30: name, digest, size, parameter count, quantisation, capabilities, chat template, default parameters, context length. |

## How the runs were made

- Hardware: RTX 5070 Ti (16 GB), Windows 11. Runtime: Ollama 0.40.19.
- Command: `uv run tnl bench-screen --models <name> --batch <n> --schema keyed|array --think off|on|low --seed <n> --tag <tag>`.
- Prompt and schema: `SCREEN_SYSTEM`, `SCREEN_SCHEMA` and `build_screen_prompt` in `src/tnl/e0.py`; the per-id variant `KEYED_SYSTEM` and `keyed_schema` in `src/tnl/bench_screen.py`. They have not changed since the runs (commit `cc8721b` onward).
- Temperature 0, context 16,384 tokens.
- Dataset: `../screen_v0.json` (266 items). `../set_b_constructed.json` is the source of its 100 constructed items and also holds the writer's rationale for each label.

Run files from stages 1 and 2 have no `seed` field; they used seed 0. One run (`lfm3 … _s2_thinkon`) had failed calls whose time was not counted in `seconds_per_item`; `analyse.py` uses its wall time instead.

## Tables

```
uv run python bench/analyse.py "bench/results/screen_v0/*.json"
```

## Models

Kept installed: `gemma4:12b-it-q4_K_M`, `qwen3.5:9b-q4_K_M` (and `qwen3:0.6b`, which predates this project).

Removed on 2026-11-30 after the benchmark: 58.2 GB by the sizes Ollama lists (the model folder shrank by 54.2 GiB on disk). Exact digests are in `models.json`. To repeat a run, pull by the same name:

| Model | Quantisation | Size |
|---|---|---|
| `lfm3:1.7b-q8_0` | Q8_0 | 1.85 GB |
| `hf.co/openbmb/MiniCPM5-2B-GGUF:Q8_0` | Q8_0 | 2.68 GB |
| `hf.co/nvidia/NVIDIA-Nemotron-3-Nano-4B-GGUF:Q4_K_M` | Q4_K_M | 2.84 GB |
| `granite4.2:8b` | Q4_K_M | 5.35 GB |
| `ministral-3:8b-instruct-2512-q4_K_M` | Q4_K_M | 6.02 GB |
| `gpt-oss:20b` | MXFP4 | 13.79 GB |
| `hf.co/ggml-org/gpt-oss-20b-GGUF:MXFP4` | MXFP4 | 12.11 GB |
| `hf.co/LiquidAI/LFM2.5-24B-A2B-GGUF:QAD-Q4_0` | Q4_0 | 13.58 GB |

A tag can be re-pointed by its publisher. If a re-pulled model's digest differs from `models.json`, the run is not a strict repeat.
