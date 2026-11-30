"""Draw the sample of recent papers the owner labels.

Usage:  uv run python bench/make_label_sample.py [--size 60] [--seed 0] [--no-dates]
Writes bench/labels/recent_v0.sample.json. Refuses to run once labels exist, because a
new draw would not match them.

Stratified by how Gemma 4 12B (three batch orderings) and Qwen 3.5 9B (three orderings)
treated each of the 136 recent papers in bench/screen_v0.json. Publication dates come
from the public arXiv API (one request, no key).
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx

from tnl.labelling import (
    LABELS_FILE,
    RESULTS_DIR,
    RETAINED,
    SAMPLE_FILE,
    baseline_runs,
    build_sample,
    stratum,
)

SET = Path(__file__).parent / "screen_v0.json"
ARXIV_API = "https://export.arxiv.org/api/query"


def arxiv_dates(sources: dict[str, str]) -> dict[str, str]:
    """Publication date (YYYY-MM-DD) per item id, from the arXiv API."""
    by_arxiv = {s.split(":", 1)[1]: item_id for item_id, s in sources.items() if ":" in s}
    response = httpx.get(
        ARXIV_API,
        params={"id_list": ",".join(by_arxiv), "max_results": len(by_arxiv)},
        headers={"User-Agent": "tnl/0.1"},
        timeout=60,
    )
    response.raise_for_status()
    dates: dict[str, str] = {}
    for entry in re.findall(r"<entry>(.*?)</entry>", response.text, flags=re.DOTALL):
        found_id = re.search(r"<id>https?://arxiv\.org/abs/([^<]+)</id>", entry)
        published = re.search(r"<published>(\d{4}-\d{2}-\d{2})", entry)
        if found_id and published and found_id.group(1) in by_arxiv:
            dates[by_arxiv[found_id.group(1)]] = published.group(1)
    return dates


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--size", type=int, default=60)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--no-dates", action="store_true")
    args = parser.parse_args()
    if LABELS_FILE.exists():
        raise SystemExit(f"{LABELS_FILE} exists; a new sample would not match those labels")

    recent = [i for i in json.loads(SET.read_text(encoding="utf-8")) if i["subset"] == "recent"]
    first, second = baseline_runs(RESULTS_DIR, "gemma4"), baseline_runs(RESULTS_DIR, "qwen3.5")
    if len(first) != 3 or len(second) != 3:
        raise SystemExit(f"expected 3 runs per model, found {len(first)} and {len(second)}")

    def kept_count(runs: list[dict], item_id: str) -> int:
        return sum((run.get(item_id) or {}).get("verdict") in RETAINED for run in runs)

    kept = {i["id"]: (kept_count(first, i["id"]), kept_count(second, i["id"])) for i in recent}
    dates = {} if args.no_dates else arxiv_dates({i["id"]: i["source"] for i in recent})
    sample = build_sample(recent, kept, size=args.size, seed=args.seed, published=dates)

    groups = Counter(stratum(*kept[i["id"]]) for i in recent)
    drawn = Counter(entry["stratum"] for entry in sample)
    payload = {
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": "bench/screen_v0.json, subset 'recent' (136 arXiv papers)",
        "seed": args.seed,
        "design": {
            "first_model": "gemma4:12b-it-q4_K_M, batch 10, three batch orderings",
            "second_model": "qwen3.5:9b-q4_K_M, batch 10, three batch orderings",
            "groups": {
                "stable_keep": "first model kept the paper in all three orderings",
                "unstable": "first model kept it in one or two orderings",
                "contested_reject": "first model never kept it; the second did at least once",
                "stable_reject": "neither model ever kept it",
            },
            "population": dict(sorted(groups.items())),
            "drawn": dict(sorted(drawn.items())),
            "weight": "papers in the group divided by papers drawn from it",
        },
        "papers": sample,
    }
    SAMPLE_FILE.parent.mkdir(parents=True, exist_ok=True)
    SAMPLE_FILE.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {SAMPLE_FILE}")
    print("population", dict(sorted(groups.items())))
    print("drawn     ", dict(sorted(drawn.items())))
    print("with a date:", sum(bool(entry["published"]) for entry in sample), "of", len(sample))


if __name__ == "__main__":
    main()
