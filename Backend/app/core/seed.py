"""
Source seeding — load the pipe-delimited source list into the sources table.

The seed file (Backend/thenewlayer_sources.txt) has one source per line:

    name | url | category | scrape_method | feed_url | article_selector | interval_hours

Lines starting with '#' and blank lines are skipped.
"""

import logging
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import noload

from app.models import Source

logger = logging.getLogger(__name__)

SEED_FILE = Path(__file__).resolve().parents[2] / "thenewlayer_sources.txt"

VALID_METHODS = {"rss", "html", "playwright"}


def parse_seed_line(line: str) -> dict | None:
    """Parse one seed line into Source column values (None if not a source).

    Two layouts exist in the seed file:
      7 fields: name|url|category|method|feed_url|article_selector|interval
      8 fields: same with an extra column between feed_url and the
                selector (html/playwright rows) — pick whichever of the
                two middle fields is non-empty as the article_selector.
    """
    line = line.strip()
    if not line or line.startswith("#"):
        return None

    parts = [p.strip() for p in line.split("|")]
    if len(parts) == 7:
        name, url, category, method, feed_url, article_selector, interval = parts
    elif len(parts) == 8:
        name, url, category, method, feed_url, extra, selector, interval = parts
        article_selector = selector or extra
    else:
        logger.warning(
            f"seed: skipping malformed line ({len(parts)} fields): {line[:80]}"
        )
        return None

    method = method.lower()

    if not name or not url or method not in VALID_METHODS:
        logger.warning(f"seed: skipping invalid line: {line[:80]}")
        return None

    try:
        interval_hours = int(interval) if interval else 6
    except ValueError:
        interval_hours = 6

    return {
        "name": name,
        "url": url,
        "category": category or "General Tech",
        "scrape_method": method,
        "feed_url": feed_url or None,
        "article_selector": article_selector or None,
        "scrape_interval_hours": interval_hours,
        "is_active": True,
    }


def load_seed_sources(path: Path = SEED_FILE) -> list[dict]:
    """Read + parse every source row from the seed file."""
    if not path.exists():
        logger.warning(f"seed: file not found: {path}")
        return []

    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        parsed = parse_seed_line(line)
        if parsed:
            rows.append(parsed)
    return rows


# Config columns kept in sync with the seed file for existing rows.
SYNC_FIELDS = (
    "url",
    "category",
    "scrape_method",
    "feed_url",
    "article_selector",
    "scrape_interval_hours",
)


async def seed_sources_if_empty(session: AsyncSession) -> int:
    """Sync the sources table with the seed file (idempotent, by name).

    Runs at every startup, so editing the seed file just needs a backend
    restart:
      - new lines are inserted
      - existing rows get their config columns updated to match the file
        (a config change also reactivates a source that was auto-deactivated
        after repeated failures — treat the edit as a fix attempt)
      - rows whose name is no longer in the file are deactivated (the file
        is the single source of truth; there is no create-source API)
    """
    rows = load_seed_sources()
    if not rows:
        return 0

    by_name = {row["name"]: row for row in rows}
    # noload: Source.articles/scrape_jobs are lazy="selectin" — without this
    # the startup sync would pull every article in the DB into memory
    existing = (
        await session.execute(
            select(Source).options(
                noload(Source.articles), noload(Source.scrape_jobs)
            )
        )
    ).scalars().all()

    inserted = updated = deactivated = 0
    for source in existing:
        row = by_name.get(source.name)
        if row is None:
            if source.is_active:
                source.is_active = False
                deactivated += 1
            continue
        changed = False
        for field in SYNC_FIELDS:
            if getattr(source, field) != row[field]:
                setattr(source, field, row[field])
                changed = True
        if changed:
            source.is_active = True
            updated += 1

    existing_names = {source.name for source in existing}
    missing = [row for row in rows if row["name"] not in existing_names]
    session.add_all(Source(**row) for row in missing)
    inserted = len(missing)

    await session.commit()
    if inserted or updated or deactivated:
        logger.info(
            f"seed: inserted {inserted}, updated {updated}, "
            f"deactivated {deactivated} sources"
        )
    return inserted
