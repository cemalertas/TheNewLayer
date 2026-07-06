"""API smoke tests — app wiring only, no database required.

Full endpoint behaviour needs PostgreSQL (ARRAY/UUID/pgvector columns), so
data-path tests run against the docker-compose stack, not here. These tests
verify the app imports, routes are registered, and /health works.
"""

import httpx

from app.main import app

# No lifespan: we don't want to touch the DB in unit tests
transport = httpx.ASGITransport(app=app)


async def test_health_endpoint():
    async with httpx.AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_all_expected_routes_registered():
    paths = set(app.openapi()["paths"])
    for expected in [
        "/health",
        "/api/articles",
        "/api/articles/search",
        "/api/articles/{article_id}",
        "/api/articles/{article_id}/summarize",
        "/api/articles/{article_id}/fetch-content",
        "/api/sources",
        "/api/sources/{source_id}/scrape",
        "/api/trends",
        "/api/trends/detect",
        "/api/trends/{trend_id}",
        "/api/trends/{trend_id}/articles",
        "/api/ideas",
        "/api/ideas/generate",
        "/api/ideas/generate-from-articles",
        "/api/ideas/run-daily",
        "/api/ideas/{idea_id}",
        "/api/ideas/{idea_id}/upvote",
        "/api/ideas/{idea_id}/articles",
        "/api/stats",
        "/api/settings",
    ]:
        assert expected in paths, f"missing route: {expected}"


def test_search_route_wins_over_article_id_route():
    """/api/articles/search must not be captured by /{article_id}."""
    from app.api.articles import router

    paths = [route.path for route in router.routes]
    assert paths.index("/api/articles/search") < paths.index(
        "/api/articles/{article_id}"
    )
