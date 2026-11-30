"""Tests added by the independent review of the labelling page."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from tnl.labelling import LabelStore, baseline_runs, load_reveal, make_server


def post(url: str, body: dict[str, Any], headers: dict[str, str] | None = None) -> tuple[int, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read().decode("utf-8"))


IDS = [f"P{n:02d}" for n in range(40)]
SAMPLE = [
    {"id": i, "title": i, "abstract": "a", "discipline": "cs.RO", "published": None, "url": None}
    for i in IDS
]


@pytest.fixture
def running(tmp_path: Path):
    store = LabelStore(tmp_path / "labels.json", IDS)
    httpd = make_server(SAMPLE, store, {}, port=0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", store, httpd
    httpd.shutdown()
    httpd.server_close()


# ── saving ─────────────────────────────────────────────────────────────────────


def test_many_saves_at_the_same_moment_all_succeed_and_all_reach_the_file(running):
    url, store, _ = running

    def save(item_id: str) -> int:
        return post(url + "/api/label", {"id": item_id, "decision": "relevant"})[0]

    with ThreadPoolExecutor(max_workers=16) as pool:
        for _ in range(5):
            statuses = list(pool.map(save, IDS))
            assert statuses == [200] * len(IDS)
    on_disk = json.loads(store.path.read_text(encoding="utf-8"))["labels"]
    assert sorted(on_disk) == IDS and all(v["decision"] == "relevant" for v in on_disk.values())


def test_a_note_with_a_broken_character_does_not_block_later_saves(tmp_path: Path):
    store = LabelStore(tmp_path / "labels.json", ["a", "b"])
    store.set("a", decision="relevant", note="a\ud800b")  # lone surrogate, as a browser can send
    store.set("b", decision="uncertain")
    again = LabelStore(tmp_path / "labels.json", ["a", "b"])
    assert again.labels["b"]["decision"] == "uncertain" and again.labels["a"]["decision"]


def test_a_save_that_cannot_be_written_changes_nothing_in_memory(tmp_path: Path, monkeypatch):
    store = LabelStore(tmp_path / "labels.json", ["a"])
    store.set("a", decision="relevant")

    def fail(*args: object, **kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("tnl.labelling.os.replace", fail)
    with pytest.raises(OSError):
        store.set("a", decision="not_relevant")
    assert store.labels["a"]["decision"] == "relevant"


def test_a_write_failure_is_reported_as_a_server_error_not_as_locked(running, monkeypatch):
    url, _, _ = running

    def fail(*args: object, **kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr("tnl.labelling.os.replace", fail)
    status, body = post(url + "/api/label", {"id": IDS[0], "decision": "relevant"})
    assert status == 500 and "not saved" in body["error"].lower()


def test_values_of_the_wrong_kind_are_refused_not_guessed(tmp_path: Path):
    store = LabelStore(tmp_path / "labels.json", ["a"])
    with pytest.raises(ValueError):
        store.set("a", top_pick="false")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="4000"):
        store.set("a", note="x" * 4001)
    assert "a" not in store.labels


def test_a_facet_and_the_reasons_can_be_cleared(tmp_path: Path):
    store = LabelStore(tmp_path / "labels.json", ["a"])
    store.set("a", facets={"technical_advance": "yes"}, reasons=["incremental"])
    store.set("a", facets={"technical_advance": None}, reasons=[])
    assert store.labels["a"]["facets"] == {} and store.labels["a"]["reasons"] == []


# ── a labels file belongs to one sample ────────────────────────────────────────


def test_labels_made_for_another_sample_are_refused_not_dropped(tmp_path: Path):
    path = tmp_path / "labels.json"
    LabelStore(path, ["a", "b"]).set("a", decision="relevant")
    before = path.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="another sample"):
        LabelStore(path, ["x", "y"])
    assert path.read_text(encoding="utf-8") == before


# ── the server answers this computer only ──────────────────────────────────────


def test_the_server_listens_on_the_loopback_address(running):
    _, _, httpd = running
    assert httpd.server_address[0] == "127.0.0.1"


def test_a_request_under_another_host_name_is_refused(running):
    url, _, _ = running
    request = urllib.request.Request(url + "/api/state", headers={"Host": "evil.example:80"})
    with pytest.raises(urllib.error.HTTPError) as error:
        urllib.request.urlopen(request, timeout=10)
    assert error.value.code == 403


def test_a_locked_file_found_at_start_reveals_and_stays_locked(tmp_path: Path):
    path = tmp_path / "labels.json"
    store = LabelStore(path, ["a"])
    store.set("a", decision="relevant")
    store.lock()
    again = LabelStore(path, ["a"])
    assert again.locked
    with pytest.raises(PermissionError):
        again.set("a", decision="not_relevant")


# ── choosing the runs to reveal ────────────────────────────────────────────────


def write_run(
    folder: Path, name: str, verdict: str, seed: int | None = None, **config: Any
) -> None:
    base = {"model": "m", "batch_size": 10, "schema_mode": "keyed", "think": False}
    payload: dict[str, Any] = {
        "config": {**base, **config},
        "outcomes": {"C001": {"verdict": verdict, "claimed_delta": f"claim-{name}"}},
    }
    if seed is not None:
        payload["seed"] = seed
    (folder / name).write_text(json.dumps(payload), encoding="utf-8")


def test_only_plain_runs_of_the_model_are_used_in_seed_order(tmp_path: Path):
    write_run(tmp_path, "3_gemma4_seed2.json", "no", seed=2)
    write_run(tmp_path, "1_gemma4_first.json", "yes")  # stage 1: no seed recorded, means 0
    write_run(tmp_path, "2_gemma4_seed1.json", "maybe", seed=1)
    write_run(tmp_path, "4_gemma4_b30.json", "yes", batch_size=30)
    write_run(tmp_path, "5_gemma4_array.json", "yes", schema_mode="array")
    write_run(tmp_path, "6_gemma4_think.json", "yes", think=True)
    write_run(tmp_path, "7_qwen3.5_first.json", "no")
    runs = baseline_runs(tmp_path, "gemma4")
    assert [r["C001"]["verdict"] for r in runs] == ["yes", "maybe", "no"]

    reveal = load_reveal(tmp_path, ["C001"])["C001"]
    assert reveal["verdicts"] == {"Gemma 4 12B": ["yes", "maybe", "no"], "Qwen 3.5 9B": ["no"]}
    assert reveal["models"] == {"Gemma 4 12B": [True, True, False], "Qwen 3.5 9B": [False]}
    assert reveal["claimed_delta"] == "claim-1_gemma4_first.json"
