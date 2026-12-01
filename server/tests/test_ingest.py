"""store_page: the one place where a fetched record becomes an item, or is kept as rejected."""

from __future__ import annotations

import hashlib
import json
import zlib
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text

from tests.conftest import NOW
from tnl import ingest
from tnl.db import Database
from tnl.db.models import (
    DemandEvidence,
    Event,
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
from tnl.ingest import (
    Evidence,
    Obs,
    Page,
    RawRecord,
    Rejected,
    StoreResult,
    replay_rejected,
    store_page,
    store_rejected_only,
)


def _source(db: Database, key: str = "a") -> Source:
    with db.write() as s:
        src = Source(
            key=key,
            name=key,
            role="technology",
            connector="fake",
            config={},
            state="active",
            interval_s=3600,
            created_at=NOW,
            hosts=["example.org"],
        )
        s.add(src)
        s.flush()
    return src


def _rec(
    external_id: str = "x1",
    *,
    title: str = "Quantum widgets",
    body: str = "A body about widgets.",
    url: str | None = None,
    **fields: Any,
) -> RawRecord:
    return RawRecord(
        external_id=external_id,
        kind="preprint",
        url=url or f"https://example.org/{external_id}",
        title=title,
        body=body,
        **fields,
    )


def _store(db: Database, src: Source, *records: RawRecord, **page: Any) -> StoreResult:
    now = page.pop("now", NOW)
    with db.write() as s:
        return store_page(s, src, Page(records=records, **page), now=now)


def _count(db: Database, model: Any, *where: Any) -> int:
    with db.read() as s:
        return int(s.scalar(select(func.count()).select_from(model).where(*where)) or 0)


def _traces(db: Database, event: str) -> list[Trace]:
    with db.read() as s:
        rows = list(
            s.scalars(
                select(Trace)
                .where(Trace.stage == "ingest", Trace.event == event)
                .order_by(Trace.id)
            )
        )
        s.expunge_all()  # the read's rollback would expire them
        return rows


def _item_by_id(db: Database, scheme: str, value: str) -> int | None:
    with db.read() as s:
        return s.scalar(
            select(ItemId.item_id).where(ItemId.scheme == scheme, ItemId.value == value)
        )


def _item_by_external_id(db: Database, src: Source, external_id: str) -> int | None:
    with db.read() as s:
        return s.scalar(
            select(ItemSource.item_id).where(
                ItemSource.source_id == src.id, ItemSource.external_id == external_id
            )
        )


def _fts(db: Database, query: str) -> list[int]:
    with db.read() as s:
        rows = s.execute(text("SELECT rowid FROM items_fts WHERE items_fts MATCH :q"), {"q": query})
        return [r[0] for r in rows]


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def test_new_record_creates_item_source_row_ids_trace_and_fts_row(db: Database) -> None:
    src = _source(db)
    record = _rec(
        "2611.01234",
        url="https://arxiv.org/abs/2611.01234",
        ids=(("arxiv", "2611.01234"),),
        authors=("A. Person",),
        published_at=NOW - timedelta(days=1),
    )
    result = _store(db, src, record)

    assert (result.new, result.seen_again, result.versions, result.rejected) == (1, 0, 0, 0)
    assert len(result.item_ids) == 1
    item_id = result.item_ids[0]
    with db.read() as s:
        item = s.get(Item, item_id)
        assert item is not None
        assert (item.title, item.body, item.kind) == (
            "Quantum widgets",
            "A body about widgets.",
            "preprint",
        )
        assert item.content_hash == _sha("Quantum widgets\nA body about widgets.")
        assert item.source_id == src.id
        assert item.authors == ["A. Person"]
        assert item.published_at == NOW - timedelta(days=1)
        assert item.first_seen_at == NOW
        assert item.latest_text is None
        row = s.scalars(select(ItemSource)).one()
        assert (row.item_id, row.source_id, row.external_id) == (item_id, src.id, "2611.01234")
        assert row.last_hash == item.content_hash
        ids = {
            (i.scheme, i.value) for i in s.scalars(select(ItemId).where(ItemId.item_id == item_id))
        }
        assert ids == {("arxiv", "2611.01234"), ("url", "https://arxiv.org/abs/2611.01234")}
        stored = s.scalars(select(Event).where(Event.type == "items.stored")).one()
        assert stored.data == {"source": "a", "count": 1, "item_ids": [item_id]}
    [trace] = _traces(db, "stored")
    assert trace.item_id == item_id
    assert trace.detail == {"source": "a", "external_id": "2611.01234"}
    assert _fts(db, "widgets") == [item_id]


def test_same_record_twice_is_one_item(db: Database) -> None:
    src = _source(db)
    first = _store(db, src, _rec(ids=(("arxiv", "2611.01234"),)))
    second = _store(db, src, _rec(ids=(("arxiv", "2611.01234"),)))
    assert first.new == 1
    assert (second.new, second.seen_again, second.versions) == (0, 0, 0)
    assert second.item_ids == first.item_ids
    assert _count(db, Item) == 1
    assert _count(db, ItemSource) == 1
    assert len(_traces(db, "stored")) == 1


def test_second_source_same_arxiv_id_is_one_item(db: Database) -> None:
    arxiv = _source(db, "arxiv")
    other = _source(db, "hf")
    _store(db, arxiv, _rec("2611.01234", ids=(("arxiv", "2611.01234"),)))
    result = _store(
        db,
        other,
        _rec(
            "hf-1", url="https://huggingface.co/papers/2611.01234", ids=(("arxiv", "2611.01234"),)
        ),
    )
    assert (result.new, result.seen_again) == (0, 1)
    assert _count(db, Item) == 1
    assert _count(db, ItemSource) == 2
    [seen] = _traces(db, "seen_again")
    assert seen.detail == {"source": "hf", "external_id": "hf-1"}
    # The second source's url is a new id of the same item.
    assert _item_by_id(db, "url", "https://huggingface.co/papers/2611.01234") == seen.item_id
    assert any(t.detail["scheme"] == "url" for t in _traces(db, "linked"))


def test_second_source_is_found_again_by_its_own_external_id(db: Database) -> None:
    a = _source(db, "a")
    b = _source(db, "b")
    _store(db, a, _rec("p1", ids=(("doi", "10.1000/xyz"),)))
    joined = _store(db, b, _rec("b-1", url="https://b.example/1", ids=(("doi", "10.1000/xyz"),)))
    assert joined.seen_again == 1
    again = _store(db, b, _rec("b-1", url="https://b.example/moved"))
    assert (again.new, again.seen_again) == (0, 0)
    assert again.item_ids == joined.item_ids
    assert _count(db, Item) == 1


def test_ids_are_normalised_and_expanded_before_lookup(db: Database) -> None:
    a = _source(db, "a")
    b = _source(db, "b")
    c = _source(db, "c")
    first = _store(db, a, _rec("p1", ids=(("arxiv", "2611.01234"), ("doi", "10.1000/xyz"))))
    upper = _store(db, b, _rec("b1", ids=(("doi", "https://doi.org/10.1000/XYZ"),)))
    arxiv_doi = _store(db, c, _rec("c1", ids=(("doi", "10.48550/arXiv.2611.01234"),)))
    assert upper.item_ids == first.item_ids
    assert arxiv_doi.item_ids == first.item_ids
    assert _count(db, Item) == 1
    assert _item_by_id(db, "doi", "10.48550/arxiv.2611.01234") == first.item_ids[0]


def test_invalid_id_is_dropped_with_a_trace_row(db: Database) -> None:
    src = _source(db)
    result = _store(
        db,
        src,
        _rec(ids=(("arxiv", "not-an-id"), ("doi", "10.1000/ok")), links=(("cites", "doi", "x"),)),
    )
    assert result.new == 1
    assert _count(db, ItemId, ItemId.scheme == "arxiv") == 0
    assert _item_by_id(db, "doi", "10.1000/ok") == result.item_ids[0]
    assert _count(db, Link) == 0
    invalid = _traces(db, "invalid_id")
    assert [(t.detail["scheme"], t.detail["value"], t.detail["link"]) for t in invalid] == [
        ("arxiv", "not-an-id", False),
        ("doi", "x", True),
    ]
    assert {t.item_id for t in invalid} == {result.item_ids[0]}


def test_every_item_gets_a_url_id(db: Database) -> None:
    src = _source(db)
    result = _store(db, src, _rec(url="https://Example.org/page/?utm_source=feed&id=3"))
    assert _item_by_id(db, "url", "https://example.org/page?id=3") == result.item_ids[0]


def test_changed_text_is_a_version_not_an_overwrite(db: Database) -> None:
    src = _source(db)
    first = _store(db, src, _rec(body="First text."))
    later = NOW + timedelta(hours=1)
    second = _store(db, src, _rec(body="Second text mentions gadgets.", version="v2"), now=later)
    assert (second.new, second.versions) == (0, 1)
    item_id = first.item_ids[0]
    with db.read() as s:
        item = s.get(Item, item_id)
        assert item is not None
        assert (item.title, item.body) == ("Quantum widgets", "First text.")
        assert item.latest_text == "Quantum widgets\nSecond text mentions gadgets."
        [obs] = s.scalars(select(Observation).where(Observation.kind == "version")).all()
        assert obs.source_id == src.id
        assert obs.observed_at == later
        assert obs.value == {
            "version": "v2",
            "source": "a",
            "hash": _sha("Quantum widgets\nSecond text mentions gadgets."),
            "title": "Quantum widgets",
            "body": "Second text mentions gadgets.",
        }
        row = s.scalars(select(ItemSource)).one()
        assert row.last_hash == obs.value["hash"]
    assert [t.item_id for t in _traces(db, "version")] == [item_id]
    assert _fts(db, "gadgets") == [item_id]
    assert _fts(db, "first") == [item_id]


def test_same_version_replayed_writes_nothing(db: Database) -> None:
    src = _source(db)
    _store(db, src, _rec(body="One."))
    _store(db, src, _rec(body="Two."))
    with db.read() as s:
        before = (
            s.scalar(select(func.count()).select_from(Observation)),
            s.scalar(select(func.count()).select_from(Trace)),
        )
    again = _store(db, src, _rec(body="Two."))
    assert again.versions == 0
    with db.read() as s:
        after = (
            s.scalar(select(func.count()).select_from(Observation)),
            s.scalar(select(func.count()).select_from(Trace)),
        )
    assert after == before


def test_reverting_to_the_first_text_is_a_version_too(db: Database) -> None:
    src = _source(db)
    first = _store(db, src, _rec(body="One."))
    _store(db, src, _rec(body="Two."))
    back = _store(db, src, _rec(body="One."))
    assert back.versions == 1
    assert _count(db, Observation, Observation.kind == "version") == 2
    with db.read() as s:
        item = s.get(Item, first.item_ids[0])
        assert item is not None
        assert item.latest_text == "Quantum widgets\nOne."


def test_version_from_a_second_source_is_recorded(db: Database) -> None:
    a = _source(db, "a")
    b = _source(db, "b")
    first = _store(db, a, _rec("p1", ids=(("arxiv", "2611.01234"),), body="Original."))
    other = _store(db, b, _rec("b1", ids=(("arxiv", "2611.01234"),), body="Revised.", version="2"))
    assert (other.seen_again, other.versions) == (1, 1)
    with db.read() as s:
        [obs] = s.scalars(select(Observation).where(Observation.kind == "version")).all()
        assert obs.source_id == b.id
        assert obs.value["source"] == "b"
        assert obs.value["body"] == "Revised."
        item = s.get(Item, first.item_ids[0])
        assert item is not None
        assert item.body == "Original."
        row = s.scalars(select(ItemSource).where(ItemSource.source_id == b.id)).one()
        assert row.last_hash == _sha("Quantum widgets\nRevised.")
    # The same text again from the second source writes nothing.
    assert _store(db, b, _rec("b1", ids=(("arxiv", "2611.01234"),), body="Revised.")).versions == 0


def test_second_source_with_the_first_text_is_no_version(db: Database) -> None:
    a = _source(db, "a")
    b = _source(db, "b")
    _store(db, a, _rec("p1", ids=(("arxiv", "2611.01234"),)))
    other = _store(db, b, _rec("b1", ids=(("arxiv", "2611.01234"),)))
    assert (other.seen_again, other.versions) == (1, 0)
    assert _count(db, Observation) == 0


def test_id_conflict_is_traced_and_nothing_is_merged(db: Database) -> None:
    a = _source(db, "a")
    c = _source(db, "c")
    one = _store(db, a, _rec("p1", ids=(("doi", "10.1000/one"),)))
    two = _store(db, a, _rec("p2", ids=(("doi", "10.1000/two"),)))
    both = _store(db, c, _rec("c1", ids=(("doi", "10.1000/one"), ("doi", "10.1000/two"))))
    low, high = one.item_ids[0], two.item_ids[0]
    assert low < high
    assert both.item_ids == (low,)
    assert both.seen_again == 1
    assert _count(db, Item) == 2
    assert _item_by_id(db, "doi", "10.1000/two") == high  # not moved
    conflicts = _traces(db, "id_conflict")
    assert {t.item_id for t in conflicts} == {low, high}
    assert all(t.detail["items"] == [low, high] for t in conflicts)


def test_two_records_of_one_source_sharing_a_doi_become_two_items(db: Database) -> None:
    src = _source(db)
    page = (
        _rec("p1", ids=(("doi", "10.1000/shared"),)),
        _rec("p2", title="Another work", ids=(("doi", "10.1000/shared"),)),
    )
    result = _store(db, src, *page, cursor={"done": True})
    assert result.new == 2
    first = _item_by_external_id(db, src, "p1")
    second = _item_by_external_id(db, src, "p2")
    assert first is not None and second is not None and first != second
    assert _item_by_id(db, "doi", "10.1000/shared") == first
    assert _item_by_id(db, "url", "https://example.org/p2") == second
    conflicts = _traces(db, "id_conflict")
    assert {t.item_id for t in conflicts} == {first, second}
    with db.read() as s:
        stored = s.scalars(select(Source).where(Source.key == "a")).one()
        assert stored.cursor == {"done": True}  # the page committed
    # A re-read finds each by its own external id and writes no new conflict rows.
    again = _store(db, src, *page)
    assert (again.new, again.seen_again) == (0, 0)
    assert again.item_ids == (first, second)
    assert len(_traces(db, "id_conflict")) == len(conflicts)


def test_conflict_detail_names_only_the_ids_another_item_owns(db: Database) -> None:
    src = _source(db)
    _store(db, src, _rec("p1", ids=(("doi", "10.1000/shared"),)))
    _store(db, src, _rec("p2", ids=(("doi", "10.1000/shared"), ("doi", "10.1000/own"))))
    second = _item_by_external_id(db, src, "p2")
    assert _item_by_id(db, "doi", "10.1000/own") == second
    for trace in _traces(db, "id_conflict"):
        assert trace.detail["ids"] == [["doi", "10.1000/shared"]]


def test_a_reread_traces_an_id_conflict_only_once(db: Database) -> None:
    src = _source(db)
    _store(db, src, _rec("p1", ids=(("doi", "10.1000/one"),)))
    _store(db, src, _rec("p2"))
    assert _traces(db, "id_conflict") == []
    # p2 now carries p1's DOI: the DOI stays with p1, the conflict is traced once.
    for _ in range(3):
        _store(db, src, _rec("p2", ids=(("doi", "10.1000/one"),)))
    conflicts = _traces(db, "id_conflict")
    assert len(conflicts) == 2
    assert {t.item_id for t in conflicts} == {
        _item_by_external_id(db, src, "p1"),
        _item_by_external_id(db, src, "p2"),
    }


def test_unreadable_record_is_rejected_and_the_page_continues(db: Database) -> None:
    src = _source(db)
    broken = _rec("p1", ids=(("doi",),))  # type: ignore[arg-type]
    result = _store(db, src, broken, _rec("p2"), cursor={"c": 1})
    assert (result.new, result.rejected) == (1, 1)
    with db.read() as s:
        reason = s.scalars(select(RejectedRecord.reason)).one()
        stored = s.get(Source, src.id)
        assert stored is not None and stored.cursor == {"c": 1}
    assert reason.startswith("unreadable record: ValueError")


@pytest.mark.parametrize("where", ["link", "observe"])
def test_a_record_that_fails_in_the_store_is_rejected_and_the_page_commits(
    db: Database, monkeypatch: pytest.MonkeyPatch, where: str
) -> None:
    src = _source(db)
    real = getattr(ingest._Writer, where)

    def faulty(self: Any, item_id: int, *args: Any) -> None:
        if self.current == "bad":
            raise RuntimeError("injected fault, api_key=SECRET1")
        real(self, item_id, *args)

    monkeypatch.setattr(ingest._Writer, where, faulty)
    monkeypatch.setattr(ingest._Writer, "current", None, raising=False)
    real_store = ingest._Writer.store

    def store(self: Any, c: Any) -> None:
        self.current = c.external_id
        real_store(self, c)

    monkeypatch.setattr(ingest._Writer, "store", store)
    extra = {
        "links": (("cites", "arxiv", "2611.05555"),),
        "observations": (Obs("stars", 1.0),),
    }
    good_one = _rec("good1", ids=(("doi", "10.1000/g1"),), **extra)
    bad = _rec("bad", ids=(("doi", "10.1000/bad"),), raw={"id": "bad", "x": 1}, **extra)
    good_two = _rec("good2", **extra)
    page = Page(
        records=(good_one, bad, good_two),
        cursor={"c": 1},
        resume={"p": 2},
        validators=(("https://example.org/list", "e1", None),),
    )
    with db.write() as s:
        result = store_page(s, src, page, now=NOW)

    assert (result.new, result.rejected, result.seen_again, result.versions) == (2, 1, 0, 0)
    first = _item_by_external_id(db, src, "good1")
    second = _item_by_external_id(db, src, "good2")
    assert result.item_ids == (first, second)
    assert _item_by_external_id(db, src, "bad") is None
    assert _item_by_id(db, "doi", "10.1000/bad") is None
    assert _count(db, Item) == 2
    assert _count(db, Trace, Trace.event == "stored") == 2
    assert _count(db, Link) == 2
    assert _count(db, Observation) == 2
    with db.read() as s:
        row = s.scalars(select(RejectedRecord)).one()
        reason, raw = row.reason, json.loads(zlib.decompress(row.raw))
        stored = s.get(Source, src.id)
        assert stored is not None
        assert (stored.cursor, stored.resume) == ({"c": 1}, {"p": 2})
        assert s.get(HttpCache, "https://example.org/list") is not None
        event = s.scalars(select(Event.data).where(Event.type == "items.stored")).one()
    assert raw == {"id": "bad", "x": 1}
    assert reason.startswith("store failed: RuntimeError: injected fault")
    assert "SECRET1" not in reason
    assert event == {"source": "a", "count": 2, "item_ids": [first, second]}


def test_when_no_record_survives_the_page_position_is_held(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _source(db)
    _store(db, src, cursor={"c": 0}, resume={"p": 0})

    def faulty(self: Any, c: Any) -> None:
        raise RuntimeError("injected")

    monkeypatch.setattr(ingest._Writer, "store", faulty)
    page = Page(
        records=(_rec("p1"), _rec("p2")),
        cursor={"c": 1},
        resume={"p": 1},
        validators=(("https://example.org/list", "e1", None),),
    )
    with db.write() as s:
        result = store_page(s, src, page, now=NOW)
    assert (result.new, result.rejected, result.held) == (0, 2, True)
    assert _count(db, RejectedRecord) == 2
    assert _count(db, HttpCache) == 0
    with db.read() as s:
        stored = s.get(Source, src.id)
        assert stored is not None
        assert (stored.cursor, stored.resume) == ({"c": 0}, {"p": 0})
    # Rows that were rejected already hold the position too, although none of them is new.
    with db.write() as s:
        again = store_page(s, src, page, now=NOW)
    assert (again.rejected, again.held) == (0, True)
    # A page of rejected rows only is held as well; an empty page is not.
    only_rejected = Page(rejected=(Rejected("r", {"n": 1}),), cursor={"c": 2})
    with db.write() as s:
        assert store_page(s, src, only_rejected, now=NOW).held
    monkeypatch.undo()
    with db.write() as s:
        assert not store_page(s, src, Page(cursor={"c": 3}), now=NOW).held
    with db.read() as s:
        stored = s.get(Source, src.id)
        assert stored is not None and stored.cursor == {"c": 3}


def test_rejection_reasons_never_hold_a_secret(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _source(db)
    secrets = ("SAMKEY123", "owner@example.org")

    def faulty(self: Any, item_id: int, obs: Obs) -> None:
        raise RuntimeError("failed for owner@example.org with SAMKEY123")

    monkeypatch.setattr(ingest._Writer, "observe", faulty)
    page = Page(
        records=(_rec("ok"), _rec("bad", observations=(Obs("x", 1.0),))),
        rejected=(Rejected("KeyError at ?key=SAMKEY123 from owner@example.org", {"n": 1}),),
    )
    with db.write() as s:
        result = store_page(s, src, page, now=NOW, secrets=secrets)
    assert (result.new, result.rejected) == (1, 2)
    with db.read() as s:
        reasons = list(s.scalars(select(RejectedRecord.reason)))
    assert len(reasons) == 2
    for reason in reasons:
        assert "SAMKEY123" not in reason
        assert "owner@example.org" not in reason


def _dumps(db: Database, source_id: int) -> str:
    """Every stored text a secret could reach, as one string."""
    with db.read() as s:
        dumps = [
            *(zlib.decompress(r).decode() for r in s.scalars(select(RejectedRecord.raw))),
            *(zlib.decompress(r).decode() for r in s.scalars(select(ItemSource.raw))),
            *(f"{i.title} {i.body} {i.latest_text}" for i in s.scalars(select(Item))),
            *(f"{i.scheme} {i.value}" for i in s.scalars(select(ItemId))),
            *(f"{link.dst_value}" for link in s.scalars(select(Link))),
            *(f"{c.url} {c.etag}" for c in s.scalars(select(HttpCache))),
            *(f"{e.quote} {e.url}" for e in s.scalars(select(DemandEvidence))),
            *(json.dumps(o.value) for o in s.scalars(select(Observation))),
            json.dumps(s.get(Source, source_id).resume),  # type: ignore[union-attr]
        ]
    return "\n".join(dumps)


SECRETS = ("SAMKEY123", "owner+tnl@example.org")
SHOWN_SECRETS = ("SAMKEY123", "owner+tnl@example.org", "owner%2Btnl%40example.org")
ECHOED = "https://api.example.org/q?site=x&key=SAMKEY123&from=owner%2Btnl%40example.org"


def test_a_reflected_secret_reaches_no_stored_row(db: Database) -> None:
    # Final review finding 10: a keyed upstream echoes its request URL. The key and the contact
    # address, plain or URL-encoded, must reach no raw row, text, version or validator. (The
    # first wave also rewrote ids and the resume; the targeted round refuses those instead.)
    src = _source(db)
    record = _rec(
        "e1",
        body="Asked by owner+tnl@example.org with SAMKEY123.",
        evidence=Evidence(quote="see SAMKEY123"),
        version="rev SAMKEY123",
        raw={"request": ECHOED, "nested": [{"next": ECHOED.replace("&", "%26")}]},
    )
    page = Page(
        records=(record,),
        rejected=(Rejected("bad row", {"next": ECHOED, "who": "owner%2Btnl%40example.org"}),),
        cursor={"date": "2026-11-30"},
        resume={"page": 2},
        validators=((ECHOED, '"SAMKEY123"', None),),
    )
    with db.write() as s:
        result = store_page(s, src, page, now=NOW, secrets=SECRETS)
    assert (result.new, result.rejected) == (1, 1)
    shown = _dumps(db, src.id)
    for secret in SHOWN_SECRETS:
        assert secret not in shown, secret
    assert "site=x" in shown  # the rest of the URL is kept


def test_the_version_label_holds_no_secret(db: Database) -> None:
    # Targeted round, finding 10: RawRecord.version reached the version observation as given.
    src = _source(db)
    _store(db, src, _rec("v1", version="v1"))
    with db.write() as s:
        changed = _rec("v1", body="A new body.", version="rev SAMKEY123")
        store_page(s, src, Page(records=(changed,)), now=NOW, secrets=SECRETS)
    assert "SAMKEY123" not in _dumps(db, src.id)


def test_a_record_whose_identifier_holds_a_secret_is_rejected_not_rewritten(
    db: Database,
) -> None:
    src = _source(db)
    records = (
        _rec("u1", url=ECHOED),
        _rec("i1", ids=(("url", ECHOED),)),
        _rec("l1", links=(("cites", "url", ECHOED),)),
        _rec("SAMKEY123"),
        _rec("ok"),
    )
    with db.write() as s:
        result = store_page(s, src, Page(records=records), now=NOW, secrets=SECRETS)
    assert (result.new, result.rejected) == (1, 4)
    with db.read() as s:
        reasons = list(s.scalars(select(RejectedRecord.reason)))
    assert all("configured secret" in r for r in reasons)
    shown = _dumps(db, src.id)
    for secret in SHOWN_SECRETS:
        assert secret not in shown, secret


def test_a_secret_in_the_cursor_or_resume_fails_the_page(db: Database) -> None:
    src = _source(db)
    for position in ({"cursor": {"next": ECHOED}}, {"resume": {"next": ECHOED}}):
        with pytest.raises(ValueError, match="configured secret"), db.write() as s:
            store_page(s, src, Page(records=(_rec("p1"),), **position), now=NOW, secrets=SECRETS)
    assert _count(db, Item) == 0
    with db.read() as s:
        stored = s.get(Source, src.id)
        assert stored is not None and stored.cursor is None and stored.resume is None


def test_ids_titles_and_positions_are_never_rewritten_on_a_substring(db: Database) -> None:
    # Targeted round, the new Important: a secret matched inside a longer value, or a
    # secret query parameter of another site, rewrote ids (two of them collapsed into one),
    # titles and the resume. Only a whole secret value is hidden, and never in an id.
    src = _source(db)
    one = "https://other.org/a?token=SAMKEY1234"
    two = "https://other.org/a?token=SAMKEY1235"
    records = (
        _rec("a1", url=one, title="Rotating SAMKEY1234 keys"),
        _rec("a2", url=two, title="Rotating SAMKEY1235 keys"),
    )
    resume = {"repo": "acme/SAMKEY123x", "next": "https://api.github.com/x?page=2"}
    with db.write() as s:
        page = Page(records=records, resume=resume)
        result = store_page(s, src, page, now=NOW, secrets=(*SECRETS, "short"))
    assert result.new == 2
    with db.read() as s:
        urls = {i.value for i in s.scalars(select(ItemId).where(ItemId.scheme == "url"))}
        titles = {i.title for i in s.scalars(select(Item))}
        stored = s.get(Source, src.id)
        assert stored is not None and stored.resume == resume
    assert urls == {one, two}
    assert titles == {"Rotating SAMKEY1234 keys", "Rotating SAMKEY1235 keys"}


def test_lone_surrogates_never_fail_the_page(db: Database) -> None:
    src = _source(db)
    # JSON may carry escaped lone surrogates; Python accepts them, UTF-8 does not.
    raw = json.loads('{"id": "s1", "title": "A\\ud800B", "body": "x\\udfff"}')
    good = _rec(
        "s1",
        title=raw["title"],
        body=raw["body"],
        url="https://example.org/s" + chr(0xDC00),
        ids=(("doi", "10.1000/a" + chr(0xD800)),),
        evidence=Evidence(quote="q" + chr(0xD800)),
        raw=raw,
    )
    bad = Rejected("bad row", {"t": chr(0xD800)})
    result = _store(db, src, good, _rec("plain"), rejected=(bad,), cursor={"c": 1})
    assert (result.new, result.rejected, result.held) == (2, 1, False)
    with db.read() as s:
        item = s.get(Item, result.item_ids[0])
        assert item is not None
        replacement = chr(0xFFFD)
        assert (item.title, item.body) == (f"A{replacement}B", f"x{replacement}")
        source_raw = s.scalars(select(ItemSource.raw).where(ItemSource.external_id == "s1")).one()
        rejected_raw, raw_hash = s.execute(
            select(RejectedRecord.raw, RejectedRecord.raw_hash)
        ).one()
        stored = s.get(Source, src.id)
        assert stored is not None and stored.cursor == {"c": 1}
    assert json.loads(zlib.decompress(source_raw)) == raw
    assert json.loads(zlib.decompress(rejected_raw)) == {"t": chr(0xD800)}
    assert raw_hash == _sha('{"t":"\\ud800"}')


def test_a_failing_version_of_a_known_item_leaves_it_as_it_was(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _source(db)
    _store(db, src, _rec(body="One."))

    def faulty(self: Any, item_id: int, obs: Obs) -> None:
        raise RuntimeError("injected")

    monkeypatch.setattr(ingest._Writer, "observe", faulty)
    result = _store(db, src, _rec(body="Two.", observations=(Obs("x", 1.0),)))
    assert (result.versions, result.rejected, result.item_ids) == (0, 1, ())
    with db.read() as s:
        item = s.scalars(select(Item)).one()
        assert item.latest_text is None
        assert s.scalars(select(ItemSource.last_hash)).one() == item.content_hash
    assert _count(db, Observation) == 0
    monkeypatch.undo()
    # Once the fault is gone, the same record is a version as usual.
    assert _store(db, src, _rec(body="Two.")).versions == 1


def test_replay_leaves_a_row_unresolved_when_its_store_fails(
    db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = _source(db)
    rows = (
        Rejected("bad", {"id": "r1", "name": "One"}),
        Rejected("bad", {"id": "r2", "name": "Two"}),
    )
    _store(db, src, rejected=rows)
    real = ingest._Writer.create

    def create(self: Any, c: Any, owners: Any) -> int:
        if c.external_id == "r1":
            raise RuntimeError("injected")
        return int(real(self, c, owners))

    monkeypatch.setattr(ingest._Writer, "create", create)
    with db.write() as s:
        result = replay_rejected(s, src, _to_record, now=NOW)
    assert result.new == 1
    with db.read() as s:
        state = {
            json.loads(zlib.decompress(r.raw))["id"]: r.resolved_at
            for r in s.scalars(select(RejectedRecord))
        }
    assert state == {"r1": None, "r2": NOW}


@pytest.mark.parametrize("link_first", [True, False])
def test_a_link_to_an_arxiv_doi_resolves_to_the_arxiv_item(db: Database, link_first: bool) -> None:
    a = _source(db, "a")
    b = _source(db, "b")
    citing = _rec("p1", links=(("cites", "doi", "10.48550/arXiv.2611.07777v2"),))
    target = _rec("t1", ids=(("arxiv", "2611.07777"),))
    if link_first:
        _store(db, a, citing)
        target_id = _store(db, b, target).item_ids[0]
    else:
        target_id = _store(db, b, target).item_ids[0]
        _store(db, a, citing)
    with db.read() as s:
        link = s.scalars(select(Link)).one()
        assert (link.dst_scheme, link.dst_value, link.dst_item_id) == (
            "arxiv",
            "2611.07777",
            target_id,
        )


def test_other_doi_link_targets_are_kept_as_they_are(db: Database) -> None:
    src = _source(db)
    _store(db, src, _rec("p1", links=(("cites", "doi", "10.1000/XYZ"),)))
    with db.read() as s:
        link = s.scalars(select(Link)).one()
        assert (link.dst_scheme, link.dst_value) == ("doi", "10.1000/xyz")


def test_external_id_match_wins_over_ids_of_another_item(db: Database) -> None:
    src = _source(db)
    one = _store(db, src, _rec("p1", ids=(("doi", "10.1000/one"),)))
    two = _store(db, src, _rec("p2", ids=(("doi", "10.1000/two"),)))
    moved = _store(db, src, _rec("p2", ids=(("doi", "10.1000/one"),)))
    assert moved.item_ids == two.item_ids
    assert _item_by_id(db, "doi", "10.1000/one") == one.item_ids[0]
    assert _count(db, Item) == 2


def test_dangling_link_resolves_when_its_target_arrives(db: Database) -> None:
    a = _source(db, "a")
    b = _source(db, "b")
    citing = _store(db, a, _rec("p1", links=(("cites", "arxiv", "arXiv:2611.09999"),)))
    with db.read() as s:
        link = s.scalars(select(Link)).one()
        assert (link.rel, link.dst_scheme, link.dst_value) == ("cites", "arxiv", "2611.09999")
        assert link.dst_item_id is None
        assert link.src_item_id == citing.item_ids[0]
        assert link.source_id == a.id
    target = _store(db, b, _rec("t1", ids=(("arxiv", "2611.09999"),)))
    with db.read() as s:
        assert s.scalars(select(Link.dst_item_id)).one() == target.item_ids[0]
    # A link to an item that already exists resolves at once, and is upserted, not repeated.
    _store(db, a, _rec("p2", links=(("cites", "arxiv", "2611.09999"),)))
    _store(db, a, _rec("p2", links=(("cites", "arxiv", "2611.09999"),)))
    with db.read() as s:
        links = s.scalars(select(Link).order_by(Link.id)).all()
        assert len(links) == 2
        assert links[1].dst_item_id == target.item_ids[0]


def test_empty_title_is_rejected_kept_whole_and_the_page_continues(db: Database) -> None:
    src = _source(db)
    bad = _rec("p1", title="  \n ", raw={"id": "p1", "title": ""})
    result = _store(db, src, bad, _rec("p2"))
    assert (result.rejected, result.new) == (1, 1)
    with db.read() as s:
        [row] = s.scalars(select(RejectedRecord)).all()
        assert row.reason == "empty title"
        assert row.source_id == src.id
        assert row.resolved_at is None
        assert json.loads(zlib.decompress(row.raw)) == {"id": "p1", "title": ""}
        assert row.raw_hash == _sha(
            json.dumps({"id": "p1", "title": ""}, sort_keys=True, separators=(",", ":"))
        )


def test_empty_external_id_is_rejected(db: Database) -> None:
    src = _source(db)
    result = _store(db, src, _rec(" "))
    assert (result.rejected, result.new) == (1, 0)
    with db.read() as s:
        assert s.scalars(select(RejectedRecord.reason)).one() == "empty external_id"


def test_rejected_row_is_stored_and_counted_once(db: Database) -> None:
    src = _source(db)
    row = Rejected(reason="no title field", raw={"id": 7, "b": [1, 2]})
    same = Rejected(reason="no title field", raw={"b": [1, 2], "id": 7})
    assert _store(db, src, rejected=(row, same)).rejected == 1
    assert _store(db, src, rejected=(row,)).rejected == 0
    with db.write() as s:
        assert store_rejected_only(s, src, Page(rejected=(row,)), now=NOW) == 0
    assert _count(db, RejectedRecord) == 1


def test_store_rejected_only_moves_nothing(db: Database) -> None:
    src = _source(db)
    page = Page(
        rejected=(Rejected(reason="bad", raw={"n": 1}),),
        records=(_rec(title=""),),
        cursor={"c": 1},
        resume={"p": 2},
        validators=(("https://example.org/list", "e1", None),),
    )
    with db.write() as s:
        assert store_rejected_only(s, src, page, now=NOW, run_id=None) == 2
    assert _count(db, RejectedRecord) == 2
    assert _count(db, HttpCache) == 0
    assert _count(db, Item) == 0
    with db.read() as s:
        stored = s.get(Source, src.id)
        assert stored is not None
        assert (stored.cursor, stored.resume) == (None, None)


def _to_record(raw: Any) -> RawRecord:
    return RawRecord(
        external_id=str(raw["id"]),
        kind="note",
        url=f"https://example.org/{raw['id']}",
        title=raw["name"],
        raw=raw,
    )


def test_replay_stores_a_rejected_row_once_the_parser_can_read_it(db: Database) -> None:
    src = _source(db)
    readable = Rejected(reason="KeyError: 'title'", raw={"id": "r1", "name": "Now readable"})
    unreadable = Rejected(reason="KeyError: 'title'", raw={"id": "r2"})
    # A stored record lets the page move its cursor; a page of rejected rows only would not.
    _store(db, src, _rec("ok"), rejected=(readable, unreadable), cursor={"c": 1})
    later = NOW + timedelta(days=1)
    with db.write() as s:
        result = replay_rejected(s, src, _to_record, now=later)
    assert (result.new, result.rejected) == (1, 0)
    assert _item_by_external_id(db, src, "r1") == result.item_ids[0]
    with db.read() as s:
        rows = {
            json.loads(zlib.decompress(r.raw))["id"]: r.resolved_at
            for r in s.scalars(select(RejectedRecord))
        }
        stored = s.get(Source, src.id)
        assert stored is not None and stored.cursor == {"c": 1}
    assert rows == {"r1": later, "r2": None}
    with db.write() as s:
        assert replay_rejected(s, src, _to_record, now=later).new == 0


def test_only_on_change_compares_number_and_value(db: Database) -> None:
    a = _source(db, "a")
    b = _source(db, "b")

    def stars(num: float | None, value: Any = None, src: Source = a) -> None:
        obs = (Obs("stars", value_num=num, value=value, only_on_change=True), Obs("hits", 1.0))
        _store(db, src, _rec(ids=(("arxiv", "2611.01234"),), observations=obs))

    stars(5)
    stars(5)
    stars(6)
    stars(6, {"tier": "x"})
    stars(6, {"tier": "x"})
    stars(6, src=b)  # another source keeps its own series
    with db.read() as s:
        rows = s.execute(
            select(Observation.source_id, Observation.value_num, Observation.value)
            .where(Observation.kind == "stars")
            .order_by(Observation.id)
        ).all()
    assert [(r[1], r[2]) for r in rows] == [(5, None), (6, None), (6, {"tier": "x"}), (6, None)]
    assert rows[-1][0] == b.id
    assert _count(db, Observation, Observation.kind == "hits") == 6


def test_observed_at_defaults_to_now(db: Database) -> None:
    src = _source(db)
    when = NOW - timedelta(days=3)
    _store(db, src, _rec(observations=(Obs("a", 1.0), Obs("b", 2.0, observed_at=when))))
    with db.read() as s:
        got = dict(s.execute(select(Observation.kind, Observation.observed_at)).all())
    assert got == {"a": NOW, "b": when}


def test_cursor_resume_validators_and_items_commit_together(db: Database) -> None:
    src = _source(db)
    page = Page(
        records=(_rec(),),
        cursor={"c": 1},
        resume={"p": 2},
        validators=(("https://example.org/list", "etag-1", "Mon, 30 Nov 2026 10:00:00 GMT"),),
    )
    with pytest.raises(RuntimeError):
        with db.write() as s:
            store_page(s, src, page, now=NOW)
            raise RuntimeError("crash after the store, before the commit")
    assert _count(db, Item) == 0
    assert _count(db, HttpCache) == 0
    with db.read() as s:
        stored = s.get(Source, src.id)
        assert stored is not None
        assert (stored.cursor, stored.resume) == (None, None)
    with db.write() as s:
        store_page(s, src, page, now=NOW)
    with db.read() as s:
        cache = s.get(HttpCache, "https://example.org/list")
        assert cache is not None
        assert (cache.etag, cache.last_modified, cache.updated_at) == (
            "etag-1",
            "Mon, 30 Nov 2026 10:00:00 GMT",
            NOW,
        )
    assert _count(db, Item) == 1


def test_cursor_none_leaves_the_cursor_and_resume_none_clears_resume(db: Database) -> None:
    src = _source(db)
    _store(db, src, cursor={"c": 1}, resume={"p": 1})
    _store(db, src, resume={"p": 2})
    with db.read() as s:
        stored = s.get(Source, src.id)
        assert stored is not None
        assert (stored.cursor, stored.resume) == ({"c": 1}, {"p": 2})
    _store(db, src)
    with db.read() as s:
        stored = s.get(Source, src.id)
        assert stored is not None
        assert (stored.cursor, stored.resume) == ({"c": 1}, None)
        # None is SQL NULL, not the JSON text "null".
        assert s.scalar(text("SELECT count(*) FROM sources WHERE resume IS NULL")) == 1


def test_new_cursor_replaces_the_whole_cursor(db: Database) -> None:
    src = _source(db)
    _store(db, src, cursor={"repos": {"a/x": "2026-11-01", "b/y": "2026-11-02"}, "extra": 1})
    _store(db, src, cursor={"repos": {"a/x": "2026-11-03"}})
    with db.read() as s:
        stored = s.get(Source, src.id)
        assert stored is not None
        assert stored.cursor == {"repos": {"a/x": "2026-11-03"}}


def test_evidence_row_keeps_the_quote_word_for_word(db: Database) -> None:
    src = _source(db)
    quote = "  The  sensor drifts\n\nafter 3 days in the field.  "
    published = datetime(2026, 11, 20, 8, 30, tzinfo=UTC)
    result = _store(
        db,
        src,
        _rec(
            "i1",
            url="https://github.com/org/repo/issues/1",
            published_at=published,
            evidence=Evidence(quote=quote, author_key="github:someone"),
        ),
        _rec("i2", evidence=Evidence(quote="No date.")),
    )
    with db.read() as s:
        rows = {r.item_id: r for r in s.scalars(select(DemandEvidence))}
        s.expunge_all()
    first = rows[result.item_ids[0]]
    assert first.quote == quote
    assert first.content_hash == _sha(quote)
    assert first.url == "https://github.com/org/repo/issues/1"
    assert first.domain == "github.com"
    assert first.author_key == "github:someone"
    assert first.observed_at == published
    assert (first.kind, first.entered_by) == ("statement", "system")
    second = rows[result.item_ids[1]]
    assert second.observed_at == NOW
    assert second.author_key is None
    # A known item gets no second evidence row.
    _store(db, src, _rec("i1", evidence=Evidence(quote="Other text.")))
    assert _count(db, DemandEvidence) == 2


def test_evidence_kind_outside_the_list_is_refused_at_construction() -> None:
    with pytest.raises(ValueError):
        Evidence(quote="q", kind="rumour")


def test_naive_datetime_is_refused_at_construction() -> None:
    with pytest.raises(ValueError):
        _rec(published_at=datetime(2026, 1, 1))
    with pytest.raises(ValueError):
        Obs("x", 1.0, observed_at=datetime(2026, 1, 1))


def test_raw_record_round_trips_per_source(db: Database) -> None:
    a = _source(db, "a")
    b = _source(db, "b")
    raw_a = {"id": "p1", "title": "Ünïcode", "nested": {"x": [1, 2, None]}}
    raw_b = {"paper": {"id": "2611.01234"}, "upvotes": 3}
    _store(db, a, _rec("p1", ids=(("arxiv", "2611.01234"),), raw=raw_a))
    _store(db, b, _rec("hf1", ids=(("arxiv", "2611.01234"),), raw=raw_b))
    with db.read() as s:
        rows = {
            r.source_id: json.loads(zlib.decompress(r.raw)) for r in s.scalars(select(ItemSource))
        }
    assert rows == {a.id: raw_a, b.id: raw_b}


def test_text_is_cleaned_before_it_is_stored(db: Database) -> None:
    src = _source(db)
    decomposed = "Café   menu\n\twidgets"
    result = _store(db, src, _rec("  x9 ", title=decomposed, body="\n  body text \n"))
    with db.read() as s:
        item = s.get(Item, result.item_ids[0])
        assert item is not None
        assert item.title == "Café menu widgets"
        assert item.body == "body text"
        assert s.scalars(select(ItemSource.external_id)).one() == "x9"
