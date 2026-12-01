"""The ingest pipeline: a connector's page becomes items, or rows kept as rejected.

:func:`store_page` writes one page in the caller's transaction and never commits: the
records, the rejected rows, the source's cursor and resume and the page's validators land
together or not at all. The rules it follows are numbered as in the plan (Task 7, ``store_page``
rules 1 to 10, rule 3 as refined by ruling A8 and rule 2 by ruling A9).

No record can make the page fail on a key of the schema: a record is matched to its item by
(source, external id) first, ids that belong to another item are never moved, and a second
record of one source that shares an id with the first becomes an item of its own (A8).
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import unicodedata
import zlib
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, cast
from urllib.parse import quote, quote_plus, urlsplit

from sqlalchemy import CursorResult, and_, or_, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import Session

from tnl import events
from tnl.db.models import (
    EVIDENCE_KINDS,
    DemandEvidence,
    HttpCache,
    Item,
    ItemId,
    ItemSource,
    Link,
    Observation,
    RejectedRecord,
    Source,
    Trace,
)
from tnl.fetch.client import redact
from tnl.ids import canonical_url, expand_ids, normalize_id

# At most this many new item ids travel in one ``items.stored`` event.
MAX_EVENT_IDS = 20
# Longer values are cut where they are stored as text a person reads (trace details, reasons).
MAX_DETAIL_CHARS = 500
MAX_REASON_CHARS = 2000

Id = tuple[str, str]
_SURROGATE = re.compile("[\ud800-\udfff]")


def _require_aware(value: datetime | None, name: str) -> None:
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError(f"{name} must be timezone-aware, not {value!r}")


@dataclass(frozen=True)
class Obs:
    kind: str
    value_num: float | None = None
    value: Any = None
    observed_at: datetime | None = None
    only_on_change: bool = False

    def __post_init__(self) -> None:
        _require_aware(self.observed_at, "observed_at")
        try:
            json.dumps(self.value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"observation {self.kind}: value is not JSON") from exc


@dataclass(frozen=True)
class Evidence:
    quote: str
    author_key: str | None = None
    kind: str = "statement"

    def __post_init__(self) -> None:
        if self.kind not in EVIDENCE_KINDS:
            raise ValueError(f"evidence kind {self.kind!r} is not one of {EVIDENCE_KINDS}")


@dataclass(frozen=True)
class RawRecord:
    external_id: str
    kind: str
    url: str
    title: str
    body: str = ""
    authors: tuple[str, ...] = ()
    published_at: datetime | None = None
    ids: tuple[tuple[str, str], ...] = ()  # identities of this work
    links: tuple[tuple[str, str, str], ...] = ()  # (rel, scheme, value) to other works
    observations: tuple[Obs, ...] = ()
    version: str | None = None
    evidence: Evidence | None = None  # problem-side records
    raw: Mapping[str, Any] | None = None

    def __post_init__(self) -> None:
        # A naive time would fail at the database and roll back the whole page; refused here,
        # it becomes one rejected row through convert_rows.
        _require_aware(self.published_at, "published_at")


@dataclass(frozen=True)
class Rejected:
    """A row that could not become a record, kept whole."""

    reason: str
    raw: Mapping[str, Any]


@dataclass(frozen=True)
class Page:
    records: Sequence[RawRecord] = ()
    rejected: Sequence[Rejected] = ()
    cursor: Mapping[str, Any] | None = None  # None: unchanged. Otherwise the WHOLE new cursor
    resume: Mapping[str, Any] | None = None  # where the run goes on; None on the run's last page
    available: int | None = None
    warnings: tuple[str, ...] = ()
    validators: tuple[tuple[str, str | None, str | None], ...] = ()  # (url, ETag, Last-Modified)


@dataclass(frozen=True)
class StoreResult:
    new: int
    seen_again: int
    versions: int
    rejected: int  # rejected rows stored by this call; one already stored is not counted (A9)
    item_ids: tuple[int, ...]  # the item of every stored record, in page order, once each
    # True when the page had rows and none of its records could be stored: its rejected rows
    # are kept, but its cursor, resume and validators are not written.
    held: bool = False


# --- canonical JSON -------------------------------------------------------------------------


def _json_default(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, set | frozenset):
        return sorted(value, key=str)
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return str(value)  # never fails: a record that cannot be serialised is still kept


def canonical_json(value: Any) -> str:
    """Compact JSON with sorted keys: what a raw record is stored and hashed as.

    ASCII-escaped, so that a lone surrogate (which JSON may carry and Python accepts) stays an
    escape: the text always encodes as UTF-8 and reads back to the same value.
    """
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=_json_default
    )


def _plain(value: Any) -> Any:
    """``value`` as plain JSON types (dicts, lists), as it reads back from the database."""
    return None if value is None else json.loads(canonical_json(value))


def _pack(text: str) -> bytes:
    return zlib.compress(text.encode("utf-8"))


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe(text: str) -> str:
    """``text`` with every lone surrogate replaced by U+FFFD: SQLite stores only UTF-8."""
    return _SURROGATE.sub("\ufffd", text)


_ESCAPE = re.compile(r"%[0-9A-F]{2}")
# A configured value shorter than this is not looked for: it would match ordinary text.
MIN_SECRET_CHARS = 8

Secrets = re.Pattern[str] | None


def _secret_pattern(secrets: Collection[str]) -> Secrets:
    """Each secret of at least ``MIN_SECRET_CHARS``, as written and URL-encoded (upper- and
    lower-case escapes), matched only whole: not inside a longer run of letters and digits."""
    forms: set[str] = set()
    for secret in secrets:
        if not secret or len(secret) < MIN_SECRET_CHARS:
            continue
        for form in (secret, quote(secret, safe=""), quote_plus(secret)):
            forms.add(form)
            forms.add(_ESCAPE.sub(lambda m: m.group().lower(), form))
    if not forms:
        return None
    either = "|".join(re.escape(f) for f in sorted(forms, key=len, reverse=True))
    return re.compile(rf"(?<![A-Za-z0-9])(?:{either})(?![A-Za-z0-9])")


def _hide(text: str, secrets: Secrets) -> str:
    return text if secrets is None else secrets.sub("***", text)


def _mask(text: str, secrets: Collection[str] = ()) -> str:
    """``text`` without secret query values and without any of ``secrets`` (keys, address),
    written plainly or URL-encoded."""
    return _hide(redact(text), _secret_pattern(secrets))


def _scrub_value(value: Any, secrets: Secrets, *, query: bool) -> Any:
    """``value`` with every whole secret hidden in each string it holds, at any depth.

    ``query``: also hide the values of secret query parameters (:func:`redact`); used for raw
    rows and validator URLs only, never for an id or a position.
    """
    if isinstance(value, str):
        return _hide(redact(value) if query else value, secrets)
    if isinstance(value, Mapping):
        return {
            _scrub_value(k, secrets, query=query): _scrub_value(v, secrets, query=query)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_scrub_value(v, secrets, query=query) for v in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(v, secrets, query=query) for v in value)
    return value


def _holds(value: Any, secrets: Secrets) -> bool:
    """Whether a whole secret occurs in any string ``value`` holds, at any depth."""
    if secrets is None:
        return False
    if isinstance(value, str):
        return secrets.search(value) is not None
    if isinstance(value, Mapping):
        return any(_holds(k, secrets) or _holds(v, secrets) for k, v in value.items())
    if isinstance(value, list | tuple):
        return any(_holds(v, secrets) for v in value)
    return False


def _scrub_record(record: RawRecord, secrets: Secrets) -> RawRecord | Rejected:
    """The record with whole secrets hidden in its text; a ``Rejected`` when an identifier
    (external id, URL, ids, link targets) holds one: an id is never rewritten, for two ids
    could then become one."""
    if _holds((record.external_id, record.url, record.ids, record.links), secrets):
        raw = _scrub_value(_raw_of(record), secrets, query=True)
        return Rejected("an identifier of the record holds a configured secret", raw)

    def text(value: Any) -> Any:
        return _scrub_value(value, secrets, query=False)

    return dataclasses.replace(
        record,
        title=text(record.title),
        body=text(record.body),
        authors=text(record.authors),
        observations=tuple(
            dataclasses.replace(o, value=text(o.value)) for o in record.observations
        ),
        version=text(record.version),
        evidence=None
        if record.evidence is None
        else dataclasses.replace(
            record.evidence,
            quote=text(record.evidence.quote),
            author_key=text(record.evidence.author_key),
        ),
        raw=None if record.raw is None else _scrub_value(record.raw, secrets, query=True),
    )


def _scrub_page(page: Page, secrets: Collection[str]) -> Page:
    """The page as it may be stored (final review and targeted round, finding 10).

    Whole configured secrets (keys and the contact address, plain or URL-encoded, at least
    ``MIN_SECRET_CHARS`` long) are hidden in each record's text, version, observations,
    evidence and raw row, in rejected rows and in validators; secret query values are hidden
    in raw rows and validator URLs. Ids and positions are never rewritten: a record whose
    identifier holds a secret becomes a rejected row, and a cursor or resume that holds one
    fails the page (``ValueError``), so that it is neither stored nor broken.
    """
    pattern = _secret_pattern(secrets)
    if _holds(page.cursor, pattern) or _holds(page.resume, pattern):
        raise ValueError("the page's cursor or resume holds a configured secret")
    records: list[RawRecord] = []
    rejected: list[Rejected] = []
    for record in page.records:
        try:
            scrubbed = _scrub_record(record, pattern)
        except Exception as exc:
            reason = f"unreadable record: {type(exc).__name__}: {exc}"
            scrubbed = Rejected(reason, _scrub_value(_raw_of(record), pattern, query=True))
        if isinstance(scrubbed, Rejected):
            rejected.append(scrubbed)
        else:
            records.append(scrubbed)
    rejected.extend(
        Rejected(row.reason, _scrub_value(row.raw, pattern, query=True)) for row in page.rejected
    )
    return dataclasses.replace(
        page,
        records=tuple(records),
        rejected=tuple(rejected),
        validators=tuple(
            (
                _scrub_value(link, pattern, query=True),
                _scrub_value(etag, pattern, query=False),
                _scrub_value(modified, pattern, query=False),
            )
            for link, etag, modified in page.validators
        ),
    )


def _clip(text: str, limit: int = MAX_DETAIL_CHARS, secrets: Collection[str] = ()) -> str:
    text = _safe(_mask(text, secrets))
    return text if len(text) <= limit else text[: limit - 1] + "…"


# --- rule 1: cleaning -----------------------------------------------------------------------


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", _safe(text))


@dataclass
class _Clean:
    record: RawRecord
    external_id: str
    title: str
    body: str
    url: str
    hash: str
    ids: list[Id]
    links: list[tuple[str, str, str]]
    invalid: list[dict[str, Any]]
    raw: str  # canonical JSON of the raw record


def _raw_of(record: RawRecord) -> Any:
    if record.raw is not None:
        return record.raw
    try:
        fields = dataclasses.asdict(record)
    except Exception:
        return {"record": repr(record)}
    fields.pop("raw")
    return fields


def _clean(record: RawRecord) -> _Clean | Rejected:
    """Rule 1: the cleaned record, or a ``Rejected`` holding the whole record.

    A record whose fields cannot be read at all (an id that is not a pair, say) is rejected
    too: it must not fail the store and roll back the rest of its page.
    """
    try:
        return _clean_fields(record)
    except Exception as exc:
        reason = f"unreadable record: {type(exc).__name__}: {exc}"
        return Rejected(reason, _raw_of(record))


def _clean_fields(record: RawRecord) -> _Clean | Rejected:
    external_id = _nfc(str(record.external_id)).strip()
    title = " ".join(_nfc(str(record.title)).split())
    if not external_id:
        return Rejected("empty external_id", _raw_of(record))
    if not title:
        return Rejected("empty title", _raw_of(record))
    body = _nfc(str(record.body or "")).strip()
    url = _safe(str(record.url)).strip()

    invalid: list[dict[str, Any]] = []
    valid: list[Id] = []
    for scheme, value in record.ids:
        normal = normalize_id(scheme, _safe(value)) if isinstance(value, str) else None
        if normal is None:
            invalid.append({"scheme": scheme, "value": _clip(str(value)), "link": False})
        else:
            valid.append((scheme, normal))
    ids = expand_ids(valid)
    page_url = canonical_url(url)
    if page_url is None:
        invalid.append({"scheme": "url", "value": _clip(url), "link": False})
    elif ("url", page_url) not in ids:
        ids.append(("url", page_url))

    links: list[tuple[str, str, str]] = []
    for given_rel, scheme, value in record.links:
        rel = _safe(str(given_rel))
        normal = normalize_id(scheme, _safe(value)) if isinstance(value, str) else None
        if normal is None:
            invalid.append({"scheme": scheme, "value": _clip(str(value)), "link": True, "rel": rel})
        else:
            # A target that is an arXiv work under its DOI (10.48550/arxiv.<id>) is stored as
            # the arXiv id, which every such item carries; other targets are kept as given.
            for alias_scheme, alias in expand_ids([(scheme, normal)]):
                if alias_scheme == "arxiv" and scheme != "arxiv":
                    scheme, normal = alias_scheme, alias
            if (rel, scheme, normal) not in links:
                links.append((rel, scheme, normal))

    return _Clean(
        record=record,
        external_id=external_id,
        title=title,
        body=body,
        url=url,
        hash=_sha256(f"{title}\n{body}"),
        ids=ids,
        links=links,
        invalid=invalid,
        raw=canonical_json(_raw_of(record)),
    )


def rejects_every_row(page: Page) -> bool:
    """True when the page has rows and every one of them is rejected (``run_source`` rule 4).

    An empty page is not this case.
    """
    if not page.records and not page.rejected:
        return False
    return all(isinstance(_clean(record), Rejected) for record in page.records)


# --- rule 2: rejected rows ------------------------------------------------------------------


def _store_rejected(
    s: Session,
    source: Source,
    rows: Iterable[Rejected],
    *,
    now: datetime,
    run_id: int | None,
    secrets: Collection[str] = (),
) -> int:
    """Keep each row whole; a row whose (source, raw_hash) is stored already is skipped (A9)."""
    stored = 0
    for row in rows:
        text = canonical_json(row.raw)
        stmt = (
            insert(RejectedRecord)
            .values(
                source_id=source.id,
                run_id=run_id,
                at=now,
                reason=_clip(str(row.reason), MAX_REASON_CHARS, secrets),
                raw=_pack(text),
                raw_hash=_sha256(text),
                resolved_at=None,
            )
            .on_conflict_do_nothing(index_elements=["source_id", "raw_hash"])
        )
        stored += cast(CursorResult[Any], s.execute(stmt)).rowcount
    return stored


# --- rules 3 to 9: records ------------------------------------------------------------------


@dataclass
class _Tally:
    new: int = 0
    seen_again: int = 0
    versions: int = 0
    item_ids: list[int] = field(default_factory=list)
    new_item_ids: list[int] = field(default_factory=list)
    ids_added: bool = False


class _Writer:
    """Writes the records of one call for one source, inside the caller's transaction."""

    def __init__(self, s: Session, source: Source, *, now: datetime, job_id: int | None) -> None:
        self.s = s
        self.source = source
        self.now = now
        self.job_id = job_id
        self.tally = _Tally()

    def trace(self, item_id: int, event: str, detail: dict[str, Any]) -> None:
        self.s.add(
            Trace(
                item_id=item_id,
                at=self.now,
                stage="ingest",
                event=event,
                channel=None,
                detail=detail,
                job_id=self.job_id,
                batch_id=None,
            )
        )

    def owners(self, ids: Sequence[Id]) -> dict[Id, int]:
        if not ids:
            return {}
        match = or_(*(and_(ItemId.scheme == sc, ItemId.value == v) for sc, v in ids))
        rows = self.s.execute(select(ItemId.scheme, ItemId.value, ItemId.item_id).where(match))
        return {(sc, v): item for sc, v, item in rows}

    def store(self, c: _Clean) -> None:
        s = self.s
        src = self.source
        own = s.scalars(
            select(ItemSource).where(
                ItemSource.source_id == src.id, ItemSource.external_id == c.external_id
            )
        ).one_or_none()
        owners = self.owners(c.ids)
        base = {"source": src.key, "external_id": c.external_id}

        if own is not None:
            # A8 (a): the external id decides. Ids of another item are left with it; a
            # conflict is traced once per id, so a re-read writes no new rows.
            item_id = own.item_id
            contested = {pair: o for pair, o in owners.items() if o != item_id}
            fresh = self.untraced(item_id, contested)
            if fresh:
                self.conflict({item_id, *fresh.values()}, list(fresh), base)
            self.add_ids(item_id, c.ids, owners, linked=True)
            self.version_if_changed(item_id, own, c)
        else:
            found = sorted(set(owners.values()))
            target = found[0] if found else None
            if target is not None and self.has_row_from_this_source(target):
                target = None  # A8 (c): never a second row of this source on one item
                contested = dict(owners)  # a copy: create() adds the new item's own ids
            else:
                contested = {pair: o for pair, o in owners.items() if o != target}
            if target is None:
                item_id = self.create(c, owners)
            else:
                item_id = target
                self.attach(item_id, c, owners)
            if contested:
                # A8 (b) and (c): nothing merged, every item involved is told.
                self.conflict({item_id, *contested.values()}, list(contested), base)

        for rel, scheme, value in c.links:
            self.link(item_id, rel, scheme, value)
        for obs in c.record.observations:
            self.observe(item_id, obs)
        for detail in c.invalid:
            self.trace(item_id, "invalid_id", {"source": src.key, **detail})
        s.flush()
        if item_id not in self.tally.item_ids:
            self.tally.item_ids.append(item_id)

    def has_row_from_this_source(self, item_id: int) -> bool:
        stmt = select(ItemSource.item_id).where(
            ItemSource.item_id == item_id, ItemSource.source_id == self.source.id
        )
        return self.s.scalar(stmt) is not None

    def untraced(self, item_id: int, contested: dict[Id, int]) -> dict[Id, int]:
        if not contested:
            return {}
        details = self.s.scalars(
            select(Trace.detail).where(
                Trace.item_id == item_id, Trace.stage == "ingest", Trace.event == "id_conflict"
            )
        )
        traced = {tuple(pair) for detail in details for pair in detail.get("ids", [])}
        return {pair: o for pair, o in contested.items() if pair not in traced}

    def conflict(self, items: set[int], ids: list[Id], base: dict[str, Any]) -> None:
        detail = {**base, "items": sorted(items), "ids": [list(pair) for pair in ids]}
        for item_id in sorted(items):
            self.trace(item_id, "id_conflict", detail)

    def add_ids(
        self, item_id: int, ids: Sequence[Id], owners: dict[Id, int], *, linked: bool
    ) -> None:
        for scheme, value in ids:
            if (scheme, value) in owners:
                continue
            self.s.add(ItemId(item_id=item_id, scheme=scheme, value=value, created_at=self.now))
            owners[(scheme, value)] = item_id
            self.tally.ids_added = True
            if linked:
                detail = {"source": self.source.key, "scheme": scheme, "value": _clip(value)}
                self.trace(item_id, "linked", detail)

    def source_row(self, item_id: int, c: _Clean) -> ItemSource:
        row = ItemSource(
            item_id=item_id,
            source_id=self.source.id,
            external_id=c.external_id,
            first_seen_at=self.now,
            last_hash=c.hash,
            raw=_pack(c.raw),
        )
        self.s.add(row)
        return row

    def create(self, c: _Clean, owners: dict[Id, int]) -> int:
        """Rule 4, and rule 9 for its evidence."""
        record = c.record
        item = Item(
            source_id=self.source.id,
            kind=_safe(str(record.kind)),
            url=c.url,
            title=c.title,
            body=c.body,
            latest_text=None,
            authors=[_nfc(str(a)) for a in record.authors],
            published_at=record.published_at,
            first_seen_at=self.now,
            content_hash=c.hash,
        )
        self.s.add(item)
        self.s.flush()  # the id, and the FTS row through the insert trigger
        self.source_row(item.id, c)
        self.add_ids(item.id, c.ids, owners, linked=False)
        self.trace(item.id, "stored", {"source": self.source.key, "external_id": c.external_id})
        if record.evidence is not None:
            ev = record.evidence
            quote = _safe(ev.quote)  # word for word; only a lone surrogate cannot be stored
            self.s.add(
                DemandEvidence(
                    item_id=item.id,
                    kind=ev.kind,
                    quote=quote,
                    url=c.url,
                    content_hash=_sha256(quote),
                    author_key=None if ev.author_key is None else _safe(ev.author_key),
                    domain=urlsplit(c.url).hostname or "",
                    observed_at=record.published_at or self.now,
                    quantity_value=None,
                    quantity_unit=None,
                    entered_by="system",
                )
            )
        self.tally.new += 1
        self.tally.new_item_ids.append(item.id)
        return item.id

    def attach(self, item_id: int, c: _Clean, owners: dict[Id, int]) -> None:
        """Rule 5: a known item, first time from this source."""
        row = self.source_row(item_id, c)
        self.trace(item_id, "seen_again", {"source": self.source.key, "external_id": c.external_id})
        self.add_ids(item_id, c.ids, owners, linked=True)
        self.tally.seen_again += 1
        item = self.s.get(Item, item_id)
        assert item is not None
        if c.hash != item.content_hash:
            self.version(item, row, c)

    def version_if_changed(self, item_id: int, row: ItemSource, c: _Clean) -> None:
        if c.hash == row.last_hash:
            return  # the same text again writes nothing
        item = self.s.get(Item, item_id)
        assert item is not None
        self.version(item, row, c)

    def version(self, item: Item, row: ItemSource, c: _Clean) -> None:
        """Rule 6: the item's own title and body never change; latest_text does."""
        label = c.record.version
        self.s.add(
            Observation(
                item_id=item.id,
                source_id=self.source.id,
                kind="version",
                value_num=None,
                value={
                    "version": label,
                    "source": self.source.key,
                    "hash": c.hash,
                    "title": c.title,
                    "body": c.body,
                },
                observed_at=self.now,
            )
        )
        detail = {
            "source": self.source.key,
            "external_id": c.external_id,
            "version": label,
            "hash": c.hash,
        }
        self.trace(item.id, "version", detail)
        row.last_hash = c.hash
        row.raw = _pack(c.raw)
        item.latest_text = f"{c.title}\n{c.body}"  # a plain UPDATE: the FTS trigger follows
        self.tally.versions += 1

    def link(self, item_id: int, rel: str, scheme: str, value: str) -> None:
        """Rule 7: upserted; resolved now if its target is known (later ones by resolve_links)."""
        target = (
            select(ItemId.item_id)
            .where(ItemId.scheme == scheme, ItemId.value == value)
            .scalar_subquery()
        )
        stmt = (
            insert(Link)
            .values(
                src_item_id=item_id,
                rel=rel,
                dst_scheme=scheme,
                dst_value=value,
                dst_item_id=target,
                source_id=self.source.id,
                created_at=self.now,
            )
            .on_conflict_do_nothing(
                index_elements=["src_item_id", "rel", "dst_scheme", "dst_value"]
            )
        )
        self.s.flush()
        self.s.execute(stmt)

    def observe(self, item_id: int, obs: Obs) -> None:
        """Rule 8."""
        value = _plain(obs.value)
        if obs.only_on_change:
            self.s.flush()
            latest = self.s.execute(
                select(Observation.value_num, Observation.value)
                .where(
                    Observation.item_id == item_id,
                    Observation.kind == obs.kind,
                    Observation.source_id == self.source.id,
                )
                .order_by(Observation.observed_at.desc(), Observation.id.desc())
                .limit(1)
            ).one_or_none()
            if latest is not None and latest[0] == obs.value_num and latest[1] == value:
                return
        self.s.add(
            Observation(
                item_id=item_id,
                source_id=self.source.id,
                kind=obs.kind,
                value_num=obs.value_num,
                value=value,
                observed_at=obs.observed_at or self.now,
            )
        )

    def resolve_links(self) -> None:
        """Rule 7, second half: links stored earlier whose target now has an id."""
        if not self.tally.ids_added:
            return
        self.s.flush()
        target = (
            select(ItemId.item_id)
            .where(ItemId.scheme == Link.dst_scheme, ItemId.value == Link.dst_value)
            .scalar_subquery()
        )
        self.s.execute(
            update(Link)
            .where(Link.dst_item_id.is_(None), target.is_not(None))
            .values(dst_item_id=target)
            .execution_options(synchronize_session=False)
        )


def _copy(tally: _Tally) -> _Tally:
    return dataclasses.replace(
        tally, item_ids=list(tally.item_ids), new_item_ids=list(tally.new_item_ids)
    )


def _failure(exc: Exception, secrets: Collection[str]) -> str:
    """The reason a record failed in the store: the exception's type and message.

    For a database error the driver's message is used, not SQLAlchemy's text, which repeats
    the statement and its parameters.
    """
    cause = getattr(exc, "orig", None)
    shown = cause if isinstance(cause, BaseException) else exc
    return _clip(f"store failed: {type(shown).__name__}: {shown}", MAX_REASON_CHARS, secrets)


def _store_records(
    s: Session,
    source: Source,
    cleaned: Sequence[_Clean],
    *,
    now: datetime,
    job_id: int | None,
    secrets: Collection[str] = (),
) -> tuple[_Tally, list[tuple[_Clean, Rejected]]]:
    """Rules 3 to 9, each record inside its own SAVEPOINT.

    A record whose writes raise is rolled back to its savepoint and returned as failed, with
    a ``Rejected`` holding the whole record; the tallies count only the records that stayed.
    One record can never roll back its page.
    """
    writer = _Writer(s, source, now=now, job_id=job_id)
    failed: list[tuple[_Clean, Rejected]] = []
    for c in cleaned:
        before = _copy(writer.tally)
        try:
            with s.begin_nested():
                writer.store(c)
        except Exception as exc:
            writer.tally = before
            failed.append((c, Rejected(_failure(exc, secrets), _raw_of(c.record))))
    writer.resolve_links()
    s.flush()
    return writer.tally, failed


def _emit_stored(s: Session, source: Source, tally: _Tally, *, now: datetime) -> None:
    data = {
        "source": source.key,
        "count": tally.new,
        "item_ids": tally.new_item_ids[:MAX_EVENT_IDS],
    }
    events.emit(s, "items.stored", data, now=now)


def _split(page_records: Iterable[RawRecord]) -> tuple[list[_Clean], list[Rejected]]:
    cleaned: list[_Clean] = []
    rejected: list[Rejected] = []
    for record in page_records:
        result = _clean(record)
        if isinstance(result, Rejected):
            rejected.append(result)
        else:
            cleaned.append(result)
    return cleaned, rejected


def _attached(s: Session, source: Source) -> Source:
    row = s.get(Source, source.id)
    if row is None:
        raise LookupError(f"no source with id {source.id}")
    return row


# --- the entry points -----------------------------------------------------------------------


def store_page(
    s: Session,
    source: Source,
    page: Page,
    *,
    now: datetime,
    job_id: int | None = None,
    run_id: int | None = None,
    secrets: Collection[str] = (),
) -> StoreResult:
    """Store one page in the caller's transaction (rules 1 to 10); never commits.

    ``secrets`` (the configured keys and contact address) never reach a stored reason, nor any
    other stored value (:func:`_scrub_page`).
    When the page has rows and none of its records could be stored, the rejected rows are
    kept and the page's position is held: ``held`` is true and neither cursor, resume nor
    validators are written, so the run can fail with its prior position intact.
    """
    page = _scrub_page(page, secrets)
    src = _attached(s, source)
    cleaned, rejected = _split(page.records)
    tally, failed = _store_records(s, src, cleaned, now=now, job_id=job_id, secrets=secrets)
    rejected.extend(row for _, row in failed)
    rows = [*page.rejected, *rejected]
    stored_rejected = _store_rejected(s, src, rows, now=now, run_id=run_id, secrets=secrets)
    held = bool(page.records or page.rejected) and len(cleaned) == len(failed)

    _emit_stored(s, src, tally, now=now)
    if not held:
        _move(s, src, page, now=now)
    s.flush()
    return StoreResult(
        new=tally.new,
        seen_again=tally.seen_again,
        versions=tally.versions,
        rejected=stored_rejected,
        item_ids=tuple(tally.item_ids),
        held=held,
    )


def _move(s: Session, src: Source, page: Page, *, now: datetime) -> None:
    """Rule 10: the positions and the validators move with the records, in this transaction."""
    src.resume = _plain(page.resume)
    if page.cursor is not None:
        src.cursor = _plain(page.cursor)
    for url, etag, last_modified in page.validators:
        stmt = insert(HttpCache).values(
            url=url, etag=etag, last_modified=last_modified, updated_at=now
        )
        s.execute(
            stmt.on_conflict_do_update(
                index_elements=["url"],
                set_={
                    "etag": stmt.excluded.etag,
                    "last_modified": stmt.excluded.last_modified,
                    "updated_at": stmt.excluded.updated_at,
                },
            )
        )


def store_rejected_only(
    s: Session,
    source: Source,
    page: Page,
    *,
    now: datetime,
    run_id: int | None = None,
    secrets: Collection[str] = (),
) -> int:
    """Rule 2 alone, for a page whose every row is rejected: no cursor, resume or validators.

    Returns the number of rejected rows stored (one already stored is not counted).
    """
    page = _scrub_page(page, secrets)
    cleaned, rejected = _split(page.records)
    if cleaned:
        raise ValueError("store_rejected_only was given a page with records it can store")
    src = _attached(s, source)
    rows = [*page.rejected, *rejected]
    return _store_rejected(s, src, rows, now=now, run_id=run_id, secrets=secrets)


def replay_rejected(
    s: Session,
    source: Source,
    to_record: Callable[[Mapping[str, Any]], RawRecord],
    *,
    now: datetime,
    secrets: Collection[str] = (),
) -> StoreResult:
    """Run every unresolved rejected row of ``source`` through ``to_record`` again.

    Rows that now convert are stored by the rules above and get ``resolved_at``; the others
    stay as they are. Cursor, resume and validators are not touched.
    """
    src = _attached(s, source)
    rows = s.scalars(
        select(RejectedRecord)
        .where(RejectedRecord.source_id == src.id, RejectedRecord.resolved_at.is_(None))
        .order_by(RejectedRecord.id)
    ).all()
    cleaned: list[_Clean] = []
    resolved: list[RejectedRecord] = []
    for row in rows:
        raw = json.loads(zlib.decompress(row.raw))
        try:
            result = _clean(to_record(raw))
        except Exception:
            continue  # still unreadable: it stays visible as rejected
        if isinstance(result, Rejected):
            continue
        cleaned.append(result)
        resolved.append(row)
    tally, failed = _store_records(s, src, cleaned, now=now, job_id=None, secrets=secrets)
    still_failing = {id(c) for c, _ in failed}  # they stay unresolved, visible as before
    for c, row in zip(cleaned, resolved, strict=True):
        if id(c) not in still_failing:
            row.resolved_at = now
    _emit_stored(s, src, tally, now=now)
    s.flush()
    return StoreResult(
        new=tally.new,
        seen_again=tally.seen_again,
        versions=tally.versions,
        rejected=0,
        item_ids=tuple(tally.item_ids),
    )
