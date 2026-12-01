"""The source registry: ``data/sources.toml`` read into entries and synced into ``sources``.

The file wins for what describes a source (name, role, connector, config, interval, note,
hosts). The owner's own choice (``owner_state``: paused or retired) is never changed by a
sync, and neither are the positions (``cursor``, ``resume``). The effective ``state`` is
computed by :func:`entry_state`; :func:`effective_state` does the same for one stored row.
"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields
from datetime import datetime
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from tnl.config import Settings
from tnl.connectors import CONNECTORS
from tnl.db.models import ROLES, Source
from tnl.scrapers.seed import load_seed_sources

RUNNABLE_STATES = ("active", "trial")
REMOVED = "removed from the registry file"
SELFTEST_VARIABLE = "TNL_SELFTEST"

_KEY = re.compile(r"^[a-z0-9_]+$")
_FIELDS = frozenset(
    {
        "key", "name", "role", "connector", "interval_hours", "hosts", "needs", "blocked",
        "planned", "trial", "note", "config",
    }
)  # fmt: skip
_SETTINGS_FIELDS = frozenset(f.name for f in fields(Settings))


@dataclass(frozen=True)
class SourceEntry:
    key: str
    name: str
    role: str
    connector: str
    interval_s: int
    config: dict[str, Any]
    needs: str | None = None  # "key:<settings field>" or "contact"
    blocked: str | None = None
    planned: str | None = None
    trial: bool = False
    note: str = ""
    hosts: tuple[str, ...] = field(default=())  # page hosts of this source, for "Why not?"


SELFTEST_ENTRY = SourceEntry(
    key="selftest",
    name="Selftest",
    role="technology",
    connector="selftest",
    interval_s=24 * 3600,
    config={"pages": 30, "per_page": 20, "sleep_s": 0.1},
    note="test source; present only while TNL_SELFTEST=1",
    hosts=("selftest.invalid",),
)


def _text(row: Mapping[str, Any], name: str, where: str, *, required: bool) -> str | None:
    value = row.get(name)
    if value is None:
        if required:
            raise ValueError(f"{where}: {name} is missing")
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}: {name} must be a non-empty string")
    return value.strip()


def _entry(row: Mapping[str, Any], where: str) -> SourceEntry:
    unknown = sorted(set(row) - _FIELDS)
    if unknown:
        raise ValueError(f"{where}: unknown fields {', '.join(unknown)}")
    key = _text(row, "key", where, required=True)
    assert key is not None
    where = f"{where} ({key})"
    if not _KEY.match(key):
        raise ValueError(f"{where}: a key is lower-case letters, digits and _")
    role = _text(row, "role", where, required=True)
    if role not in ROLES:
        raise ValueError(f"{where}: role must be one of {', '.join(ROLES)}")
    hours = row.get("interval_hours")
    if isinstance(hours, bool) or not isinstance(hours, int | float) or not hours > 0:
        raise ValueError(f"{where}: interval_hours must be a positive number")
    hosts = row.get("hosts")
    if (
        not isinstance(hosts, list)
        or not hosts
        or not all(isinstance(h, str) and h.strip() and "/" not in h for h in hosts)
    ):
        raise ValueError(f"{where}: hosts must list at least one host name")
    needs = _text(row, "needs", where, required=False)
    if needs is not None and needs != "contact":
        wanted = needs.removeprefix("key:")
        if not needs.startswith("key:") or wanted not in _SETTINGS_FIELDS:
            raise ValueError(f"{where}: needs {needs!r} is neither contact nor key:<setting>")
    trial = row.get("trial", False)
    config = row.get("config", {})
    if not isinstance(trial, bool) or not isinstance(config, dict):
        raise ValueError(f"{where}: trial must be true or false and config a table")
    note = row.get("note", "")
    if not isinstance(note, str):
        raise ValueError(f"{where}: note must be a string")
    return SourceEntry(
        key=key,
        name=_text(row, "name", where, required=True) or key,
        role=role,
        connector=_text(row, "connector", where, required=True) or key,
        interval_s=round(hours * 3600),
        config=config,
        needs=needs,
        blocked=_text(row, "blocked", where, required=False),
        planned=_text(row, "planned", where, required=False),
        trial=trial,
        note=note,
        hosts=tuple(h.strip().lower() for h in hosts),
    )


def outlet_entries(path: Path) -> list[SourceEntry]:
    """The attention panel: one ``scraper`` source per row of the legacy pipe file ``path``.

    A row that does not parse is an error, never a missing outlet.
    """
    rows = load_seed_sources(path)
    wanted = sum(
        1
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    )
    if len(rows) != wanted:
        raise ValueError(f"{path}: {wanted - len(rows)} rows do not parse")
    entries: list[SourceEntry] = []
    for row in rows:
        config: dict[str, Any] = {
            "scrape_method": row["scrape_method"],
            "url": row["url"],
            "category": row["category"],
            "fetch_full_content": False,
        }
        for name in ("feed_url", "article_selector"):
            if row[name]:
                config[name] = row[name]
        hosts = [urlsplit(row[name]).hostname for name in ("url", "feed_url") if row[name]]
        entries.append(
            SourceEntry(
                key="outlet_" + re.sub(r"[^a-z0-9]", "_", row["name"].lower()),
                name=row["name"],
                role="attention",
                connector="scraper",
                interval_s=row["scrape_interval_hours"] * 3600,
                config=config,
                hosts=tuple(dict.fromkeys(h.lower() for h in hosts if h)),
            )
        )
    return entries


def load_registry(
    path: Path | None = None, *, outlets_path: Path | None = None
) -> list[SourceEntry]:
    """The entries of ``path`` (default: the packaged ``sources.toml``).

    The attention panel (``outlets.txt``) is added when ``path`` is the default, or when
    ``outlets_path`` names a file. With ``TNL_SELFTEST=1`` in the environment the ``selftest``
    entry is added.
    """
    if path is None:
        text = files("tnl.data").joinpath("sources.toml").read_text(encoding="utf-8")
        where = "sources.toml"
    else:
        text = path.read_text(encoding="utf-8")
        where = str(path)
    data = tomllib.loads(text)
    rows = data.get("source", [])
    if set(data) - {"source"} or not isinstance(rows, list):
        raise ValueError(f"{where}: only [[source]] tables are allowed")
    entries = [_entry(row, f"{where}: source {n + 1}") for n, row in enumerate(rows)]
    if outlets_path is not None:
        entries.extend(outlet_entries(outlets_path))
    elif path is None:
        with as_file(files("tnl.data").joinpath("outlets.txt")) as packaged:
            entries.extend(outlet_entries(packaged))
    if os.environ.get(SELFTEST_VARIABLE) == "1" and SELFTEST_ENTRY.key not in {
        e.key for e in entries
    }:
        entries.append(SELFTEST_ENTRY)
    _require_unique(entries, where)
    return entries


def _require_unique(entries: Sequence[SourceEntry], where: str) -> None:
    keys = [e.key for e in entries]
    repeated = sorted({k for k in keys if keys.count(k) > 1})
    if repeated:
        raise ValueError(f"{where}: keys given more than once: {', '.join(repeated)}")


def entry_state(
    entry: SourceEntry, owner_state: str | None, settings: Settings
) -> tuple[str, str | None]:
    """(state, reason) of a source; the first rule that matches wins.

    The reason is set for every state that is not runnable and is None otherwise.
    """
    if entry.blocked:
        return "blocked", entry.blocked
    if entry.needs is not None:
        if entry.needs.startswith("key:"):
            name = entry.needs.removeprefix("key:")
            if not getattr(settings, name, None):
                return "needs_key", name
        elif entry.needs == "contact" and not settings.contact_email:
            return "needs_contact", "no contact address"
    if entry.planned:
        return "planned", entry.planned
    if entry.connector not in CONNECTORS:
        return "planned", "connector not built"
    if owner_state == "paused":
        return "paused", "paused by the owner"
    if owner_state == "retired":
        return "retired", "retired by the owner"
    return ("trial" if entry.trial else "active"), None


def effective_state(
    source: Source, settings: Settings, *, entries: Sequence[SourceEntry] | None = None
) -> tuple[str, str | None]:
    """(state, reason) of one stored row, from its registry entry and its ``owner_state``.

    ``entries`` defaults to :func:`load_registry`. A row whose key is not among them is
    retired. The caller writes the result (Task 19 does so when the owner pauses or resumes).
    """
    pool = load_registry() if entries is None else entries
    entry = next((e for e in pool if e.key == source.key), None)
    if entry is None:
        return "retired", REMOVED
    return entry_state(entry, source.owner_state, settings)


def sync_registry(
    s: Session, entries: Sequence[SourceEntry], settings: Settings, *, now: datetime
) -> None:
    """Upsert ``entries`` by key and retire every row whose key is gone; never commits."""
    _require_unique(entries, "sync_registry")
    existing = {row.key: row for row in s.scalars(select(Source))}
    for entry in entries:
        row = existing.get(entry.key)
        if row is None:
            row = Source(
                key=entry.key,
                created_at=now,
                cursor=None,
                resume=None,
                consecutive_failures=0,
                owner_state=None,
            )
            s.add(row)
        row.name = entry.name
        row.role = entry.role
        row.connector = entry.connector
        row.config = dict(entry.config)
        row.interval_s = entry.interval_s
        row.note = entry.note
        row.hosts = list(entry.hosts)
        row.state, row.state_reason = entry_state(entry, row.owner_state, settings)
    wanted = {entry.key for entry in entries}
    for key, row in existing.items():
        if key not in wanted:
            row.state, row.state_reason = "retired", REMOVED
    s.flush()


def is_runnable(source: Source) -> bool:
    """Whether the stored state lets the source run (active or trial)."""
    return source.state in RUNNABLE_STATES
