"""Owner labels for a sample of recent papers, collected blind to the models' verdicts.

``tnl label`` serves one local page. Labels are saved to a JSON file on every change.
Nothing about the models (verdict, group, extracted claim) is sent to the page until the
owner locks the labels; after that the labels cannot be changed.

The sample is stratified by how the screening models treated each paper, so that both
precision (of what they kept) and misses (among what they rejected) can be estimated.
Each sampled paper carries a weight: the number of papers in the full set it stands for.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import sys
import threading
import webbrowser
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from tnl import cli

DECISIONS = ("relevant", "not_relevant", "uncertain")
FACETS = ("technical_advance", "product_potential", "personal_interest")
FACET_VALUES = ("yes", "no", "unsure")
REASONS = (
    "incremental",
    "theory_only",
    "survey_or_benchmark",
    "weak_evidence",
    "not_a_technology",
    "cannot_judge",
    "other",
)
RETAINED = ("yes", "maybe")
NOTE_LIMIT = 4000

# ── sample ─────────────────────────────────────────────────────────────────────


def stratum(first_kept: int, second_kept: int, runs: int = 3) -> str:
    """Group a paper by how often the first model kept it over ``runs`` orderings, and,
    where it never did, by whether the second model ever kept it."""
    if first_kept >= runs:
        return "stable_keep"
    if first_kept > 0:
        return "unstable"
    return "contested_reject" if second_kept > 0 else "stable_reject"


def allocate(sizes: dict[str, int], size: int, floor: int = 10) -> dict[str, int]:
    """How many papers to draw from each group. Small groups are taken whole; every
    group gets up to ``floor``; the rest is shared in proportion to what is left."""
    groups = [g for g, n in sizes.items() if n > 0]
    while floor > 0 and sum(min(sizes[g], floor) for g in groups) > size:
        floor -= 1
    take = {g: min(sizes[g], floor) for g in groups}
    left = size - sum(take.values())
    spare = {g: sizes[g] - take[g] for g in groups}
    total_spare = sum(spare.values())
    if left > 0 and total_spare > 0:
        left = min(left, total_spare)
        shares = {g: left * spare[g] / total_spare for g in groups}
        for g in groups:
            take[g] += math.floor(shares[g])
        remaining = left - sum(math.floor(s) for s in shares.values())
        by_remainder = sorted(groups, key=lambda g: shares[g] - math.floor(shares[g]), reverse=True)
        for g in by_remainder[:remaining]:
            take[g] += 1
    return {g: take.get(g, 0) for g in sizes}


def build_sample(
    items: list[dict[str, Any]],
    kept: dict[str, tuple[int, int]],
    size: int = 60,
    seed: int = 0,
    published: dict[str, str] | None = None,
    runs: int = 3,
) -> list[dict[str, Any]]:
    """Draw a stratified random sample. ``kept[id]`` is how many of ``runs`` orderings
    the first and the second model kept that paper. The result is in random order."""
    rng = random.Random(seed)
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in sorted(items, key=lambda i: str(i["id"])):
        first, second = kept[str(item["id"])]
        groups.setdefault(stratum(first, second, runs), []).append(item)
    take = allocate({g: len(members) for g, members in groups.items()}, size)

    sample: list[dict[str, Any]] = []
    for group in sorted(groups):
        members = groups[group]
        for item in rng.sample(members, take[group]):
            source = str(item.get("source", ""))
            arxiv_id = source.split(":", 1)[1] if source.lower().startswith("arxiv:") else ""
            sample.append(
                {
                    "id": str(item["id"]),
                    "title": item["title"],
                    "abstract": item["abstract"],
                    "discipline": item.get("discipline"),
                    "source": source,
                    "url": f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else None,
                    "published": (published or {}).get(str(item["id"])),
                    "stratum": group,
                    "weight": len(members) / take[group],
                }
            )
    rng.shuffle(sample)
    return sample


# ── labels ─────────────────────────────────────────────────────────────────────


class LockedError(PermissionError):
    """The labels have been locked and can no longer be changed."""


def sample_key(ids: list[str]) -> str:
    """A short fingerprint of a sample, so a labels file cannot be mixed up with another."""
    return hashlib.sha256("\n".join(sorted(ids)).encode("utf-8")).hexdigest()[:16]


class LabelStore:
    """Labels in one JSON file, rewritten whole on every change.

    One change at a time: the page can send several saves at once. A change reaches
    memory only after it is safely in the file, so the two can never disagree.
    """

    def __init__(self, path: Path, ids: list[str]) -> None:
        self.path = path
        self.ids = list(ids)
        self.sample = sample_key(self.ids)
        self.labels: dict[str, dict[str, Any]] = {}
        self.locked_at: str | None = None
        self._mutex = threading.RLock()
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            labels = saved.get("labels", {})
            known = set(self.ids)
            if saved.get("sample") not in (None, self.sample) or any(
                k not in known for k in labels
            ):
                raise ValueError(
                    f"{path} holds labels for another sample; name a different labels file"
                )
            self.labels = dict(labels)
            self.locked_at = saved.get("locked_at")

    @property
    def locked(self) -> bool:
        return self.locked_at is not None

    def set(
        self,
        item_id: str,
        decision: str | None = None,
        top_pick: bool | None = None,
        facets: dict[str, str | None] | None = None,
        reasons: list[str] | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Change the label of one paper. Only the fields given are changed."""
        with self._mutex:
            if self.locked:
                raise LockedError("the labels are locked and can no longer be changed")
            if item_id not in self.ids:
                raise KeyError(item_id)
            label = dict(
                self.labels.get(item_id)
                or {"decision": None, "top_pick": False, "facets": {}, "reasons": [], "note": ""}
            )
            if decision is not None:
                if decision not in DECISIONS:
                    raise ValueError(
                        f"unknown decision {decision!r}; use one of {', '.join(DECISIONS)}"
                    )
                label["decision"] = decision
            if top_pick is not None:
                if not isinstance(top_pick, bool):
                    raise ValueError("top_pick must be true or false")
                label["top_pick"] = top_pick
            if facets is not None:
                if not isinstance(facets, dict):
                    raise ValueError("facets must be an object")
                for name, value in facets.items():
                    if name not in FACETS or (value is not None and value not in FACET_VALUES):
                        raise ValueError(f"unknown facet value {name}={value!r}")
                label["facets"] = {k: v for k, v in {**label["facets"], **facets}.items() if v}
            if reasons is not None:
                if not isinstance(reasons, list):
                    raise ValueError("reasons must be a list")
                unknown = [r for r in reasons if r not in REASONS]
                if unknown:
                    raise ValueError(f"unknown reason {unknown[0]!r}")
                label["reasons"] = [r for r in REASONS if r in reasons]
            if note is not None:
                if not isinstance(note, str) or len(note) > NOTE_LIMIT:
                    raise ValueError(f"a note can be at most {NOTE_LIMIT} characters of text")
                label["note"] = note
            label["updated_at"] = datetime.now(UTC).isoformat(timespec="seconds")
            self._save({**self.labels, item_id: label}, self.locked_at)
            self.labels[item_id] = label
            return label

    def undecided(self) -> list[str]:
        return [i for i in self.ids if not (self.labels.get(i) or {}).get("decision")]

    def lock(self) -> None:
        """Freeze the labels. Every paper must have a decision first."""
        with self._mutex:
            missing = len(self.undecided())
            if missing:
                raise ValueError(
                    f"{missing} paper{'s' if missing != 1 else ''} still without a decision"
                )
            if not self.locked:
                moment = datetime.now(UTC).isoformat(timespec="seconds")
                self._save(self.labels, moment)
                self.locked_at = moment

    def _save(self, labels: dict[str, dict[str, Any]], locked_at: str | None) -> None:
        payload = {"version": 1, "sample": self.sample, "locked_at": locked_at, "labels": labels}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        # ASCII-only JSON: any text a browser can send is written, whatever it contains.
        temporary.write_text(json.dumps(payload, indent=1, ensure_ascii=True), encoding="utf-8")
        os.replace(temporary, self.path)  # the old file stays whole if the write is interrupted


# ── estimates ──────────────────────────────────────────────────────────────────


def _ratio(part: float, whole: float) -> float | None:
    return part / whole if whole else None


def estimate(
    sample: list[dict[str, Any]],
    labels: dict[str, dict[str, Any]],
    kept: dict[str, bool],
    count_uncertain: bool = False,
) -> dict[str, Any]:
    """Estimates for the full set from the weighted sample, for one model run.

    ``kept[id]`` says whether that run kept the paper. Each label counts for ``weight``
    papers. With ``count_uncertain`` the "uncertain" labels count as relevant; the two
    variants bracket the answer.
    """
    wanted = ("relevant", "uncertain") if count_uncertain else ("relevant",)
    population = relevant = kept_total = relevant_kept = 0.0
    labelled = 0
    for entry in sample:
        label = labels.get(entry["id"]) or {}
        if not label.get("decision"):
            continue
        labelled += 1
        weight = float(entry["weight"])
        is_relevant = label["decision"] in wanted
        is_kept = bool(kept.get(entry["id"]))
        population += weight
        relevant += weight * is_relevant
        kept_total += weight * is_kept
        relevant_kept += weight * (is_relevant and is_kept)
    result: dict[str, Any] = {
        "population": round(population),
        "labelled": labelled,
        "relevant_in_population": relevant,
        "kept_in_population": kept_total,
        "precision": _ratio(relevant_kept, kept_total),
        "missed_in_population": relevant - relevant_kept,
        "miss_rate_among_rejected": _ratio(relevant - relevant_kept, population - kept_total),
        "recall": _ratio(relevant_kept, relevant),
    }
    if not count_uncertain:
        result["if_uncertain_is_relevant"] = estimate(sample, labels, kept, count_uncertain=True)
    return result


# ── what the page is told ──────────────────────────────────────────────────────

_ALWAYS = ("id", "title", "abstract", "discipline", "published", "url")
_AFTER_LOCK = ("stratum", "weight")


def public_state(
    sample: list[dict[str, Any]], store: LabelStore, reveal: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    """Everything the page may see. Before the lock: the papers and the owner's own labels,
    nothing else. After it: also each paper's group, the models' verdicts and the estimates."""
    papers = []
    for entry in sample:
        paper = {key: entry.get(key) for key in _ALWAYS}
        if store.locked:
            paper.update({key: entry.get(key) for key in _AFTER_LOCK})
            paper.update(reveal.get(entry["id"], {}))
        papers.append(paper)
    state: dict[str, Any] = {
        "locked": store.locked,
        "locked_at": store.locked_at,
        "papers": papers,
        "labels": store.labels,
    }
    if store.locked:
        names = sorted({name for r in reveal.values() for name in r.get("models", {})})
        state["estimates"] = {
            name: estimate(
                sample,
                store.labels,
                {i: bool((r.get("models", {}).get(name) or [False])[0]) for i, r in reveal.items()},
            )
            for name in names
        }
    return state


# ── local server ───────────────────────────────────────────────────────────────

_PAGE = Path(__file__).parent / "data" / "label.html"


def make_server(
    sample: list[dict[str, Any]],
    store: LabelStore,
    reveal: dict[str, dict[str, Any]],
    port: int = 8765,
) -> ThreadingHTTPServer:
    """A server for the labelling page, reachable from this computer only."""

    bound_port: list[int] = []  # filled in once the server has its port

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - base signature
            return

        def _send(self, status: int, body: Any, kind: str = "application/json") -> None:
            raw = (
                body.encode("utf-8") if isinstance(body, str) else json.dumps(body).encode("utf-8")
            )
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _foreign(self) -> bool:
            """True, and answered with 403, when the request was not addressed to this
            computer by name: a page on another site must not read or change labels."""
            hosts = {f"{name}:{bound_port[0]}" for name in ("127.0.0.1", "localhost")}
            origin = self.headers.get("Origin")
            allowed = self.headers.get("Host") in hosts and (
                origin is None or origin in {f"http://{host}" for host in hosts}
            )
            if not allowed:
                self._send(HTTPStatus.FORBIDDEN, {"error": "request from another site refused"})
            return not allowed

        def do_GET(self) -> None:  # noqa: N802 - name fixed by http.server
            if self._foreign():
                return
            if self.path == "/":
                self._send(HTTPStatus.OK, _PAGE.read_text(encoding="utf-8"), "text/html")
            elif self.path == "/api/state":
                self._send(HTTPStatus.OK, public_state(sample, store, reveal))
            else:
                self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802 - name fixed by http.server
            if self._foreign():
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("the request body must be a JSON object")
            except ValueError as error:
                self._send(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                return

            if self.path == "/api/label":
                try:
                    label = store.set(
                        str(body.get("id", "")),
                        decision=body.get("decision"),
                        top_pick=body.get("top_pick"),
                        facets=body.get("facets"),
                        reasons=body.get("reasons"),
                        note=body.get("note"),
                    )
                except LockedError as error:
                    self._send(HTTPStatus.LOCKED, {"error": str(error)})
                except KeyError as error:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": f"unknown paper {error}"})
                except (ValueError, AttributeError, TypeError) as error:
                    self._send(HTTPStatus.BAD_REQUEST, {"error": str(error)})
                except OSError as error:
                    self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"not saved: {error}"})
                else:
                    self._send(HTTPStatus.OK, {"label": label, "undecided": len(store.undecided())})
            elif self.path == "/api/lock":
                try:
                    store.lock()
                except ValueError as error:
                    self._send(HTTPStatus.CONFLICT, {"error": str(error)})
                except OSError as error:
                    self._send(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"not saved: {error}"})
                else:
                    self._send(HTTPStatus.OK, public_state(sample, store, reveal))
            else:
                self._send(HTTPStatus.NOT_FOUND, {"error": "not found"})

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    bound_port.append(int(server.server_address[1]))
    return server


# ── reading the benchmark runs ─────────────────────────────────────────────────

MODELS = {"Gemma 4 12B": "gemma4", "Qwen 3.5 9B": "qwen3.5"}


def baseline_runs(results_dir: Path, marker: str) -> list[dict[str, Any]]:
    """The baseline run of a model and its repeats with other batch orderings, in order."""
    runs = []
    for path in sorted(results_dir.glob("*.json")):
        if marker not in path.name:
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        config = data.get("config", {})
        plain = (
            config.get("batch_size") == 10
            and config.get("schema_mode") == "keyed"
            and config.get("think") is not True
        )
        if plain and data.get("outcomes"):
            runs.append((data.get("seed") or 0, data["outcomes"]))
    return [outcomes for _, outcomes in sorted(runs, key=lambda run: run[0])]


def load_reveal(results_dir: Path, ids: list[str]) -> dict[str, dict[str, Any]]:
    """Per paper: whether each model kept it in each run, its raw verdicts, and the
    claim the first model extracted. Shown to the owner only after the lock."""
    runs = {name: baseline_runs(results_dir, marker) for name, marker in MODELS.items()}
    reveal: dict[str, dict[str, Any]] = {}
    for item_id in ids:
        verdicts = {
            name: [(run.get(item_id) or {}).get("verdict") for run in model_runs]
            for name, model_runs in runs.items()
        }
        first = next(iter(runs.values()), [])
        reveal[item_id] = {
            "verdicts": verdicts,
            "models": {name: [v in RETAINED for v in vs] for name, vs in verdicts.items()},
            "claimed_delta": (first[0].get(item_id) or {}).get("claimed_delta") if first else None,
        }
    return reveal


# ── command line ───────────────────────────────────────────────────────────────

_BENCH = Path(__file__).resolve().parents[2] / "bench"
SAMPLE_FILE = _BENCH / "labels" / "recent_v0.sample.json"
LABELS_FILE = _BENCH / "labels" / "recent_v0.labels.json"
RESULTS_DIR = _BENCH / "results" / "screen_v0"


def _configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true", help="do not open the browser")
    parser.add_argument("--sample", type=Path, default=SAMPLE_FILE, help="sample file to label")
    parser.add_argument("--labels", type=Path, default=LABELS_FILE, help="where labels are saved")


def _handle(namespace: argparse.Namespace) -> int:
    if not namespace.sample.exists():
        print(f"tnl label: sample file missing: {namespace.sample}", file=sys.stderr)
        return 2
    sample = json.loads(namespace.sample.read_text(encoding="utf-8"))["papers"]
    ids = [entry["id"] for entry in sample]
    try:
        store = LabelStore(namespace.labels, ids)
    except ValueError as error:
        print(f"tnl label: {error}", file=sys.stderr)
        return 2
    server = make_server(sample, store, load_reveal(RESULTS_DIR, ids), namespace.port)
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    done = len(ids) - len(store.undecided())
    print(f"Labelling page: {url}")
    print(f"{done} of {len(ids)} papers decided. Labels are saved to {namespace.labels}")
    print("Press Ctrl+C to stop. Your labels are kept; run the command again to continue.")
    if not namespace.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        server.server_close()
    return 0


cli.register(
    "label", "label recent papers in the browser, blind to the models", _handle, _configure
)
