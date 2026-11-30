"""The owner labels a sample of recent papers, blind to the models' verdicts."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from tnl.labelling import (
    LabelStore,
    allocate,
    build_sample,
    estimate,
    make_server,
    public_state,
    stratum,
)


def paper(n: int) -> dict[str, Any]:
    return {
        "id": f"C{n:03d}",
        "title": f"Paper {n}",
        "abstract": f"Abstract {n}",
        "discipline": "cs.RO",
        "source": f"arXiv:2611.{n:05d}v1",
        "subset": "recent",
    }


# 40 papers: 10 kept by both models every run, 10 unstable, 4 contested, 16 always rejected.
PAPERS = [paper(n) for n in range(1, 41)]
KEPT = {
    **{f"C{n:03d}": (3, 3) for n in range(1, 11)},
    **{f"C{n:03d}": (1, 2) for n in range(11, 21)},
    **{f"C{n:03d}": (0, 2) for n in range(21, 25)},
    **{f"C{n:03d}": (0, 0) for n in range(25, 41)},
}


# ── strata and sample ──────────────────────────────────────────────────────────


def test_stratum_follows_how_often_the_first_model_kept_the_paper():
    assert stratum(3, 0) == "stable_keep"
    assert stratum(2, 3) == stratum(1, 0) == "unstable"
    assert stratum(0, 1) == "contested_reject"
    assert stratum(0, 0) == "stable_reject"


def test_allocation_takes_small_groups_whole_and_fills_the_rest_in_proportion():
    sizes = {"stable_keep": 37, "unstable": 31, "contested_reject": 4, "stable_reject": 64}
    got = allocate(sizes, 60)
    assert got == {"stable_keep": 17, "unstable": 15, "contested_reject": 4, "stable_reject": 24}
    assert sum(got.values()) == 60 and all(got[k] <= sizes[k] for k in sizes)


def test_sample_weights_add_up_to_the_whole_population():
    sample = build_sample(PAPERS, KEPT, size=24, seed=0)
    assert len(sample) == 24 and len({s["id"] for s in sample}) == 24
    assert sum(s["weight"] for s in sample) == pytest.approx(40)
    assert sum(s["stratum"] == "contested_reject" for s in sample) == 4  # small group, all taken


def test_sample_is_repeatable_and_not_ordered_by_group():
    first = build_sample(PAPERS, KEPT, size=24, seed=3)
    assert first == build_sample(PAPERS, KEPT, size=24, seed=3)
    assert [s["id"] for s in first] != [s["id"] for s in build_sample(PAPERS, KEPT, 24, seed=4)]
    groups = [s["stratum"] for s in first]
    assert groups != sorted(groups) and groups != sorted(groups, reverse=True)


def test_sample_carries_what_the_reader_needs():
    entry = build_sample(PAPERS, KEPT, size=24, seed=0, published={"C001": "2026-11-25"})[0]
    assert entry["url"].startswith("https://arxiv.org/abs/2611.")
    assert {"title", "abstract", "discipline", "published"} <= entry.keys()


# ── label store ────────────────────────────────────────────────────────────────


def test_labels_survive_a_restart(tmp_path: Path):
    store = LabelStore(tmp_path / "labels.json", ["a", "b"])
    store.set("a", decision="relevant", top_pick=True, note="looks real", reasons=[])
    again = LabelStore(tmp_path / "labels.json", ["a", "b"])
    assert again.labels["a"]["decision"] == "relevant" and again.labels["a"]["top_pick"] is True
    assert again.labels["a"]["note"] == "looks real" and again.labels["a"]["updated_at"]


def test_a_decision_can_be_changed_before_locking(tmp_path: Path):
    store = LabelStore(tmp_path / "labels.json", ["a"])
    store.set("a", decision="relevant")
    store.set("a", decision="not_relevant", reasons=["incremental"])
    assert store.labels["a"]["decision"] == "not_relevant"
    assert store.labels["a"]["reasons"] == ["incremental"]


def test_unknown_values_are_refused(tmp_path: Path):
    store = LabelStore(tmp_path / "labels.json", ["a"])
    with pytest.raises(ValueError):
        store.set("a", decision="perhaps")
    with pytest.raises(ValueError):
        store.set("a", decision="relevant", facets={"technical_advance": "definitely"})
    with pytest.raises(KeyError):
        store.set("zzz", decision="relevant")


def test_locking_needs_every_paper_decided_and_then_freezes_the_labels(tmp_path: Path):
    store = LabelStore(tmp_path / "labels.json", ["a", "b"])
    store.set("a", decision="relevant")
    with pytest.raises(ValueError, match="1 paper"):
        store.lock()
    store.set("b", decision="uncertain")
    store.lock()
    assert store.locked and LabelStore(tmp_path / "labels.json", ["a", "b"]).locked
    with pytest.raises(PermissionError):
        store.set("a", decision="not_relevant")


# ── what the browser is told ───────────────────────────────────────────────────

HIDDEN = {"stratum", "weight", "verdicts", "models", "claimed_delta", "estimates", "kept"}


def keys_in(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_in(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_in(v)}
    return set()


def reveal_for(sample: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        s["id"]: {"models": {"gemma": [True, True, False]}, "claimed_delta": "3x"} for s in sample
    }


def test_nothing_about_the_models_reaches_the_page_before_the_lock(tmp_path: Path):
    sample = build_sample(PAPERS, KEPT, size=24, seed=0)
    store = LabelStore(tmp_path / "labels.json", [s["id"] for s in sample])
    state = public_state(sample, store, reveal_for(sample))
    assert not (keys_in(state) & HIDDEN)
    assert len(state["papers"]) == 24 and state["locked"] is False
    assert "Abstract" in state["papers"][0]["abstract"]


def test_after_the_lock_the_page_gets_verdicts_groups_and_estimates(tmp_path: Path):
    sample = build_sample(PAPERS, KEPT, size=24, seed=0)
    store = LabelStore(tmp_path / "labels.json", [s["id"] for s in sample])
    for s in sample:
        store.set(s["id"], decision="relevant" if s["stratum"] == "stable_keep" else "not_relevant")
    store.lock()
    state = public_state(sample, store, reveal_for(sample))
    assert state["locked"] is True and "estimates" in state
    assert {"stratum", "models", "claimed_delta"} <= state["papers"][0].keys()


# ── estimates ──────────────────────────────────────────────────────────────────


def test_estimates_weight_each_label_by_how_many_papers_it_stands_for():
    # Kept group: 10 papers, 2 sampled (weight 5), 1 of them relevant.
    # Rejected group: 30 papers, 3 sampled (weight 10), 1 of them relevant.
    sample = [
        {"id": "k1", "stratum": "stable_keep", "weight": 5.0},
        {"id": "k2", "stratum": "stable_keep", "weight": 5.0},
        {"id": "r1", "stratum": "stable_reject", "weight": 10.0},
        {"id": "r2", "stratum": "stable_reject", "weight": 10.0},
        {"id": "r3", "stratum": "stable_reject", "weight": 10.0},
    ]
    labels = {
        "k1": {"decision": "relevant"},
        "k2": {"decision": "not_relevant"},
        "r1": {"decision": "relevant"},
        "r2": {"decision": "not_relevant"},
        "r3": {"decision": "uncertain"},
    }
    kept = {"k1": True, "k2": True, "r1": False, "r2": False, "r3": False}
    e = estimate(sample, labels, kept)
    assert e["population"] == 40 and e["labelled"] == 5
    assert e["relevant_in_population"] == pytest.approx(15)  # 5 kept + 10 rejected
    assert e["precision"] == pytest.approx(0.5)  # 5 of the 10 kept
    assert e["missed_in_population"] == pytest.approx(10)
    assert e["miss_rate_among_rejected"] == pytest.approx(10 / 30)
    assert e["recall"] == pytest.approx(5 / 15)
    # Counting "uncertain" as relevant gives the other bound.
    assert e["if_uncertain_is_relevant"]["relevant_in_population"] == pytest.approx(25)
    assert e["if_uncertain_is_relevant"]["recall"] == pytest.approx(5 / 25)


def test_estimates_say_so_when_nothing_relevant_was_found():
    sample = [{"id": "a", "stratum": "stable_keep", "weight": 2.0}]
    e = estimate(sample, {"a": {"decision": "not_relevant"}}, {"a": True})
    assert e["precision"] == 0 and e["recall"] is None


# ── the local page server ──────────────────────────────────────────────────────


@pytest.fixture
def server(tmp_path: Path):
    sample = build_sample(PAPERS, KEPT, size=24, seed=0)
    store = LabelStore(tmp_path / "labels.json", [s["id"] for s in sample])
    httpd = make_server(sample, store, reveal_for(sample), port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", sample, store
    httpd.shutdown()
    httpd.server_close()


def call(url: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            raw = response.read().decode("utf-8")
            kind = response.headers.get("Content-Type", "")
            return response.status, json.loads(raw) if "json" in kind else raw
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


def test_page_is_served_and_binds_to_this_computer_only(server):
    url, _, _ = server
    status, page = call(url + "/")
    assert status == 200 and "<title>" in page and url.startswith("http://127.0.0.1:")


def test_a_label_posted_by_the_page_is_saved_to_the_file(server):
    url, sample, store = server
    first = sample[0]["id"]
    status, saved = call(url + "/api/label", {"id": first, "decision": "relevant", "note": "n"})
    assert status == 200 and saved["label"]["decision"] == "relevant"
    assert json.loads(store.path.read_text(encoding="utf-8"))["labels"][first]["note"] == "n"
    _, state = call(url + "/api/state")
    assert state["labels"][first]["decision"] == "relevant" and not (keys_in(state) & HIDDEN)


def test_a_bad_label_or_an_early_lock_is_refused_with_a_reason(server):
    url, sample, _ = server
    status, body = call(url + "/api/label", {"id": sample[0]["id"], "decision": "perhaps"})
    assert status == 400 and "perhaps" in body["error"]
    status, body = call(url + "/api/lock", {})
    assert status == 409 and "24 papers" in body["error"]


def test_locking_through_the_page_reveals_the_models(server):
    url, sample, _ = server
    for s in sample:
        call(url + "/api/label", {"id": s["id"], "decision": "not_relevant"})
    status, state = call(url + "/api/lock", {})
    assert status == 200 and state["locked"] is True and "models" in state["papers"][0]
    status, body = call(url + "/api/label", {"id": sample[0]["id"], "decision": "relevant"})
    assert status == 423


def test_a_post_from_another_web_site_is_refused(server):
    url, sample, store = server
    body = json.dumps({"id": sample[0]["id"], "decision": "relevant"}).encode()
    headers = {"Content-Type": "application/json", "Origin": "https://elsewhere.example"}
    request = urllib.request.Request(url + "/api/label", data=body, headers=headers)
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=10)
    assert error.value.code == 403 and not store.labels
