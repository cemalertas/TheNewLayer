"""GET /api/sources, the manual run, pause and resume, and the governor."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.api.conftest import Seed
from tnl import queue
from tnl.clock import utcnow
from tnl.db.models import LlmBackendState, Schedule, Source, WorkJob
from tnl.runtime import Runtime
from tnl.scheduler import dedupe_key

# Blocked, needs a key, needs a contact address, planned: the registry decides these states.
CANNOT_CHANGE = ["openreview", "sam_gov", "crossref_polite", "arxiv_oai"]


def _by_key(client: TestClient) -> dict[str, dict[str, Any]]:
    body = client.get("/api/sources").json()
    return {source["key"]: source for source in body["sources"]}


def _counts(source: dict[str, Any]) -> tuple[int, int]:
    return (source["items_total"], source["items_24h"])


def _schedule(runtime: Runtime, key: str) -> Schedule:
    with runtime.db.read() as s:
        row = s.scalars(select(Schedule).where(Schedule.key == f"source:{key}")).one()
        s.expunge(row)
        return row


def _jobs(runtime: Runtime, kind: str = "source.fetch") -> list[WorkJob]:
    with runtime.db.read() as s:
        rows = list(s.scalars(select(WorkJob).where(WorkJob.kind == kind).order_by(WorkJob.id)))
        s.expunge_all()
        return rows


def test_sources_list_has_counts_per_connector(client: TestClient, seed: Seed) -> None:
    sources = _by_key(client)
    assert _counts(sources["arxiv"]) == (3, 2)  # the old paper is three days old
    assert _counts(sources["hackernews"]) == (1, 1)
    assert _counts(sources["github_issues"]) == (1, 1)
    assert _counts(sources["github_releases"]) == (0, 0)
    arxiv = sources["arxiv"]
    assert arxiv["state"] == "active"
    assert arxiv["interval_s"] == 12 * 3600
    assert arxiv["next_run_at"] is not None
    assert arxiv["failure_streak"] == 0
    assert arxiv["last_run"] is None
    assert arxiv["rejected_unresolved"] == 0


def test_shared_item_counts_for_both_sources(client: TestClient, seed: Seed) -> None:
    sources = _by_key(client)
    # arxiv delivered it first; hf_daily_papers is credited for it all the same.
    assert _counts(sources["hf_daily_papers"]) == (1, 1)
    assert _counts(sources["arxiv"]) == (3, 2)


def test_sources_list_shows_blocked_sources_with_their_reason(client: TestClient) -> None:
    sources = _by_key(client)
    assert sources["openreview"]["state"] == "blocked"
    assert sources["openreview"]["state_reason"] == "HTTP 403 without a token"
    assert sources["openreview"]["next_run_at"] is None
    assert sources["sam_gov"]["state"] == "needs_key"
    assert sources["crossref_polite"]["state"] == "needs_contact"
    assert sources["arxiv_oai"]["state"] == "planned"
    assert sources["openreview"]["coverage_gaps"] == []


def test_sources_list_has_backlog_and_governor(
    client: TestClient, seed: Seed, runtime: Runtime
) -> None:
    now = utcnow()
    with runtime.db.write() as s:
        job_id = queue.enqueue(s, "selftest.mark", {"token": "t", "sleep_s": 0}, now=now)
        assert job_id is not None
        job = s.get(WorkJob, job_id)
        assert job is not None
        job.state, job.last_error, job.finished_at = "dead", "boom", now
    body = client.get("/api/sources").json()
    backlog = body["backlog"]
    assert backlog["unembedded"] == 0
    assert backlog["unscreened"] == 4  # the embedded roles: not the attention item
    assert [(d["kind"], d["last_error"]) for d in backlog["dead_jobs"]] == [
        ("selftest.mark", "boom")
    ]
    assert backlog["queue"]["selftest.mark"]["dead"] == 1
    backends = {b["backend"]: b for b in body["governor"]["backends"]}
    assert set(backends) == {"ollama", "codex", "claude", "agy"}
    assert backends["claude"]["enabled"] is False
    assert backends["claude"]["reason"]
    assert backends["codex"]["daily_calls"] == 5


def test_a_source_that_was_just_added_has_no_coverage_gap(client: TestClient) -> None:
    assert _by_key(client)["arxiv"]["coverage_gaps"] == []


def test_coverage_gap_of_a_source_that_never_succeeded(
    client: TestClient, runtime: Runtime
) -> None:
    with runtime.db.write() as s:
        source = s.scalars(select(Source).where(Source.key == "arxiv")).one()
        source.created_at = utcnow() - timedelta(days=30)
    [gap] = _by_key(client)["arxiv"]["coverage_gaps"]
    assert gap["start"] < gap["end"]


def test_run_enqueues_one_job(client: TestClient, runtime: Runtime) -> None:
    first = client.post("/api/sources/arxiv/run")
    assert first.status_code == 202
    assert first.json()["already_active"] is False
    second = client.post("/api/sources/arxiv/run")
    assert second.status_code == 202
    assert second.json() == {"job_id": first.json()["job_id"], "already_active": True}
    [job] = _jobs(runtime)
    assert job.id == first.json()["job_id"]
    assert job.payload == {"source_key": "arxiv"}
    assert job.dedupe_key == dedupe_key("source:arxiv")


def test_run_joins_the_job_the_schedule_enqueued(client: TestClient, runtime: Runtime) -> None:
    with runtime.db.write() as s:
        scheduled = queue.enqueue(
            s,
            "source.fetch",
            {"source_key": "arxiv"},
            now=utcnow(),
            dedupe_key=dedupe_key("source:arxiv"),
        )
    response = client.post("/api/sources/arxiv/run")
    assert response.json() == {"job_id": scheduled, "already_active": True}
    assert len(_jobs(runtime)) == 1


@pytest.mark.parametrize("key", CANNOT_CHANGE)
def test_run_on_a_blocked_source_is_409(client: TestClient, runtime: Runtime, key: str) -> None:
    response = client.post(f"/api/sources/{key}/run")
    assert response.status_code == 409
    assert key in response.json()["detail"]
    assert _jobs(runtime) == []


def test_run_on_a_paused_source_is_409_and_unknown_is_404(client: TestClient) -> None:
    assert client.post("/api/sources/arxiv/state", json={"state": "paused"}).status_code == 200
    paused = client.post("/api/sources/arxiv/run")
    assert paused.status_code == 409
    assert "paused" in paused.json()["detail"]
    assert client.post("/api/sources/nope/run").status_code == 404


def test_pausing_disables_the_schedule_and_resuming_restores_it(
    client: TestClient, runtime: Runtime
) -> None:
    assert _schedule(runtime, "arxiv").enabled is True
    paused = client.post("/api/sources/arxiv/state", json={"state": "paused"})
    assert paused.status_code == 200
    body = paused.json()
    assert (body["state"], body["owner_state"]) == ("paused", "paused")
    assert body["state_reason"] == "paused by the owner"
    assert body["next_run_at"] is None
    assert _schedule(runtime, "arxiv").enabled is False
    assert _by_key(client)["arxiv"]["state"] == "paused"
    assert _schedule(runtime, "hf_daily_papers").enabled is True  # the others go on

    resumed = client.post("/api/sources/arxiv/state", json={"state": "active"})
    assert resumed.status_code == 200
    body = resumed.json()
    assert (body["state"], body["owner_state"], body["state_reason"]) == ("active", None, None)
    assert body["next_run_at"] is not None
    assert _schedule(runtime, "arxiv").enabled is True
    with runtime.db.read() as s:
        row = s.scalars(select(Source).where(Source.key == "arxiv")).one()
        assert row.owner_state is None  # active means no owner choice at all


@pytest.mark.parametrize("key", CANNOT_CHANGE)
@pytest.mark.parametrize("state", ["active", "paused"])
def test_state_of_a_source_the_owner_cannot_change_is_409(
    client: TestClient, key: str, state: str
) -> None:
    response = client.post(f"/api/sources/{key}/state", json={"state": state})
    assert response.status_code == 409
    assert key in response.json()["detail"]


def test_state_of_a_retired_source_is_409(client: TestClient, runtime: Runtime) -> None:
    with runtime.db.write() as s:
        source = s.scalars(select(Source).where(Source.key == "arxiv")).one()
        source.state, source.state_reason, source.owner_state = "retired", "retired", "retired"
    assert client.post("/api/sources/arxiv/state", json={"state": "active"}).status_code == 409


def test_state_rejects_other_values_and_unknown_sources(client: TestClient) -> None:
    assert client.post("/api/sources/arxiv/state", json={"state": "retired"}).status_code == 422
    assert client.post("/api/sources/nope/state", json={"state": "paused"}).status_code == 404


def test_resume_backend_lifts_a_pause(client: TestClient, runtime: Runtime) -> None:
    with runtime.db.write() as s:
        s.add(
            LlmBackendState(
                backend="codex",
                paused_until=utcnow() + timedelta(hours=5),
                pause_reason="usage limit",
                manual_resume=False,
            )
        )
    before = {b["backend"]: b for b in client.get("/api/sources").json()["governor"]["backends"]}
    assert before["codex"]["reason"] == "usage limit"
    response = client.post("/api/llm/codex/resume")
    assert response.status_code == 200
    after = {b["backend"]: b for b in response.json()["backends"]}
    assert after["codex"]["reason"] is None
    assert after["codex"]["paused_until"] is None
    assert client.post("/api/llm/nope/resume").status_code == 404
