"""
Source seed rows — parse the pipe-delimited source list.

The seed file has one source per line:

    name | url | category | scrape_method | feed_url | article_selector | interval_hours

Lines starting with '#' and blank lines are skipped.
"""

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

VALID_METHODS = {"rss", "html", "playwright"}


def parse_seed_line(line: str) -> dict[str, Any] | None:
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
        logger.warning(f"seed: skipping malformed line ({len(parts)} fields): {line[:80]}")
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


def load_seed_sources(path: Path) -> list[dict[str, Any]]:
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
