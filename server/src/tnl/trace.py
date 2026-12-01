"""Decision traces, the "Why not?" lookup, the missed-item log and screen batch records.

Every explanation here is built from stored rows only; ``why_not`` never makes a request. A
pasted reference is parsed (``tnl.ids.parse_reference``), never fetched. Nothing in this module
commits: the caller owns the transaction.

Known limits, stated so that no screen overstates them:

* Step 1 has no screening and nothing is shown, so ``Status.shown`` is always false and an item
  without a screen result falls out at ``"screen"``.
* ``coverage_gaps`` measures time between *complete* runs (ruling A11). It cannot tell whether
  a gap held the one item that was asked about, only that nothing was read during it.
"""

from __future__ import annotations

import calendar
import random
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from tnl.connectors import CONNECTORS
from tnl.connectors.base import DEFAULT_LOOKBACK_DAYS, SourceError, lookback_of
from tnl.db import Database
from tnl.db.models import (
    SCREEN_PURPOSES,
    VERDICTS,
    DemandEvidence,
    Embedding,
    Item,
    ItemId,
    ItemSource,
    Link,
    MissedItem,
    Observation,
    ScreenBatch,
    ScreenBatchItem,
    ScreenResult,
    Source,
    SourceRun,
    Trace,
)
from tnl.ids import canonical_url, parse_reference
from tnl.registry import is_runnable
from tnl.search import keyword_search

Id = tuple[str, str]

# Id scheme -> registry keys of the sources that carry it. A key with no stored row is skipped.
SCHEME_SOURCES: dict[str, tuple[str, ...]] = {
    "arxiv": ("arxiv",),
    "doi": ("biorxiv", "medrxiv"),
    "github": ("github_releases", "github_issues"),
    "gh_issue": ("github_issues",),
    "gh_release": ("github_releases",),
    "hn": ("hackernews",),
    "ietf": ("ietf_drafts",),
    "nsf_award": ("nsf_awards",),
    "nih_appl": ("nih_reporter",),
    "se": ("stackexchange",),
    "fr": ("federal_register",),
    "cpsc": ("cpsc_recalls",),
    "url": (),
}

SNAPSHOT_FACTOR = 1.5  # a poll a snapshot source missed is lost for good
CURSOR_FACTOR = 3.0  # a cursor source makes up its gap on the next run
CANDIDATE_LIMIT = 5
MAX_GAP_REASONS = 5
NOT_SCREENED = "Not screened yet: screening starts in step 2."
NO_SOURCE = "No source reads this kind of reference yet."
NO_MATCH = "Nothing stored matches this text."
BIORXIV_DOI_PREFIX = "10.1101/"
SOURCE_WAS_RUNNING = "The source was running. This may be a miss: record it."

_ARXIV_MONTH = re.compile(r"^(?:[a-z]+(?:-[a-z]+)*(?:\.[a-z]{2})?/)?(\d{2})(\d{2})")


@dataclass(frozen=True)
class BatchView:
    batch_id: int
    purpose: str
    backend: str
    model: str
    prompt_version: str
    seed: int
    position: int  # of the item the view belongs to, from 0
    neighbours: list[tuple[int, str, int]]  # (item id, title, position), in batch order


@dataclass(frozen=True)
class ScreenView:
    verdict: str
    claim: dict[str, Any]
    at: datetime
    batch: BatchView


@dataclass(frozen=True)
class Status:
    ingested: bool
    embedded: bool
    screened: bool
    shown: bool
    fell_out_at: str | None
    explanation: str


@dataclass(frozen=True)
class TraceView:
    """Holds ORM rows: read them while the session that built the view is open."""

    item: Item
    ids: list[tuple[str, str]]
    sightings: list[tuple[str, datetime]]  # (source key, first seen)
    versions: list[Observation]
    observations: list[Observation]  # latest per (source, kind), versions excluded
    links_out: list[Link]
    links_in: list[Link]
    evidence: list[DemandEvidence]
    screens: list[ScreenView]
    events: list[Trace]
    status: Status


@dataclass(frozen=True)
class WhyNot:
    outcome: str  # "found" | "candidates" | "not_ingested"
    parsed: list[tuple[str, str]]
    traces: list[TraceView]
    candidates: list[tuple[int, str]]
    reasons: list[str]
    mentioned_by: list[tuple[int, str]]  # stored items whose links point at the reference


# --- the trace of one item -------------------------------------------------------------------


def _screens(s: Session, item_id: int) -> list[ScreenView]:
    rows = s.execute(
        select(ScreenResult, ScreenBatch)
        .join(ScreenBatch, ScreenBatch.id == ScreenResult.batch_id)
        .where(ScreenResult.item_id == item_id)
        .order_by(ScreenResult.created_at, ScreenResult.id)
    ).all()
    views: list[ScreenView] = []
    for result, batch in rows:
        members = s.execute(
            select(ScreenBatchItem.item_id, Item.title, ScreenBatchItem.position)
            .join(Item, Item.id == ScreenBatchItem.item_id)
            .where(ScreenBatchItem.batch_id == batch.id)
            .order_by(ScreenBatchItem.position, ScreenBatchItem.item_id)
        ).all()
        position = next(pos for member, _title, pos in members if member == item_id)
        neighbours = [(int(m), str(t), int(p)) for m, t, p in members if m != item_id]
        batch_view = BatchView(
            batch_id=batch.id,
            purpose=batch.purpose,
            backend=batch.backend,
            model=batch.model,
            prompt_version=batch.prompt_version,
            seed=batch.seed,
            position=int(position),
            neighbours=neighbours,
        )
        claim = dict(result.claim) if isinstance(result.claim, Mapping) else {}
        views.append(
            ScreenView(verdict=result.verdict, claim=claim, at=result.created_at, batch=batch_view)
        )
    return views


def _status(embedded: bool, screens: Sequence[ScreenView]) -> Status:
    if not screens:
        return Status(True, embedded, False, False, "screen", NOT_SCREENED)
    latest = screens[-1]
    where = f"batch {latest.batch.batch_id}, {latest.batch.model}"
    if latest.verdict == "no":
        fell_out_at = "screen"
        text = f"Screened out: the latest verdict is no ({where})."
    else:
        fell_out_at = "show"
        text = f"Passed the screen: the latest verdict is {latest.verdict} ({where}). Not shown."
    verdicts = sorted({view.verdict for view in screens})
    if len(verdicts) > 1:
        text += f" The {len(screens)} screens disagree: {', '.join(verdicts)}."
    return Status(True, embedded, True, False, fell_out_at, text)


def build_trace(s: Session, item_id: int) -> TraceView:
    """Everything stored about one item, and where it stands. Raises ``LookupError`` if absent."""
    item = s.get(Item, item_id)
    if item is None:
        raise LookupError(f"no item {item_id}")
    ids = [
        (row.scheme, row.value)
        for row in s.scalars(select(ItemId).where(ItemId.item_id == item_id).order_by(ItemId.id))
    ]
    sightings = [
        (str(key), first_seen)
        for key, first_seen in s.execute(
            select(Source.key, ItemSource.first_seen_at)
            .join(Source, Source.id == ItemSource.source_id)
            .where(ItemSource.item_id == item_id)
            .order_by(ItemSource.first_seen_at, ItemSource.source_id)
        )
    ]
    observed = list(
        s.scalars(
            select(Observation)
            .where(Observation.item_id == item_id)
            .order_by(Observation.observed_at, Observation.id)
        )
    )
    versions = [o for o in observed if o.kind == "version"]
    latest: dict[tuple[int, str], Observation] = {}
    for obs in observed:
        if obs.kind != "version":
            latest[(obs.source_id, obs.kind)] = obs  # a later one replaces an earlier one
    observations = [latest[key] for key in sorted(latest, key=lambda k: (k[1], k[0]))]
    links_out = list(s.scalars(select(Link).where(Link.src_item_id == item_id).order_by(Link.id)))
    links_in = list(s.scalars(select(Link).where(Link.dst_item_id == item_id).order_by(Link.id)))
    evidence = list(
        s.scalars(
            select(DemandEvidence)
            .where(DemandEvidence.item_id == item_id)
            .order_by(DemandEvidence.id)
        )
    )
    events = list(s.scalars(select(Trace).where(Trace.item_id == item_id).order_by(Trace.id)))
    screens = _screens(s, item_id)
    embedded = (
        s.scalar(select(Embedding.item_id).where(Embedding.item_id == item_id).limit(1)) is not None
    )
    return TraceView(
        item=item,
        ids=ids,
        sightings=sightings,
        versions=versions,
        observations=observations,
        links_out=links_out,
        links_in=links_in,
        evidence=evidence,
        screens=screens,
        events=events,
        status=_status(embedded, screens),
    )


# --- coverage --------------------------------------------------------------------------------


def coverage_gaps(
    s: Session,
    source_id: int,
    *,
    now: datetime,
    factor: float | None = None,
    failed_part: str | None = None,
) -> list[tuple[datetime, datetime]]:
    """Intervals between complete runs (A11) longer than ``factor`` times the source's interval.

    The interval from the source's creation to its first success counts, and so does the one
    from the last success to ``now``. With ``factor=None`` a snapshot source uses 1.5 and a
    cursor source 3.0. A run counts at the time it finished (at its start if it has no end).
    ``failed_part``: the warning prefix of one partition (``"repository a/b:"``); a run whose
    error holds it did not cover that partition and does not count.
    """
    source = s.get(Source, source_id)
    if source is None:
        raise LookupError(f"no source {source_id}")
    if factor is None:
        connector = CONNECTORS.get(source.connector)
        factor = SNAPSHOT_FACTOR if getattr(connector, "snapshot", False) else CURSOR_FACTOR
    if factor <= 0:
        raise ValueError(f"factor must be positive, not {factor!r}")
    longest = timedelta(seconds=source.interval_s * factor)
    stmt = select(SourceRun.started_at, SourceRun.finished_at).where(
        SourceRun.source_id == source_id, SourceRun.complete.is_(True)
    )
    if failed_part is not None:
        stmt = stmt.where(or_(SourceRun.error.is_(None), ~_mentions(failed_part)))
    runs = s.execute(stmt).all()
    successes = sorted(finished or started for started, finished in runs)
    points = [source.created_at, *successes, now]
    return [(a, b) for a, b in zip(points, points[1:], strict=False) if b - a > longest]


def _mentions(failed_part: str) -> ColumnElement[bool]:
    """The run's error holds the warning of a failed partition (case does not matter)."""
    return func.lower(SourceRun.error).contains(failed_part.lower(), autoescape=True)


def _partition(source: Source, parsed: Sequence[Id]) -> str | None:
    """The partition of ``source`` a reference belongs to, as the start of its warning.

    GitHub sources warn ``"repository <owner/name>: ..."`` and Stack Exchange ``"site <site>:
    ..."`` for a partition that failed (P8); None when the reference names no partition.
    """
    for scheme, value in parsed:
        if source.connector in ("github_releases", "github_issues"):
            repo = {
                "github": value,
                "gh_release": value.split("@", 1)[0],
                "gh_issue": value.split("#", 1)[0],
            }.get(scheme)
            if repo:
                return f"repository {repo}:"
        if source.connector == "stackexchange" and scheme == "se":
            return f"site {value.split(':', 1)[0]}:"
    return None


def _partition_failures(s: Session, source_id: int, failed_part: str) -> list[SourceRun]:
    """The runs of the source whose error says that partition failed, newest first."""
    stmt = (
        select(SourceRun)
        .where(SourceRun.source_id == source_id, _mentions(failed_part))
        .order_by(SourceRun.started_at.desc(), SourceRun.id.desc())
    )
    return list(s.scalars(stmt))


def _warning_in(error: str, failed_part: str) -> str:
    """The partition's own warning out of a run's joined error text."""
    for part in error.split("; "):
        if part.lower().startswith(failed_part.lower()):
            return part[len(failed_part) :].strip()
    return error


def _lookback(source: Source) -> timedelta:
    try:
        config = source.config if isinstance(source.config, Mapping) else {}
        return lookback_of(config)
    except SourceError:
        return timedelta(days=DEFAULT_LOOKBACK_DAYS)


def _has_complete_run(s: Session, source_id: int, *, failed_part: str | None = None) -> bool:
    stmt = select(SourceRun.id).where(
        SourceRun.source_id == source_id, SourceRun.complete.is_(True)
    )
    if failed_part is not None:
        stmt = stmt.where(or_(SourceRun.error.is_(None), ~_mentions(failed_part)))
    return s.scalar(stmt.limit(1)) is not None


def _intake_start(s: Session, source: Source) -> datetime | None:
    """When the source's intake began (A10), or None while it has no complete run.

    The first complete run has a null ``window_from`` when no cursor existed: intake began at
    its start minus ``first_lookback_days``. When it already had a cursor (an earlier run was
    cut short), intake began where the earliest run without a cursor began.
    """
    first = s.scalars(
        select(SourceRun)
        .where(SourceRun.source_id == source.id, SourceRun.complete.is_(True))
        .order_by(SourceRun.started_at, SourceRun.id)
        .limit(1)
    ).first()
    if first is None:
        return None
    begun = first.started_at
    if first.window_from is not None:
        earlier = s.scalars(
            select(SourceRun)
            .where(
                SourceRun.source_id == source.id,
                SourceRun.window_from.is_(None),
                SourceRun.started_at <= first.started_at,
            )
            .order_by(SourceRun.started_at, SourceRun.id)
            .limit(1)
        ).first()
        if earlier is not None:
            begun = earlier.started_at
    return begun - _lookback(source)


def _arxiv_month(value: str) -> tuple[int, int] | None:
    found = _ARXIV_MONTH.match(value)
    if found is None:
        return None
    yy, mm = int(found.group(1)), int(found.group(2))
    return (1900 + yy if yy >= 91 else 2000 + yy), mm


# --- "Why not?" ------------------------------------------------------------------------------


def _stamp(at: datetime) -> str:
    return at.strftime("%Y-%m-%d %H:%M UTC")


def _find_items(s: Session, parsed: Sequence[Id], reference: str) -> list[int]:
    """Items that any id of ``parsed`` names, or whose page URL the reference is."""
    found: set[int] = set()
    if parsed:
        match = or_(*(and_(ItemId.scheme == sc, ItemId.value == v) for sc, v in parsed))
        found.update(s.scalars(select(ItemId.item_id).where(match)))
    urls = {u for u in (reference.strip(), canonical_url(reference)) if u}
    if urls and re.match(r"^https?://", reference.strip(), re.IGNORECASE):
        found.update(s.scalars(select(Item.id).where(Item.url.in_(urls))))
    return sorted(found)


def _host_of(reference: str) -> str | None:
    text = reference.strip()
    if re.search(r"\s", text):
        return None
    if not re.match(r"^https?://", text, re.IGNORECASE):
        text = f"https://{text}"
    canonical = canonical_url(text)
    host = urlsplit(canonical).hostname if canonical else None
    return host.lower().removeprefix("www.") if host else None


def _scheme_keys(parsed: Sequence[Id]) -> list[str]:
    """Registry keys of the sources that carry the parsed ids' schemes.

    Only bioRxiv and medRxiv carry DOIs, and only those of prefix 10.1101; any other DOI
    names no source.
    """
    keys: list[str] = []
    for scheme, value in parsed:
        if scheme == "doi" and not value.startswith(BIORXIV_DOI_PREFIX):
            continue
        keys.extend(SCHEME_SOURCES.get(scheme, ()))
    return list(dict.fromkeys(keys))


def _candidate_sources(s: Session, reference: str, parsed: Sequence[Id]) -> list[Source]:
    """The sources that may have carried the reference.

    The sources whose ``hosts`` hold the URL's host come first; when the ids' schemes name some
    of them, only those stay. When they name none of them but name other sources (a resolver
    such as doi.org), those other sources are used; when they name no source, the host's stay.
    The schemes decide alone when no host matched. A key with no stored row is skipped.
    """
    sources = list(s.scalars(select(Source).order_by(Source.id)))
    by_key = {source.key: source for source in sources}
    host = _host_of(reference)
    by_host: list[Source] = []
    if host is not None:
        for source in sources:
            hosts = source.hosts if isinstance(source.hosts, list) else []
            if host in {str(h).lower().removeprefix("www.") for h in hosts}:
                by_host.append(source)
    by_scheme = [by_key[key] for key in _scheme_keys(parsed) if key in by_key]
    if not by_host:
        return by_scheme
    named = {source.key for source in by_scheme}
    return [source for source in by_host if source.key in named] or by_scheme or by_host


def _source_reasons(
    s: Session, source: Source, parsed: Sequence[Id], *, now: datetime
) -> list[str]:
    name = source.name
    reasons: list[str] = []
    runnable = is_runnable(source)
    if not runnable:
        detail = f": {source.state_reason}" if source.state_reason else ""
        reasons.append(f"{name} is {source.state}{detail}.")
    arxiv_id = next((value for scheme, value in parsed if scheme == "arxiv"), None)
    if source.key == "arxiv" and arxiv_id is not None:
        began = _intake_start(s, source)
        month = _arxiv_month(arxiv_id)
        if began is not None and month is not None and month < (began.year, began.month):
            label = f"{calendar.month_name[began.month]} {began.year}"
            reasons.append(f"{name}: Submitted before intake began in {label}.")
            return reasons  # the id is older than anything the source was asked to read
    if not runnable:
        return reasons
    part = _partition(source, parsed)
    failures = _partition_failures(s, source.id, part) if part else []
    if part and failures:
        # Final review, finding 19: the runs in which this partition failed do not cover it,
        # however well its siblings were read.
        label = part.rstrip(":")
        last = failures[0]
        reasons.append(
            f"{name}: {label} failed in {len(failures)} runs, the last at "
            f"{_stamp(last.started_at)}: {_warning_in(last.error or '', part)}"
        )
        gaps = coverage_gaps(s, source.id, now=now, failed_part=part)
        if not _has_complete_run(s, source.id, failed_part=part):
            gaps = [(source.created_at, now)]
        shown = gaps[-MAX_GAP_REASONS:]
        for start, end in shown:
            reasons.append(
                f"{name}: No successful run that read {label} between {_stamp(start)} "
                f"and {_stamp(end)}."
            )
        if len(gaps) > len(shown):
            reasons.append(f"{name}: {len(gaps) - len(shown)} earlier gaps are not listed.")
        return reasons
    if not _has_complete_run(s, source.id):
        # coverage_gaps keeps its length rule; a source that never finished a run is a gap
        # whatever its length, because nothing it holds was read.
        reasons.append(
            f"{name}: No successful run between {_stamp(source.created_at)} and {_stamp(now)}."
        )
        return reasons
    gaps = coverage_gaps(s, source.id, now=now)
    shown = gaps[-MAX_GAP_REASONS:]
    for start, end in shown:
        reasons.append(f"{name}: No successful run between {_stamp(start)} and {_stamp(end)}.")
    if len(gaps) > len(shown):
        reasons.append(f"{name}: {len(gaps) - len(shown)} earlier gaps are not listed.")
    if not gaps:
        reasons.append(f"{name}: {SOURCE_WAS_RUNNING}")
    return reasons


def _mentioned_by(s: Session, parsed: Sequence[Id]) -> list[tuple[int, str]]:
    if not parsed:
        return []
    match = or_(*(and_(Link.dst_scheme == sc, Link.dst_value == v) for sc, v in parsed))
    rows = s.execute(
        select(Link.src_item_id, Item.title)
        .join(Item, Item.id == Link.src_item_id)
        .where(match)
        .order_by(Link.src_item_id, Link.id)
    ).all()
    return list(dict.fromkeys((int(item_id), str(title)) for item_id, title in rows))


def why_not(db: Database, s: Session, reference: str, *, now: datetime) -> WhyNot:
    """Whether a pasted reference is stored, and if not, what local data says about why.

    Makes no request: the reference is parsed and compared with what is stored. ``db`` is part
    of the interface the API calls; every read goes through ``s``.
    """
    parsed = parse_reference(reference)
    if not parsed:
        matches = keyword_search(s, reference, limit=CANDIDATE_LIMIT)
        if not matches:
            return WhyNot("not_ingested", [], [], [], [NO_MATCH], [])
        titles = dict(s.execute(select(Item.id, Item.title).where(Item.id.in_(matches))).all())
        candidates = [(item_id, str(titles[item_id])) for item_id in matches]
        return WhyNot("candidates", [], [], candidates, [], [])
    item_ids = _find_items(s, parsed, reference)
    if item_ids:
        traces = [build_trace(s, item_id) for item_id in item_ids]
        return WhyNot("found", list(parsed), traces, [], [], [])
    sources = _candidate_sources(s, reference, parsed)
    reasons = [NO_SOURCE] if not sources else []
    for source in sources:
        reasons.extend(_source_reasons(s, source, parsed, now=now))
    return WhyNot("not_ingested", list(parsed), [], [], reasons, _mentioned_by(s, parsed))


def record_missed(s: Session, reference: str, note: str, *, now: datetime) -> int:
    """Store a reference the owner says should have been found; returns the row id.

    The failing stage is ``"ingest"`` when nothing stored matches, else the stage where the
    (first) matching item fell out.
    """
    text = reference.strip()
    if not text:
        raise ValueError("a missed item needs a reference")
    parsed = parse_reference(text)
    item_ids = _find_items(s, parsed, text)
    stage = "ingest"
    if item_ids:
        stage = build_trace(s, item_ids[0]).status.fell_out_at or "show"
    scheme, value = parsed[0] if parsed else (None, None)
    row = MissedItem(
        reference=text, scheme=scheme, value=value, note=note, noted_at=now, failing_stage=stage
    )
    s.add(row)
    s.flush()
    return row.id


# --- screen batches --------------------------------------------------------------------------


def record_batch(
    s: Session,
    item_ids: Sequence[int],
    *,
    purpose: str,
    backend: str,
    model: str,
    prompt_version: str,
    schema_version: str,
    seed: int,
    now: datetime,
    job_id: int | None = None,
) -> int:
    """Store a batch: the ids shuffled with ``random.Random(seed)``, each at its position.

    A retry given only the batch id screens the same neighbours in the same order.
    """
    if purpose not in SCREEN_PURPOSES:
        raise ValueError(f"purpose {purpose!r} is not one of {SCREEN_PURPOSES}")
    order = list(item_ids)
    if not order:
        raise ValueError("a batch needs at least one item")
    if len(set(order)) != len(order):
        raise ValueError("an item is listed twice in the batch")
    known = set(s.scalars(select(Item.id).where(Item.id.in_(order))))
    if missing := sorted(set(order) - known):
        raise ValueError(f"no such items: {missing}")
    random.Random(seed).shuffle(order)
    batch = ScreenBatch(
        purpose=purpose,
        backend=backend,
        model=model,
        prompt_version=prompt_version,
        schema_version=schema_version,
        seed=seed,
        created_at=now,
        job_id=job_id,
        llm_call_id=None,
    )
    s.add(batch)
    s.flush()
    for position, item_id in enumerate(order):
        s.add(ScreenBatchItem(batch_id=batch.id, item_id=item_id, position=position))
    s.flush()
    return batch.id


def record_screen_results(
    s: Session,
    batch_id: int,
    results: Mapping[int, tuple[str, dict[str, Any]]],
    *,
    now: datetime,
) -> None:
    """One ``screen_results`` row and one ``screen / verdict`` trace row per item.

    Refuses, before writing anything, an id that is not a member of the batch, an unknown
    verdict, and an item that already has a result in this batch (nothing is overwritten).
    """
    batch = s.get(ScreenBatch, batch_id)
    if batch is None:
        raise LookupError(f"no batch {batch_id}")
    members = set(
        s.scalars(select(ScreenBatchItem.item_id).where(ScreenBatchItem.batch_id == batch_id))
    )
    strangers = sorted(set(results) - members)
    if strangers:
        raise ValueError(f"items {strangers} are not members of batch {batch_id}")
    for verdict, _claim in results.values():
        if verdict not in VERDICTS:
            raise ValueError(f"verdict {verdict!r} is not one of {VERDICTS}")
    done = set(
        s.scalars(
            select(ScreenResult.item_id).where(
                ScreenResult.batch_id == batch_id, ScreenResult.item_id.in_(list(results))
            )
        )
    )
    if done:
        raise ValueError(f"items {sorted(done)} already have a result in batch {batch_id}")
    for item_id, (verdict, claim) in results.items():
        s.add(
            ScreenResult(
                batch_id=batch_id, item_id=item_id, verdict=verdict, claim=claim, created_at=now
            )
        )
        s.add(
            Trace(
                item_id=item_id,
                at=now,
                stage="screen",
                event="verdict",
                channel=None,
                detail={
                    "verdict": verdict,
                    "purpose": batch.purpose,
                    "model": batch.model,
                    "prompt_version": batch.prompt_version,
                },
                job_id=batch.job_id,
                batch_id=batch_id,
            )
        )
    s.flush()
