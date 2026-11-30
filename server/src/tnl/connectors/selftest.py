"""The ``selftest`` connector, for tests only: numbered records, one page at a time.

Its registry row exists only while the environment has ``TNL_SELFTEST=1`` (see
:func:`tnl.registry.load_registry`). Config: ``{"pages": int, "per_page": int, "sleep_s": float}``.
Record n has the external id ``st-<n>`` and the arXiv id ``9901.<n as 5 digits>``, given as a
bare id on even n and as an ``abs`` URL on odd n. Page k carries
``resume = {"page": k + 1, "pages": <pages>, "per_page": <per_page>}`` (a resume made under
another paging config is ignored); the last page carries ``cursor = {"done": true}`` and no
resume.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping
from datetime import datetime
from typing import Any

from tnl.config import Settings
from tnl.connectors.base import convert_rows, register
from tnl.fetch.client import Fetcher
from tnl.ingest import Page, RawRecord


class SelftestConnector:
    name = "selftest"
    snapshot = False

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord:
        n = int(raw["n"])
        arxiv = f"9901.{n:05d}"
        given = arxiv if n % 2 == 0 else f"https://arxiv.org/abs/{arxiv}"
        return RawRecord(
            external_id=f"st-{n}",
            kind="selftest",
            url=f"https://selftest.invalid/st/{n}",
            title=f"Selftest record {n}",
            body=f"Body of selftest record {n}.",
            ids=(("arxiv", given),),
            raw={"n": n},
        )

    async def pages(
        self,
        *,
        config: Mapping[str, Any],
        cursor: Mapping[str, Any] | None,
        resume: Mapping[str, Any] | None,
        fetcher: Fetcher,
        now: datetime,
        settings: Settings,
    ) -> AsyncIterator[Page]:
        total = int(config.get("pages", 1))
        per_page = int(config.get("per_page", 1))
        sleep_s = float(config.get("sleep_s", 0.0))
        start = 0
        if resume is not None:
            # P3: a resume that does not fit the config is ignored. Page k means records
            # k * per_page on, so a resume made with another page size or page count would
            # skip records: it carries both, and must match them.
            page = resume.get("page")
            fits = resume.get("pages") == total and resume.get("per_page") == per_page
            if fits and isinstance(page, int) and not isinstance(page, bool) and 0 < page < total:
                start = page
        for k in range(start, total):
            if sleep_s > 0:
                await asyncio.sleep(sleep_s)
            rows = [{"n": k * per_page + i} for i in range(per_page)]
            records, rejected = convert_rows(rows, self.to_record)
            last = k == total - 1
            yield Page(
                records=records,
                rejected=rejected,
                cursor={"done": True} if last else None,
                resume=None if last else {"page": k + 1, "pages": total, "per_page": per_page},
            )


register(SelftestConnector())
