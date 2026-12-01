"""What the tests of the date-window connectors (NSF, NIH) share: a fetcher and a drain."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from tests.conftest import NOW
from tnl.config import Settings
from tnl.connectors import CONNECTORS
from tnl.fetch.client import Fetcher, HostPolicy
from tnl.ingest import Page

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def make_fetcher(handler: Callable[[httpx.Request], httpx.Response], host: str) -> Fetcher:
    async def no_sleep(_: float) -> None:
        return None

    return Fetcher(
        transport=httpx.MockTransport(handler),
        policies={host: HostPolicy(0.0)},
        retries=0,
        sleep=no_sleep,
    )


async def drain(
    name: str,
    host: str,
    handler: Callable[[httpx.Request], httpx.Response],
    *,
    cursor: dict[str, Any] | None = None,
    resume: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
    now: datetime = NOW,
    settings: Settings | None = None,
) -> tuple[list[Page], BaseException | None]:
    """The pages a connector yields and the exception that ended its run, if any."""
    fetcher = make_fetcher(handler, host)
    pages: list[Page] = []
    try:
        async for page in CONNECTORS[name].pages(
            config=config or {},
            cursor=cursor,
            resume=resume,
            fetcher=fetcher,
            now=now,
            settings=settings or Settings(data_dir=Path(".")),
        ):
            pages.append(page)
    except Exception as exc:
        return pages, exc
    finally:
        await fetcher.aclose()
    return pages, None


async def pages_of(
    name: str, host: str, handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any
) -> list[Page]:
    pages, error = await drain(name, host, handler, **kwargs)
    assert error is None, error
    return pages
