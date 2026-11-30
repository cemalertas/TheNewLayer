"""Turn benchmark run files into comparison tables (single models and two-model designs).

Usage:  uv run python bench/analyse.py var/bench/*_s1.json
Prints Markdown. Reads only; changes nothing.
"""

from __future__ import annotations

import glob
import json
import sys
from pathlib import Path
from typing import Any

from tnl.bench_screen import RETAINED, ItemOutcome, cascade, score, wilson

SET = Path(__file__).parent / "screen_v0.json"

SHORT = {
    "lfm3:1.7b-q8_0": "LFM3-1.7B",
    "qwen3.5:9b-q4_K_M": "Qwen3.5-9B",
    "gemma4:12b-it-q4_K_M": "Gemma4-12B",
    "granite4.2:8b": "Granite4.2-8B",
    "ministral-3:8b-instruct-2512-q4_K_M": "Ministral3-8B",
    "hf.co/nvidia/NVIDIA-Nemotron-3-Nano-4B-GGUF:Q4_K_M": "Nemotron3-Nano-4B",
    "hf.co/openbmb/MiniCPM5-2B-GGUF:Q8_0": "MiniCPM5-2B",
    "hf.co/ggml-org/gpt-oss-20b-GGUF:MXFP4": "gpt-oss-20b",
    "hf.co/LiquidAI/LFM2.5-24B-A2B-GGUF:QAD-Q4_0": "LFM2.5-24B",
}
TINY = {"LFM3-1.7B", "Nemotron3-Nano-4B", "MiniCPM5-2B"}


def pct(value: float | None) -> str:
    return "–" if value is None else f"{100 * value:.0f}%"


def load(paths: list[str]) -> dict[str, dict[str, Any]]:
    runs: dict[str, dict[str, Any]] = {}
    for path in sorted(paths):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        name = SHORT.get(data["config"]["model"], data["config"]["model"])
        data["_outcomes"] = {k: ItemOutcome(**v) for k, v in data["outcomes"].items()}
        runs[name] = data  # a later file for the same model replaces an earlier one
    return runs


def subset_recall(
    items: list[dict[str, Any]], outcomes: dict[str, ItemOutcome], **where: Any
) -> str:
    group = [
        i for i in items if i.get("label") == "pos" and all(i.get(k) == v for k, v in where.items())
    ]
    kept = sum((o := outcomes.get(i["id"])) is not None and o.verdict in RETAINED for i in group)
    return f"{kept}/{len(group)}" if group else "–"


def main(paths: list[str]) -> None:
    items = json.loads(SET.read_text(encoding="utf-8"))
    ids = {i["id"] for i in items}
    runs = {n: r for n, r in load(paths).items() if r["_outcomes"]}
    failed = {n: r.get("error", "") for n, r in load(paths).items() if not r["_outcomes"]}

    print("## Single models\n")
    print(
        "| Model | Recall (80 pos) | 95% CI | Known papers | Constructed | Quiet | No numbers "
        "| Neg passed (50) | Loud neg passed (25) | Recent passed (136) | First-try ids "
        "| Unresolved | Failed calls | s/item | VRAM peak MiB | On GPU |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for name, run in runs.items():
        out = run["_outcomes"]
        s = score(items, out)
        lo, hi = s["recall_ci"]
        loud = [i for i in items if i.get("label") == "neg" and i.get("style") == "hyped"]
        loud_kept = sum(out[i["id"]].verdict in RETAINED for i in loud if i["id"] in out)
        print(
            f"| {name} | {pct(s['recall'])} ({s['pos_retained']}/{s['pos']}) | {pct(lo)}–{pct(hi)} "
            f"| {subset_recall(items, out, subset='real_known')} "
            f"| {subset_recall(items, out, subset='constructed')} "
            f"| {subset_recall(items, out, subset='constructed', style='understated')} "
            f"| {subset_recall(items, out, subset='constructed', has_numeric_delta=False)} "
            f"| {pct(s['neg_pass_rate'])} | {loud_kept}/{len(loud)} | {pct(s['unlabelled_pass_rate'])} "
            f"| {pct(s['first_try_completeness'])} | {s['unresolved']} | {run['failed_calls']} "
            f"| {run['seconds_per_item']} | {run['vram_peak_mib']} | {run['gpu_fraction']} |"
        )
    for name, error in failed.items():
        print(f"\n**{name}: no results.** {error}")

    print("\n## Copy-faithfulness of the extracted comparison\n")
    print(
        "| Model | Comparisons extracted | Word-for-word in the text | With a number not in the text |"
    )
    print("|---|---|---|---|")
    for name, run in runs.items():
        s = score(items, run["_outcomes"])
        d = s["deltas"] or 1
        print(
            f"| {name} | {s['deltas']} | {pct(s['deltas_verbatim'] / d)} "
            f"| {pct(s['deltas_with_invented_number'] / d)} |"
        )

    print("\n## Two-model designs (composed from the single runs, nothing re-run)\n")
    print(
        "Cost is model-seconds per item: first pass on every item plus the reviewer on its share. "
        "Model loading and swapping are not included.\n"
    )
    print(
        "| Design | First pass | Reviewer | Recall (80 pos) | 95% CI | Quiet | Neg passed "
        "| Recent passed | Reviewer share | s/item | vs reviewer alone |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    rows: list[tuple[float, str]] = []
    for first_name, first in runs.items():
        for rev_name, rev in runs.items():
            if first_name == rev_name:
                continue
            f_out, r_out = first["_outcomes"], rev["_outcomes"]
            if set(f_out) != ids or set(r_out) != ids:
                continue
            designs = {
                "rescue (review every not-yes)": cascade(f_out, r_out, review=("maybe", "no")),
                "rescue (review only no)": cascade(f_out, r_out, review=("no",)),
                "filter (review only yes/maybe)": None,
            }
            for label, result in designs.items():
                if first_name not in TINY and label != "filter (review only yes/maybe)":
                    continue  # a rescue cascade only makes sense with a cheap first pass
                if result is None:
                    if first_name not in TINY:
                        continue
                    kept = {
                        i: f_out[i].verdict in RETAINED and r_out[i].verdict in RETAINED
                        for i in ids
                    }
                    reviewed = sum(f_out[i].verdict in RETAINED for i in ids)
                    final = {
                        i: ItemOutcome("yes" if k else "no", None, 1, True) for i, k in kept.items()
                    }
                    share = reviewed / len(ids)
                else:
                    final, share = result.as_outcomes(), result.reviewed_fraction
                s = score(items, final)
                lo, hi = wilson(s["pos_retained"], s["pos"])
                cost = first["seconds_per_item"] + share * rev["seconds_per_item"]
                rel = cost / rev["seconds_per_item"] if rev["seconds_per_item"] else 0
                line = (
                    f"| {label} | {first_name} | {rev_name} | {pct(s['recall'])} "
                    f"({s['pos_retained']}/{s['pos']}) | {pct(lo)}–{pct(hi)} "
                    f"| {subset_recall(items, final, subset='constructed', style='understated')} "
                    f"| {pct(s['neg_pass_rate'])} | {pct(s['unlabelled_pass_rate'])} | {pct(share)} "
                    f"| {cost:.2f} | {rel:.2f}x |"
                )
                rows.append((-(s["recall"] or 0), line))
    for _, line in sorted(rows, key=lambda r: (r[0], r[1])):
        print(line)

    print("\n## Shared misses (positives both models rejected)\n")
    names = list(runs)
    pos_ids = [i["id"] for i in items if i.get("label") == "pos"]
    print("| | " + " | ".join(names) + " |")
    print("|---|" + "---|" * len(names))
    for a in names:
        cells = []
        for b in names:
            missed = [
                i
                for i in pos_ids
                if runs[a]["_outcomes"].get(i, ItemOutcome(None, None, 0, False)).verdict
                not in RETAINED
                and runs[b]["_outcomes"].get(i, ItemOutcome(None, None, 0, False)).verdict
                not in RETAINED
            ]
            cells.append(str(len(missed)))
        print(f"| {a} | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    args = [p for pattern in sys.argv[1:] for p in glob.glob(pattern)] or sys.argv[1:]
    main(args)
