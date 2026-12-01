"""A seeded database behind the API; no network, no real worker, no real model."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from tests.test_embed import FakeEmbedder
from tnl.api.app import create_app
from tnl.clock import utcnow
from tnl.config import Settings
from tnl.db import Database
from tnl.db.models import Item, Source
from tnl.embed import embed_missing
from tnl.fetch.client import Fetcher
from tnl.ingest import Page, RawRecord, store_page
from tnl.llm.governor import Governor, caps_from_settings
from tnl.registry import load_registry, sync_registry
from tnl.runtime import Runtime, all_schedules
from tnl.scheduler import Scheduler, sync_schedules
from tnl.worker import Worker, selftest_handlers

HOUR = timedelta(hours=1)


@dataclass
class Seed:
    """What the fixture stored, so a test can name it."""

    old_paper: int  # arxiv only, three days old
    shared_paper: int  # arxiv first, hf_daily_papers later
    new_paper: int  # arxiv only, embedded
    attention_item: int  # hackernews
    issue: int  # github_issues
    now: datetime


def _paper(arxiv: str, title: str, body: str) -> RawRecord:
    return RawRecord(
        external_id=arxiv,
        kind="preprint",
        url=f"https://arxiv.org/abs/{arxiv}",
        title=title,
        body=body,
        ids=(("arxiv", arxiv), ("doi", f"10.48550/arxiv.{arxiv}")),
    )


def _store(db: Database, key: str, record: RawRecord, *, now: datetime) -> int:
    with db.write() as s:
        source = s.scalars(select(Source).where(Source.key == key)).one()
        store_page(s, source, Page(records=(record,)), now=now)
        return s.scalars(
            select(Item.id).where(Item.url == record.url).order_by(Item.id).limit(1)
        ).one()


def make_runtime(db: Database, tmp_path: Path) -> Runtime:
    """A runtime over ``db`` with the selftest handler only: no source can be fetched."""
    settings = Settings(data_dir=tmp_path, db_path=db.path)
    handlers = selftest_handlers(db)
    runtime = Runtime(
        settings=settings,
        db=db,
        handlers=handlers,
        worker=Worker(db, handlers, poll_s=0.05),
        scheduler=Scheduler(db),
        fetcher=Fetcher(db=db),
        embedder=FakeEmbedder(),
        governor=Governor(db, caps_from_settings(settings)),
    )
    with db.write() as s:
        now = utcnow()
        sync_registry(s, load_registry(), settings, now=now)
        sync_schedules(s, all_schedules(runtime, s), now=now)
    return runtime


@pytest.fixture
def runtime(db: Database, tmp_path: Path) -> Runtime:
    return make_runtime(db, tmp_path)


@pytest.fixture
def seed(runtime: Runtime) -> Seed:
    db, now = runtime.db, utcnow()
    old = _store(
        db, "arxiv", _paper("2611.00001", "Old paper", "An old abstract."), now=now - 72 * HOUR
    )
    shared = _store(
        db,
        "arxiv",
        _paper("2611.00002", "Sparse attention on microcontrollers", "Sparse attention on a M4."),
        now=now - 2 * HOUR,
    )
    _store(
        db,
        "hf_daily_papers",
        _paper("2611.00002", "Sparse attention on microcontrollers", "Sparse attention on a M4."),
        now=now - HOUR,
    )
    new = _store(
        db,
        "arxiv",
        _paper("2611.00003", "Quantised radios for sensors", "Low power radios."),
        now=now - HOUR,
    )
    attention = _store(
        db,
        "hackernews",
        RawRecord(
            external_id="9001",
            kind="story",
            url="https://news.ycombinator.com/item?id=9001",
            title="Sparse attention discussed",
            body="",
            ids=(("hn", "9001"),),
        ),
        now=now - HOUR / 2,
    )
    issue = _store(
        db,
        "github_issues",
        RawRecord(
            external_id="acme/widget#5",
            kind="issue",
            url="https://github.com/acme/widget/issues/5",
            title="Widget needs a low power mode",
            body="Battery dies in a day.",
            ids=(("gh_issue", "acme/widget#5"),),
        ),
        now=now - HOUR / 3,
    )
    embed_missing(db, runtime.embedder, now=now)
    return Seed(old, shared, new, attention, issue, now)


@pytest.fixture
def client(runtime: Runtime, seed: Seed) -> Iterator[TestClient]:
    app = create_app(runtime, run_background=False)
    with TestClient(app, base_url="http://127.0.0.1") as test_client:
        yield test_client
