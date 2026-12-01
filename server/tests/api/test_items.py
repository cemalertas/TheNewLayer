"""GET /api/items, /api/items/{id} and /api/search."""

from __future__ import annotations

from datetime import timedelta

from fastapi.testclient import TestClient

from tests.api.conftest import Seed


def _ids(body: dict) -> list[int]:
    return [item["id"] for item in body["items"]]


def test_items_are_newest_first_and_page_by_before_id(client: TestClient, seed: Seed) -> None:
    first = client.get("/api/items", params={"limit": 2}).json()
    assert _ids(first) == [seed.issue, seed.new_paper]
    assert first["next_before_id"] == seed.new_paper
    second = client.get("/api/items", params={"limit": 2, "before_id": first["next_before_id"]})
    page = second.json()
    assert _ids(page) == [seed.shared_paper, seed.old_paper]
    assert page["next_before_id"] is None  # the last page says so


def test_items_default_excludes_attention_sources(client: TestClient, seed: Seed) -> None:
    everything = _ids(client.get("/api/items").json())
    assert seed.attention_item not in everything
    attention = client.get("/api/items", params={"role": "attention"}).json()
    assert _ids(attention) == [seed.attention_item]
    named = client.get("/api/items", params={"source": "hackernews"}).json()
    assert _ids(named) == [seed.attention_item]


def test_item_summary_fields(client: TestClient, seed: Seed) -> None:
    [item] = client.get("/api/items", params={"kind": "issue"}).json()["items"]
    assert item["id"] == seed.issue
    assert item["role"] == "problem"
    assert item["source_key"] == "github_issues"
    assert item["title"] == "Widget needs a low power mode"
    assert item["embedded"] is True
    assert item["screened"] is False
    assert {"scheme": "gh_issue", "value": "acme/widget#5"} in item["ids"]


def test_items_filter_by_source_role_kind_and_since(client: TestClient, seed: Seed) -> None:
    shared = client.get("/api/items", params={"source": "hf_daily_papers"}).json()
    assert _ids(shared) == [seed.shared_paper]  # credited, though arxiv delivered it first
    problems = client.get("/api/items", params={"role": "problem"}).json()
    assert _ids(problems) == [seed.issue]
    papers = client.get("/api/items", params={"kind": "preprint"}).json()
    assert seed.issue not in _ids(papers)
    since = (seed.now - timedelta(minutes=150)).isoformat()
    recent = client.get("/api/items", params={"since": since, "kind": "preprint"}).json()
    assert _ids(recent) == [seed.new_paper, seed.shared_paper]
    narrower = (seed.now - timedelta(minutes=90)).isoformat()
    only_new = client.get("/api/items", params={"since": narrower, "kind": "preprint"}).json()
    assert _ids(only_new) == [seed.new_paper]
    naive = since.removesuffix("+00:00")  # read as UTC
    assert _ids(client.get("/api/items", params={"since": naive, "kind": "preprint"}).json()) == [
        seed.new_paper,
        seed.shared_paper,
    ]


def test_limit_over_200_is_rejected(client: TestClient) -> None:
    assert client.get("/api/items", params={"limit": 201}).status_code == 422
    assert client.get("/api/items", params={"limit": 0}).status_code == 422
    assert client.get("/api/items", params={"limit": 200}).status_code == 200


def test_item_detail_and_unknown_item(client: TestClient, seed: Seed) -> None:
    body = client.get(f"/api/items/{seed.shared_paper}").json()
    assert body["title"] == "Sparse attention on microcontrollers"
    assert body["body"] == "Sparse attention on a M4."
    assert [s["source_key"] for s in body["sightings"]] == ["arxiv", "hf_daily_papers"]
    missing = client.get("/api/items/99999")
    assert missing.status_code == 404
    assert "99999" in missing.json()["detail"]


def test_search_returns_ranks_and_vector_flag(client: TestClient, seed: Seed) -> None:
    body = client.get("/api/search", params={"q": "sparse attention"}).json()
    assert body["vector_used"] is True
    hits = body["hits"]
    assert hits[0]["item"]["id"] == seed.shared_paper
    assert hits[0]["keyword_rank"] == 1
    assert hits[0]["vector_rank"] is not None
    assert hits[0]["score"] > 0
    assert seed.attention_item not in [h["item"]["id"] for h in hits]  # roles that are embedded
    only = client.get("/api/search", params={"q": "sparse attention", "role": "attention"}).json()
    assert [h["item"]["id"] for h in only["hits"]] == [seed.attention_item]


def test_search_limits(client: TestClient) -> None:
    assert client.get("/api/search", params={"q": "x", "limit": 101}).status_code == 422
    assert client.get("/api/search", params={"q": ""}).status_code == 422
    assert client.get("/api/search").status_code == 422
