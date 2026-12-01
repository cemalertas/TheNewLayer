"""GET /api/items/{id}/trace, POST /api/why-not and POST /api/missed."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.api.conftest import Seed
from tnl.clock import utcnow
from tnl.db.models import MissedItem
from tnl.runtime import Runtime
from tnl.trace import record_batch, record_screen_results


def test_trace_of_a_known_item_has_every_part(client: TestClient, seed: Seed) -> None:
    body = client.get(f"/api/items/{seed.shared_paper}/trace").json()
    assert body["item"]["id"] == seed.shared_paper
    assert {"scheme": "arxiv", "value": "2611.00002"} in body["ids"]
    assert [s["source_key"] for s in body["sightings"]] == ["arxiv", "hf_daily_papers"]
    names = [(e["stage"], e["event"]) for e in body["events"]]
    assert ("ingest", "stored") in names
    assert ("ingest", "seen_again") in names
    assert ("embed", "embedded") in names
    status = body["status"]
    assert status["ingested"] is True and status["embedded"] is True
    assert status["screened"] is False and status["shown"] is False
    assert status["fell_out_at"] == "screen"
    assert status["explanation"]
    for part in ("versions", "observations", "links_out", "links_in", "evidence", "screens"):
        assert body[part] == []


def test_trace_carries_a_screen_with_its_batch(
    client: TestClient, seed: Seed, runtime: Runtime
) -> None:
    ids = [seed.shared_paper, seed.new_paper, seed.old_paper]
    now = utcnow()
    with runtime.db.write() as s:
        batch = record_batch(
            s,
            ids,
            purpose="screen",
            backend="fake",
            model="m1",
            prompt_version="p1",
            schema_version="s1",
            seed=7,
            now=now,
        )
        record_screen_results(s, batch, {seed.shared_paper: ("yes", {"why": "fits"})}, now=now)
    body = client.get(f"/api/items/{seed.shared_paper}/trace").json()
    [screen] = body["screens"]
    assert screen["verdict"] == "yes"
    assert screen["claim"] == {"why": "fits"}
    assert screen["batch"]["batch_id"] == batch
    assert screen["batch"]["model"] == "m1"
    assert len(screen["batch"]["neighbours"]) == 2
    assert 0 <= screen["batch"]["position"] < 3
    assert body["status"]["screened"] is True
    assert body["item"]["screened"] is True


def test_trace_of_unknown_item_is_404(client: TestClient) -> None:
    response = client.get("/api/items/99999/trace")
    assert response.status_code == 404
    assert "99999" in response.json()["detail"]


def test_why_not_found_candidates_and_not_ingested(client: TestClient, seed: Seed) -> None:
    found = client.post("/api/why-not", json={"reference": "arXiv:2611.00002"}).json()
    assert found["outcome"] == "found"
    assert [t["item"]["id"] for t in found["traces"]] == [seed.shared_paper]
    assert {"scheme": "arxiv", "value": "2611.00002"} in found["parsed"]

    candidates = client.post("/api/why-not", json={"reference": "quantised radios"}).json()
    assert candidates["outcome"] == "candidates"
    assert [c["item_id"] for c in candidates["candidates"]] == [seed.new_paper]
    assert candidates["traces"] == []

    absent = client.post("/api/why-not", json={"reference": "arXiv:2611.77777"}).json()
    assert absent["outcome"] == "not_ingested"
    assert absent["traces"] == []
    assert absent["reasons"]  # local data says why, in words


def test_why_not_needs_a_reference(client: TestClient) -> None:
    assert client.post("/api/why-not", json={"reference": "   "}).status_code == 422
    assert client.post("/api/why-not", json={}).status_code == 422


def test_missed_item_is_stored_with_its_failing_stage(
    client: TestClient, seed: Seed, runtime: Runtime
) -> None:
    response = client.post(
        "/api/missed", json={"reference": "arXiv:2611.77777", "note": "should have been found"}
    )
    assert response.status_code == 200
    with runtime.db.read() as s:
        row = s.scalars(select(MissedItem).where(MissedItem.id == response.json()["id"])).one()
        assert (row.reference, row.note, row.failing_stage) == (
            "arXiv:2611.77777",
            "should have been found",
            "ingest",
        )
    assert client.post("/api/missed", json={"reference": ""}).status_code == 422
