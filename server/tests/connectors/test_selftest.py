"""The selftest connector's paging: a resume that does not fit the config is ignored (P3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from tests.conftest import NOW
from tnl.config import Settings
from tnl.connectors.selftest import SelftestConnector
from tnl.fetch.client import Fetcher
from tnl.ingest import Page


async def _pages(config: dict[str, Any], resume: dict[str, Any] | None) -> list[Page]:
    fetcher = Fetcher(transport=httpx.MockTransport(lambda request: httpx.Response(599)))
    try:
        return [
            page
            async for page in SelftestConnector().pages(
                config=config,
                cursor=None,
                resume=resume,
                fetcher=fetcher,
                now=NOW,
                settings=Settings(data_dir=Path(".")),
            )
        ]
    finally:
        await fetcher.aclose()


def _first(pages: list[Page]) -> str:
    return pages[0].records[0].external_id


async def test_every_page_but_the_last_carries_a_resume_bound_to_the_config() -> None:
    pages = await _pages({"pages": 3, "per_page": 2}, None)
    assert [p.resume for p in pages] == [
        {"page": 1, "pages": 3, "per_page": 2},
        {"page": 2, "pages": 3, "per_page": 2},
        None,
    ]
    assert [p.cursor for p in pages] == [None, None, {"done": True}]
    assert [r.ids for r in pages[0].records] == [
        (("arxiv", "9901.00000"),),
        (("arxiv", "https://arxiv.org/abs/9901.00001"),),
    ]


async def test_a_fitting_resume_goes_on_where_the_last_run_stopped() -> None:
    pages = await _pages({"pages": 3, "per_page": 2}, {"page": 1, "pages": 3, "per_page": 2})
    assert _first(pages) == "st-2"
    assert len(pages) == 2


async def test_a_resume_from_another_page_size_is_ignored() -> None:
    # After 20-record pages, page 1 of 40-record pages would start at record 40: 20-39 lost.
    pages = await _pages({"pages": 30, "per_page": 40}, {"page": 1, "pages": 30, "per_page": 20})
    assert _first(pages) == "st-0"
    assert len(pages) == 30


async def test_a_resume_without_its_config_or_out_of_range_is_ignored() -> None:
    config = {"pages": 3, "per_page": 2}
    for resume in ({"page": 1}, {"page": 3, "pages": 3, "per_page": 2}, {"page": "1"}):
        assert _first(await _pages(config, resume)) == "st-0"
