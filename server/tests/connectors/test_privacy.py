"""No connector sends the contact address, and a key goes only to the host it belongs to.

Each connector task adds one case: the connector runs against a mock transport with the
contact address and every key set to marker strings, and every request it makes is searched
for them. The contact address appears in none; a key appears only in a request to its own host.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import fields
from pathlib import Path

import httpx
import pytest

from tests.conftest import NOW
from tests.connectors.test_arxiv import FakeArxiv, newest_first, search
from tests.connectors.test_biorxiv import FakeBio
from tests.connectors.test_biorxiv import busy as busy_biorxiv
from tests.connectors.test_cpsc import FakeCpsc, recall
from tests.connectors.test_federal_register import FakeFr, document
from tests.connectors.test_github import ISSUES, RELEASES, FakeGitHub, rows
from tests.connectors.test_hackernews import FakeHn
from tests.connectors.test_hf_papers import FakeHf, busy_days
from tests.connectors.test_ietf import FakeIetf, table
from tests.connectors.test_nih import busy as busy_nih
from tests.connectors.test_nsf import busy as busy_nsf
from tests.connectors.test_stackexchange import FakeSE, listing
from tests.scrapers.conftest import load_fixture
from tnl.config import Settings
from tnl.connectors import CONNECTORS, federal_register, stackexchange
from tnl.fetch.client import Fetcher, HostPolicy

CONTACT_MARKER = "contact-marker-7d41@example.test"
# settings field -> the one host that may receive that key
KEY_HOSTS: dict[str, str] = {
    "github_token": "api.github.com",
    "stackexchange_key": "api.stackexchange.com",
}
KEY_FIELDS = (
    "github_token",
    "stackexchange_key",
    "sam_key",
    "regulations_key",
    "uspto_key",
    "epo_key",
    "nexar_key",
)


def marked_settings(tmp_path: Path) -> Settings:
    keys = {name: f"key-marker-{name}-9f3a" for name in KEY_FIELDS}
    assert set(keys) <= {f.name for f in fields(Settings)}
    return Settings(
        data_dir=tmp_path, db_path=tmp_path / "tnl.db", contact_email=CONTACT_MARKER, **keys
    )


def request_text(request: httpx.Request) -> str:
    head = "\n".join(f"{k}: {v}" for k, v in request.headers.items())
    return f"{request.method} {request.url}\n{head}\n{request.content.decode('utf-8', 'replace')}"


def assert_private(requests: list[httpx.Request], settings: Settings) -> None:
    assert requests, "the connector made no request"
    for request in requests:
        text = request_text(request)
        assert CONTACT_MARKER not in text, request.url
        for name in KEY_FIELDS:
            marker = getattr(settings, name)
            if marker in text:
                assert request.url.host == KEY_HOSTS.get(name), (name, request.url)


async def run_connector(
    name: str,
    config: dict[str, object],
    handler: Callable[[httpx.Request], httpx.Response],
    settings: Settings,
    hosts: list[str],
) -> None:
    async def no_sleep(_: float) -> None:
        return None

    fetcher = Fetcher(
        github_token=settings.github_token,  # as the application builds it
        transport=httpx.MockTransport(handler),
        policies={host: HostPolicy(0.0) for host in hosts},
        sleep=no_sleep,
        retries=0,
    )
    try:
        async for _ in CONNECTORS[name].pages(
            config=config, cursor=None, resume=None, fetcher=fetcher, now=NOW, settings=settings
        ):
            pass
    finally:
        await fetcher.aclose()


async def test_arxiv_sends_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    fake = FakeArxiv({search("cs.AI"): newest_first(3), search("cs.LG"): newest_first(3)})
    await run_connector(
        "arxiv",
        {"groups": {"g1": ["cs.AI"], "g2": ["cs.LG"]}},
        fake,
        settings,
        ["export.arxiv.org"],
    )
    assert len(fake.requests) == 2
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"export.arxiv.org"}


def test_the_check_itself_catches_a_leak(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    leaky = httpx.Request("GET", "https://example.test/x", headers={"X-Mail": CONTACT_MARKER})
    keyed = httpx.Request(
        "GET", "https://example.test/x", params={"t": settings.github_token or ""}
    )
    for request in (leaky, keyed):
        try:
            assert_private([request], settings)
        except AssertionError:
            continue
        raise AssertionError(f"a leak went unnoticed: {request.url}")
    fine = httpx.Request(
        "GET",
        "https://api.github.com/x",
        headers={"Authorization": f"Bearer {settings.github_token}"},
    )
    assert_private([fine], settings)


async def test_hf_daily_papers_sends_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    fake: FakeHf = busy_days(-3, 0)
    await run_connector("hf_daily_papers", {}, fake, settings, ["huggingface.co"])
    assert len(fake.requests) == 12  # 8 days; the 4 with papers are read to an empty answer
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"huggingface.co"}


async def test_biorxiv_and_medrxiv_send_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    for server in ("biorxiv", "medrxiv"):
        fake: FakeBio = busy_biorxiv(-3, 0)
        fake.server = server
        for row in fake.papers:
            row["server"] = server
        await run_connector("biorxiv", {"server": server}, fake, settings, ["api.biorxiv.org"])
        assert len(fake.requests) == 3
        assert_private(fake.requests, settings)
        assert {r.url.host for r in fake.requests} == {"api.biorxiv.org"}


async def test_ietf_sends_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    fake = FakeIetf(table(12), size=5)  # 12 drafts, 5 a page
    await run_connector("ietf_drafts", {}, fake, settings, ["datatracker.ietf.org"])
    assert len(fake.requests) == 3
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"datatracker.ietf.org"}


async def test_nsf_sends_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    fake = busy_nsf(-3, 0)  # 12 awards, 5 a page
    await run_connector("nsf_awards", {}, fake, settings, ["api.nsf.gov"])
    assert len(fake.requests) == 3
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"api.nsf.gov"}


async def test_nih_sends_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    fake = busy_nih(-3, 0)  # 12 projects, 5 a page; the request is a POST with a body
    await run_connector("nih_reporter", {}, fake, settings, ["api.reporter.nih.gov"])
    assert len(fake.requests) == 3
    assert all(r.method == "POST" and r.content for r in fake.requests)
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"api.reporter.nih.gov"}


async def test_scraper_sends_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=load_fixture("rss_full.xml"))

    config = {
        "scrape_method": "rss",
        "url": "https://example.com/",
        "feed_url": "https://example.com/feed.xml",
        "fetch_full_content": False,
    }
    await run_connector("scraper", config, handler, settings, ["example.com"])
    assert len(seen) == 1
    assert_private(seen, settings)
    assert {r.url.host for r in seen} == {"example.com"}


async def test_github_connectors_send_no_contact_address_and_the_token_only_to_github(
    tmp_path: Path,
) -> None:
    settings = marked_settings(tmp_path)
    for flavor in (RELEASES, ISSUES):
        fake = FakeGitHub(
            flavor,
            {
                "acme/alpha": rows(flavor, "acme/alpha", 150),
                "acme/beta": rows(flavor, "acme/beta", 3),
            },
        )
        await run_connector(
            flavor.name,
            {"repos": ["acme/alpha", "acme/beta"]},
            fake,
            settings,
            ["api.github.com"],
        )
        assert len(fake.requests) == 3  # two pages of the first repository, one of the second
        assert_private(fake.requests, settings)
        assert {r.url.host for r in fake.requests} == {"api.github.com"}
        # The token is sent, to GitHub's API (the first request and the followed links).
        assert all(settings.github_token in r.headers["authorization"] for r in fake.requests)


async def test_stackexchange_sends_no_contact_address_and_the_key_only_to_its_api(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stackexchange, "PAGE_SIZE", 5)
    settings = marked_settings(tmp_path)
    fake = FakeSE({"alpha": listing("alpha", 7), "beta": listing("beta", 3)})
    await run_connector(
        "stackexchange", {"sites": ["alpha", "beta"]}, fake, settings, ["api.stackexchange.com"]
    )
    assert len(fake.requests) == 3  # two pages of the first site, one of the second
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"api.stackexchange.com"}
    # The key is sent, as a query parameter of the API's own host.
    assert all(r.url.params["key"] == settings.stackexchange_key for r in fake.requests)


async def test_federal_register_sends_no_contact_address_and_no_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(federal_register, "PAGE_SIZE", 5)
    settings = marked_settings(tmp_path)
    fake = FakeFr([document(n, NOW.date()) for n in range(1, 13)])  # 12 documents, 5 a page
    await run_connector("federal_register", {}, fake, settings, ["www.federalregister.gov"])
    assert len(fake.requests) == 3
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"www.federalregister.gov"}


async def test_cpsc_sends_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    fake = FakeCpsc([recall(n, NOW.date()) for n in range(1, 4)])
    await run_connector("cpsc_recalls", {}, fake, settings, ["www.saferproducts.gov"])
    assert len(fake.requests) == 1
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"www.saferproducts.gov"}


async def test_hackernews_sends_no_contact_address_and_no_key(tmp_path: Path) -> None:
    settings = marked_settings(tmp_path)
    fake = FakeHn()
    await run_connector("hackernews", {}, fake, settings, ["hn.algolia.com"])
    assert len(fake.requests) == 1
    assert_private(fake.requests, settings)
    assert {r.url.host for r in fake.requests} == {"hn.algolia.com"}
