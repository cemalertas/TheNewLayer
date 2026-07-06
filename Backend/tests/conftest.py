"""
Shared fixtures for the scraper test suite.

All HTTP-based scraper tests run fully offline: httpx.MockTransport serves
canned responses from tests/fixtures/, so results are deterministic and the
suite is safe to run in CI.
"""

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import httpx
import pytest

# Backend/tests/ → make Backend/ importable as the project root
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# app.core.config requires these at import time; give tests safe defaults
# (no test ever opens a real DB/Redis connection).
os.environ.setdefault("POSTGRES_USER", "test")
os.environ.setdefault("POSTGRES_PASSWORD", "test")
os.environ.setdefault("POSTGRES_DB", "test_db")
os.environ.setdefault("POSTGRES_HOST", "localhost")
os.environ.setdefault("REDIS_HOST", "localhost")
os.environ.setdefault("DEBUG", "False")

FIXTURES_DIR = Path(__file__).parent / "fixtures"


@dataclass
class MockSource:
    """Stand-in for the Source ORM row, with the attributes scrapers read."""
    id: int = 1
    name: str = "Test Source"
    url: str = "https://example.com/"
    feed_url: str = ""
    article_selector: str = ""
    content_selector: Optional[str] = None
    scrape_method: str = "rss"
    category: str = "General Tech"
    is_active: bool = True
    fetch_full_content: bool = True

    def __str__(self) -> str:
        return self.name


def load_fixture(name: str) -> bytes:
    return (FIXTURES_DIR / name).read_bytes()


def make_transport(routes: dict) -> httpx.MockTransport:
    """
    Build a MockTransport from {url: response} routes.

    Each route value may be:
      - bytes/str                  → 200 text/html
      - (body, content_type)      → 200 with that content type
      - (body, content_type, sc)  → status code sc
      - int                       → empty response with that status code
    """
    def handler(request: httpx.Request) -> httpx.Response:
        spec = routes.get(str(request.url))
        if spec is None:
            return httpx.Response(404, text="not found")
        if isinstance(spec, int):
            return httpx.Response(spec)

        body, content_type, status = spec, "text/html; charset=utf-8", 200
        if isinstance(spec, tuple):
            body = spec[0]
            if len(spec) > 1:
                content_type = spec[1]
            if len(spec) > 2:
                status = spec[2]
        if isinstance(body, str):
            body = body.encode("utf-8")
        return httpx.Response(
            status, content=body, headers={"Content-Type": content_type}
        )

    return httpx.MockTransport(handler)


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES_DIR
