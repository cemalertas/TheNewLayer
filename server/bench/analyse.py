"""Turn benchmark run files into comparison tables (single models and two-model designs).

Usage:  uv run python bench/analyse.py "var/bench/*_s1.json" "var/bench/*_s2*.json"
Prints Markdown. Reads only; changes nothing.

A run is named by its model plus whatever differs from the baseline configuration
(batch of 10, per-id schema, reasoning off or the model's default, batch ordering 0),
for example "Gemma4-12B b30", "LFM3-1.7B think" or "Qwen3.5-9B seed1".
"""

from __future__ import annotations

import glob
import json
import re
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
    "hf.co/ggml-org/gpt-oss-20b-GGUF:MXFP4": "gpt-oss-20b (HF file)",
    "gpt-oss:20b": "gpt-oss-20b",
    "hf.co/LiquidAI/LFM2.5-24B-A2B-GGUF:QAD-Q4_0": "LFM2.5-24B",
}
TINY = {"LFM3-1.7B", "Nemotron3-Nano-4B", "MiniCPM5-2B"}
# Models tried as the first pass of a rescue design: the small ones, and the two best
# mid-size ones (where the second model is a different reader, not a stronger one).
FIRST_PASS = TINY | {"Gemma4-12B", "Qwen3.5-9B"}
NO_ANSWER = ItemOutcome(None, None, 0, False)


def pct(value: float | None) -> str:
    return "–" if value is None else f"{100 * value:.0f}%"


def variant(config: dict[str, Any], seed: int | None = None) -> str:
    """What differs from the baseline configuration; empty for the baseline itself."""
    parts = []
    if config.get("batch_size", 10) != 10:
        parts.append(f"b{config['batch_size']}")
    if config.get("schema_mode", "keyed") != "keyed":
        parts.append(str(config["schema_mode"]))
    if config.get("think") is True:
        parts.append("think")
    if config.get("num_ctx", 16384) != 16384:
        parts.append(f"ctx{config['num_ctx']}")
    if seed:
        parts.append(f"seed{seed}")
    return " ".join(parts)


def load(paths: list[str]) -> dict[str, dict[str, Any]]:
    runs: dict[str, dict[str, Any]] = {}
    source: dict[str, str] = {}
    for path in sorted(paths):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        model = SHORT.get(data["config"]["model"], data["config"]["model"])
        suffix = variant(data["config"], data.get("seed"))
        data["_model"], data["_variant"] = model, suffix
        data["_outcomes"] = {k: ItemOutcome(**v) for k, v in data["outcomes"].items()}
        if data.get("failed_calls") and data["_outcomes"] and data.get("wall_seconds"):
            # Run files written before failed calls were timed left their time out of
            # seconds_per_item. Wall time is the honest figure for those runs.
            wall = data["wall_seconds"] / len(data["_outcomes"])
            data["seconds_per_item"] = round(max(data["seconds_per_item"], wall), 3)
        name = f"{model} {suffix}".strip()
        if name in runs:
            raise SystemExit(
                f"{source[name]} and {path} have the same configuration ({name}); "
                "pass only one of them"
            )
        runs[name], source[name] = data, path
    return runs


def kept(outcomes: dict[str, ItemOutcome], item_id: str) -> bool:
    return outcomes.get(item_id, NO_ANSWER).verdict in RETAINED


def subset_recall(
    items: list[dict[str, Any]], outcomes: dict[str, ItemOutcome], **where: Any
) -> str:
    group = [
        i for i in items if i.get("label") == "pos" and all(i.get(k) == v for k, v in where.items())
    ]
    return f"{sum(kept(outcomes, i['id']) for i in group)}/{len(group)}" if group else "–"


def single_models(items: list[dict[str, Any]], runs: dict[str, dict[str, Any]]) -> None:
    print("## Single models, baseline configuration\n")
    print(
        "| Model | Recall (80 pos) | 95% CI | Known papers | Constructed | Quiet | No numbers "
        "| Neg passed (50) | Loud neg passed (25) | Recent passed (136) | First-try ids "
        "| Unresolved | Failed calls | s/item | VRAM peak MiB | On GPU |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    loud = [i for i in items if i.get("label") == "neg" and i.get("style") == "hyped"]
    for name, run in runs.items():
        out = run["_outcomes"]
        s = score(items, out)
        lo, hi = s["recall_ci"]
        loud_kept = sum(kept(out, i["id"]) for i in loud)
        print(
            f"| {name} | {pct(s['recall'])} ({s['pos_retained']}/{s['pos']}) | {pct(lo)}–{pct(hi)} "
            f"| {subset_recall(items, out, subset='real_known')} "
            f"| {subset_recall(items, out, subset='constructed')} "
            f"| {subset_recall(items, out, subset='constructed', style='understated')} "
            f"| {subset_recall(items, out, subset='constructed', has_numeric_delta=False)} "
            f"| {pct(s['neg_pass_rate'])} | {loud_kept}/{len(loud)} "
            f"| {pct(s['unlabelled_pass_rate'])} | {pct(s['first_try_completeness'])} "
            f"| {s['unresolved']} | {run['failed_calls']} | {run['seconds_per_item']} "
            f"| {run['vram_peak_mib']} | {run['gpu_fraction']} |"
        )


def sensitivity(
    items: list[dict[str, Any]], runs: dict[str, dict[str, Any]], base: dict[str, dict[str, Any]]
) -> None:
    print("\n## Configuration sensitivity (same model; batch size, schema or reasoning varied)\n")
    print(
        "Agreement is the share of all items given the same keep/reject decision as that "
        "model's baseline run.\n"
    )
    print(
        "| Model | Configuration | Recall (80 pos) | Known papers | Quiet | Neg passed "
        "| Recent passed | Agreement with baseline | First-try ids | Failed calls / calls "
        "| Output tokens | s/item | VRAM peak MiB |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    models = [r["_model"] for r in runs.values()]
    for model in dict.fromkeys(models):
        if models.count(model) < 2:
            continue
        for run in (r for r in runs.values() if r["_model"] == model):
            out = run["_outcomes"]
            s = score(items, out)
            reference = base.get(model)
            if reference is None or not run["_variant"]:
                agreement = "–"
            else:
                ref = reference["_outcomes"]
                same = sum(kept(out, i["id"]) == kept(ref, i["id"]) for i in items)
                agreement = pct(same / len(items))
            print(
                f"| {model} | {run['_variant'] or 'baseline (b10, per-id)'} "
                f"| {s['pos_retained']}/{s['pos']} "
                f"| {subset_recall(items, out, subset='real_known')} "
                f"| {subset_recall(items, out, subset='constructed', style='understated')} "
                f"| {pct(s['neg_pass_rate'])} | {pct(s['unlabelled_pass_rate'])} | {agreement} "
                f"| {pct(s['first_try_completeness'])} | {run['failed_calls']} / {run['calls']} "
                f"| {run['output_tokens']} | {run['seconds_per_item']} | {run['vram_peak_mib']} |"
            )


def repeats(items: list[dict[str, Any]], runs: dict[str, dict[str, Any]]) -> None:
    """Same model and configuration, different batch orderings: the run-to-run noise."""
    print("\n## Repeat runs (baseline configuration, different batch orderings)\n")
    print(
        "Union keeps an item if any ordering kept it; unanimous keeps it only if all did. "
        "Each costs all the runs together.\n"
    )
    print(
        "| Model | Recall per ordering | Recent passed per ordering | Pairwise agreement "
        "| Union: recall | Union: neg passed | Union: recent passed "
        "| Unanimous: recall | Unanimous: neg passed | Unanimous: recent passed |"
    )
    print("|---|---|---|---|---|---|---|---|---|---|")
    ids = [i["id"] for i in items]
    for model in dict.fromkeys(r["_model"] for r in runs.values()):
        same = [
            r["_outcomes"]
            for r in runs.values()
            if r["_model"] == model and re.fullmatch(r"(seed\d+)?", r["_variant"])
        ]
        if len(same) < 2:
            continue
        scores = [score(items, out) for out in same]
        pairs = [
            sum(kept(a, i) == kept(b, i) for i in ids) / len(ids)
            for n, a in enumerate(same)
            for b in same[n + 1 :]
        ]
        combined = {
            name: score(
                items,
                {
                    i: ItemOutcome("yes" if rule(kept(o, i) for o in same) else "no", None, 1, True)
                    for i in ids
                },
            )
            for name, rule in (("union", any), ("unanimous", all))
        }
        cells = [
            f"{c['pos_retained']}/{c['pos']} | {pct(c['neg_pass_rate'])} "
            f"| {pct(c['unlabelled_pass_rate'])}"
            for c in combined.values()
        ]
        print(
            f"| {model} | {', '.join(str(s['pos_retained']) for s in scores)} "
            f"| {', '.join(pct(s['unlabelled_pass_rate']) for s in scores)} "
            f"| {pct(min(pairs))}–{pct(max(pairs))} | {cells[0]} | {cells[1]} |"
        )


def faithfulness(items: list[dict[str, Any]], runs: dict[str, dict[str, Any]]) -> None:
    print("\n## Copy-faithfulness of the extracted comparison\n")
    print(
        "| Run | Comparisons extracted | Word-for-word in the text "
        "| With a number not in the text |"
    )
    print("|---|---|---|---|")
    for name, run in runs.items():
        s = score(items, run["_outcomes"])
        d = s["deltas"]
        print(
            f"| {name} | {d} | {pct(s['deltas_verbatim'] / d if d else None)} "
            f"| {pct(s['deltas_with_invented_number'] / d if d else None)} |"
        )


def two_model_designs(items: list[dict[str, Any]], runs: dict[str, dict[str, Any]]) -> None:
    ids = {i["id"] for i in items}
    print("\n## Two-model designs (composed from the baseline runs, nothing re-run)\n")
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
            f_out, r_out = first["_outcomes"], rev["_outcomes"]
            if first_name == rev_name or set(f_out) != ids or set(r_out) != ids:
                continue
            designs: dict[str, tuple[dict[str, ItemOutcome], float]] = {}
            if first_name in FIRST_PASS:
                for label, review in (
                    ("rescue (review every not-yes)", ("maybe", "no")),
                    ("rescue (review only no)", ("no",)),
                ):
                    result = cascade(f_out, r_out, review=review)
                    designs[label] = (result.as_outcomes(), result.reviewed_fraction)
            if first_name in TINY:  # a filter only pays when the first pass is cheap
                both = {i: kept(f_out, i) and kept(r_out, i) for i in ids}
                designs["filter (review only yes/maybe)"] = (
                    {i: ItemOutcome("yes" if k else "no", None, 1, True) for i, k in both.items()},
                    sum(kept(f_out, i) for i in ids) / len(ids),
                )
            for label, (final, share) in designs.items():
                s = score(items, final)
                lo, hi = wilson(s["pos_retained"], s["pos"])
                cost = first["seconds_per_item"] + share * rev["seconds_per_item"]
                rel = cost / rev["seconds_per_item"] if rev["seconds_per_item"] else 0
                line = (
                    f"| {label} | {first_name} | {rev_name} | {pct(s['recall'])} "
                    f"({s['pos_retained']}/{s['pos']}) | {pct(lo)}–{pct(hi)} "
                    f"| {subset_recall(items, final, subset='constructed', style='understated')} "
                    f"| {pct(s['neg_pass_rate'])} | {pct(s['unlabelled_pass_rate'])} "
                    f"| {pct(share)} | {cost:.2f} | {rel:.2f}x |"
                )
                rows.append((-(s["recall"] or 0), line))
    for _, line in sorted(rows, key=lambda r: (r[0], r[1])):
        print(line)


def two_full_passes(items: list[dict[str, Any]], runs: dict[str, dict[str, Any]]) -> None:
    """Two different models each screen every item; no model sees the other's answer."""
    ids = [i["id"] for i in items]
    names = [n for n in runs if n not in TINY]
    print("\n## Two full passes by different models (baseline runs)\n")
    print("Cost is the two models' seconds per item added together.\n")
    print(
        "| Models | Rule | Recall (80 pos) | Known papers | Neg passed | Recent passed "
        "| Agreement | s/item |"
    )
    print("|---|---|---|---|---|---|---|---|")
    for n, a in enumerate(names):
        for b in names[n + 1 :]:
            out_a, out_b = runs[a]["_outcomes"], runs[b]["_outcomes"]
            agree = sum(kept(out_a, i) == kept(out_b, i) for i in ids) / len(ids)
            cost = runs[a]["seconds_per_item"] + runs[b]["seconds_per_item"]
            for label, rule in (("either keeps", any), ("both keep", all)):
                final = {
                    i: ItemOutcome(
                        "yes" if rule((kept(out_a, i), kept(out_b, i))) else "no", None, 1, True
                    )
                    for i in ids
                }
                s = score(items, final)
                print(
                    f"| {a} + {b} | {label} | {s['pos_retained']}/{s['pos']} "
                    f"| {subset_recall(items, final, subset='real_known')} "
                    f"| {pct(s['neg_pass_rate'])} | {pct(s['unlabelled_pass_rate'])} "
                    f"| {pct(agree)} | {cost:.2f} |"
                )


def misses(items: list[dict[str, Any]], runs: dict[str, dict[str, Any]]) -> None:
    pos_ids = [i["id"] for i in items if i.get("label") == "pos"]
    names = list(runs)

    print("\n## Missed positives\n")
    print("| Run | Missed | Ids |")
    print("|---|---|---|")
    for name in names:
        missed = [i for i in pos_ids if not kept(runs[name]["_outcomes"], i)]
        shown = ", ".join(missed[:12]) + (" …" if len(missed) > 12 else "")
        print(f"| {name} | {len(missed)} | {shown} |")

    print("\n## Shared misses (positives both models rejected)\n")
    print("| | " + " | ".join(names) + " |")
    print("|---|" + "---|" * len(names))
    for a in names:
        cells = [
            str(
                sum(
                    not kept(runs[a]["_outcomes"], i) and not kept(runs[b]["_outcomes"], i)
                    for i in pos_ids
                )
            )
            for b in names
        ]
        print(f"| {a} | " + " | ".join(cells) + " |")


def main(paths: list[str]) -> None:
    items = json.loads(SET.read_text(encoding="utf-8"))
    loaded = load(paths)
    runs = {n: r for n, r in loaded.items() if any(o.verdict for o in r["_outcomes"].values())}
    base = {r["_model"]: r for r in runs.values() if not r["_variant"]}
    baseline = {r["_model"]: r for r in base.values()}

    single_models(items, baseline)
    for name, run in loaded.items():
        if name not in runs:
            print(f"\n**{name}: no results.** {run.get('error', '')}")
    sensitivity(items, runs, base)
    repeats(items, runs)
    faithfulness(items, runs)
    two_model_designs(items, baseline)
    two_full_passes(items, baseline)
    misses(items, baseline)


if __name__ == "__main__":
    args = [p for pattern in sys.argv[1:] for p in glob.glob(pattern)] or sys.argv[1:]
    main(args)
