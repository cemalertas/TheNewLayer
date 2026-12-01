"""Decision traces, "Why not?", the missed log, coverage gaps and screen batches."""

from __future__ import annotations

import random
import socket
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select

from tests.conftest import NOW
from tests.test_embed import FakeEmbedder
from tnl.config import Settings
from tnl.db import Database
from tnl.db.models import (
    Item,
    MissedItem,
    ScreenBatchItem,
    ScreenResult,
    Source,
    SourceRun,
    Trace,
)
from tnl.embed import embed_missing
from tnl.ingest import Evidence, Obs, Page, RawRecord, store_page
from tnl.registry import load_registry, sync_registry
from tnl.trace import (
    NOT_SCREENED,
    build_trace,
    coverage_gaps,
    record_batch,
    record_missed,
    record_screen_results,
    why_not,
)

HOUR = timedelta(hours=1)
T0 = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)


def _source(
    db: Database,
    key: str = "arxiv",
    *,
    connector: str | None = None,
    interval_s: int = 12 * 3600,
    created_at: datetime = T0 - 30 * 24 * HOUR,
    state: str = "active",
    reason: str | None = None,
    hosts: tuple[str, ...] = ("arxiv.org", "export.arxiv.org"),
    role: str = "technology",
    config: dict[str, Any] | None = None,
    name: str | None = None,
) -> int:
    with db.write() as s:
        row = Source(
            key=key,
            name=name or key,
            role=role,
            connector=connector or key,
            config=config or {},
            state=state,
            state_reason=reason,
            interval_s=interval_s,
            created_at=created_at,
            hosts=list(hosts),
        )
        s.add(row)
        s.flush()
        return row.id


def _run(
    db: Database,
    source_id: int,
    started: datetime,
    *,
    finished: datetime | None = None,
    complete: bool | None = True,
    window_from: str | None = None,
    error: str | None = None,
) -> None:
    with db.write() as s:
        s.add(
            SourceRun(
                source_id=source_id,
                job_id=None,
                started_at=started,
                finished_at=finished or started,
                outcome="ok" if complete else "failed",
                pages=1,
                records_seen=0,
                items_new=0,
                items_seen_again=0,
                versions=0,
                rejected=0,
                available=None,
                window_from=window_from,
                window_to=finished or started,
                error=error,
                complete=complete,
            )
        )


def _store(db: Database, key: str, *records: RawRecord, now: datetime = NOW) -> list[int]:
    with db.write() as s:
        source = s.scalars(select(Source).where(Source.key == key)).one()
        store_page(s, source, Page(records=records), now=now)
        return [
            s.scalars(
                select(Item.id).where(Item.url == record.url).order_by(Item.id).limit(1)
            ).one()
            for record in records
        ]


def _paper(arxiv: str = "2611.01234", **fields: Any) -> RawRecord:
    return RawRecord(
        external_id=arxiv,
        kind="preprint",
        url=f"https://arxiv.org/abs/{arxiv}",
        title=fields.pop("title", "Sparse attention on microcontrollers"),
        body=fields.pop("body", "We run sparse attention on a Cortex-M4."),
        ids=fields.pop("ids", (("arxiv", arxiv), ("doi", f"10.48550/arxiv.{arxiv}"))),
        **fields,
    )


def _notes(db: Database, count: int) -> list[int]:
    _source(db, "notes", role="technology", hosts=("example.org",))
    records = [
        RawRecord(
            external_id=f"n{n}",
            kind="note",
            url=f"https://example.org/n{n}",
            title=f"Note number {n}",
            body=f"Body {n}",
        )
        for n in range(count)
    ]
    return _store(db, "notes", *records)


def _batch(db: Database, ids: list[int], *, seed: int = 7, model: str = "m1") -> int:
    with db.write() as s:
        return record_batch(
            s,
            ids,
            purpose="screen",
            backend="fake",
            model=model,
            prompt_version="p1",
            schema_version="s1",
            seed=seed,
            now=NOW,
        )


def _verdicts(db: Database, batch_id: int, **verdicts: str) -> None:
    results = {int(k.removeprefix("i")): (v, {"why": v}) for k, v in verdicts.items()}
    with db.write() as s:
        record_screen_results(s, batch_id, results, now=NOW + HOUR)


# --- the trace of one item -------------------------------------------------------------------


def test_trace_of_a_known_item_is_complete(db: Database) -> None:
    _source(db, "arxiv")
    other = _source(db, "hf_daily_papers", hosts=("huggingface.co",))
    record = _paper(
        links=(("cites", "doi", "10.1000/xyz"),),
        observations=(Obs(kind="stars", value_num=3.0),),
        evidence=Evidence(quote="we need this on a Cortex-M4"),
    )
    [item_id] = _store(db, "arxiv", record)
    later = NOW + HOUR
    _store(db, "hf_daily_papers", _paper(), now=later)
    assert other
    embed_missing(db, FakeEmbedder(), now=later)

    with db.read() as s:
        view = build_trace(s, item_id)
        assert view.item.id == item_id
        assert ("arxiv", "2611.01234") in view.ids
        assert ("doi", "10.48550/arxiv.2611.01234") in view.ids
        assert view.sightings == [("arxiv", NOW), ("hf_daily_papers", later)]
        assert [o.kind for o in view.observations] == ["stars"]
        assert [(link.rel, link.dst_value) for link in view.links_out] == [("cites", "10.1000/xyz")]
        assert [e.quote for e in view.evidence] == ["we need this on a Cortex-M4"]
        names = [(e.stage, e.event) for e in view.events]
        assert ("ingest", "stored") in names
        assert ("ingest", "seen_again") in names
        assert ("embed", "embedded") in names
        assert view.status.ingested and view.status.embedded
        assert not view.status.screened and not view.status.shown


def test_trace_lists_versions_without_changing_the_item(db: Database) -> None:
    _source(db, "arxiv")
    [item_id] = _store(db, "arxiv", _paper(body="First abstract."))
    _store(db, "arxiv", _paper(body="Second abstract."), now=NOW + HOUR)
    with db.read() as s:
        view = build_trace(s, item_id)
        assert view.item.body == "First abstract."
        assert len(view.versions) == 1
        assert view.versions[0].value["body"] == "Second abstract."
        assert view.observations == []  # a version is listed under versions only
        assert ("ingest", "version") in [(e.stage, e.event) for e in view.events]


def test_unknown_item_is_refused(db: Database) -> None:
    with db.read() as s, pytest.raises(LookupError):
        build_trace(s, 404)


# --- screen batches --------------------------------------------------------------------------


def test_batch_positions_are_reproducible_from_the_seed(db: Database) -> None:
    ids = _notes(db, 10)
    first = _batch(db, ids, seed=7)
    again = _batch(db, ids, seed=7)
    expected = list(ids)
    random.Random(7).shuffle(expected)
    with db.read() as s:
        for batch in (first, again):
            members = list(
                s.scalars(
                    select(ScreenBatchItem)
                    .where(ScreenBatchItem.batch_id == batch)
                    .order_by(ScreenBatchItem.position)
                )
            )
            assert [m.item_id for m in members] == expected
            assert [m.position for m in members] == list(range(10))


def test_screen_trace_names_model_prompt_batch_and_neighbours(db: Database) -> None:
    ids = _notes(db, 10)
    batch = _batch(db, ids, seed=3, model="gpt-x")
    _verdicts(db, batch, **{f"i{i}": "maybe" for i in ids})
    with db.read() as s:
        view = build_trace(s, ids[4])
        [screen] = view.screens
        assert screen.verdict == "maybe"
        assert screen.claim == {"why": "maybe"}
        assert screen.at == NOW + HOUR
        b = screen.batch
        assert (b.batch_id, b.model, b.prompt_version, b.seed, b.purpose) == (
            batch,
            "gpt-x",
            "p1",
            3,
            "screen",
        )
        assert len(b.neighbours) == 9
        assert ids[4] not in {n[0] for n in b.neighbours}
        assert [n[2] for n in b.neighbours] == sorted(n[2] for n in b.neighbours)
        assert {n[2] for n in b.neighbours} | {b.position} == set(range(10))
        assert all(title.startswith("Note number") for _id, title, _pos in b.neighbours)
        verdict_rows = [e for e in view.events if (e.stage, e.event) == ("screen", "verdict")]
        assert [e.batch_id for e in verdict_rows] == [batch]
        assert view.status.screened and not view.status.shown


def test_same_item_in_two_batches_shows_both_verdicts(db: Database) -> None:
    ids = _notes(db, 10)
    one = _batch(db, ids, seed=1)
    two = _batch(db, ids, seed=2, model="m2")
    _verdicts(db, one, **{f"i{ids[0]}": "yes"})
    with db.write() as s:
        record_screen_results(s, two, {ids[0]: ("no", {"why": "later"})}, now=NOW + 2 * HOUR)
    with db.read() as s:
        view = build_trace(s, ids[0])
        assert [(v.verdict, v.batch.batch_id) for v in view.screens] == [("yes", one), ("no", two)]
        assert view.status.fell_out_at == "screen"
        assert "disagree" in view.status.explanation
        assert "no" in view.status.explanation and "yes" in view.status.explanation


def test_result_for_a_non_member_is_refused(db: Database) -> None:
    ids = _notes(db, 4)
    batch = _batch(db, ids[:3])
    with db.write() as s, pytest.raises(ValueError, match="not members"):
        record_screen_results(s, batch, {ids[0]: ("yes", {}), ids[3]: ("no", {})}, now=NOW)
    with db.read() as s:
        assert s.scalar(select(func.count()).select_from(ScreenResult)) == 0
        assert s.scalar(select(func.count()).select_from(Trace).where(Trace.stage == "screen")) == 0


def test_result_is_refused_twice_and_for_a_bad_verdict(db: Database) -> None:
    ids = _notes(db, 3)
    batch = _batch(db, ids)
    with db.write() as s, pytest.raises(ValueError, match="verdict"):
        record_screen_results(s, batch, {ids[0]: ("sure", {})}, now=NOW)
    _verdicts(db, batch, **{f"i{ids[0]}": "yes"})
    with db.write() as s, pytest.raises(ValueError, match="already"):
        record_screen_results(s, batch, {ids[0]: ("no", {})}, now=NOW)
    with db.read() as s:
        assert [v.verdict for v in build_trace(s, ids[0]).screens] == ["yes"]


def test_batch_refuses_a_duplicate_a_stranger_and_an_empty_list(db: Database) -> None:
    ids = _notes(db, 3)
    for bad in ([ids[0], ids[0]], [ids[0], 9999], []):
        with db.write() as s, pytest.raises(ValueError):
            record_batch(
                s, bad, purpose="screen", backend="b", model="m", prompt_version="p",
                schema_version="s", seed=1, now=NOW,
            )  # fmt: skip


def test_unscreened_item_says_so(db: Database) -> None:
    ids = _notes(db, 1)
    with db.read() as s:
        status = build_trace(s, ids[0]).status
    assert status.fell_out_at == "screen"
    assert status.explanation == NOT_SCREENED
    assert "step 2" in status.explanation
    assert status.ingested and not status.embedded and not status.screened


# --- Why not? --------------------------------------------------------------------------------


def test_why_not_finds_by_any_id_form(db: Database) -> None:
    _source(db, "arxiv")
    [item_id] = _store(db, "arxiv", _paper())
    for pasted in (
        "https://arxiv.org/abs/2611.01234",
        "https://arxiv.org/pdf/2611.01234v3.pdf",
        "arXiv:2611.01234",
        "2611.01234",
        "10.48550/arXiv.2611.01234",
        "https://doi.org/10.48550/arXiv.2611.01234",
    ):
        with db.read() as s:
            result = why_not(db, s, pasted, now=NOW)
            assert result.outcome == "found", pasted
            assert [t.item.id for t in result.traces] == [item_id], pasted


def test_why_not_finds_an_item_by_its_page_url(db: Database) -> None:
    _source(db, "github_issues", hosts=("github.com", "api.github.com"), role="problem")
    issue = RawRecord(
        external_id="acme/widgets#7",
        kind="issue",
        url="https://github.com/acme/widgets/issues/7",
        title="Widget hangs",
        ids=(("gh_issue", "acme/widgets#7"),),
    )
    [item_id] = _store(db, "github_issues", issue)
    with db.read() as s:
        result = why_not(db, s, "https://github.com/acme/widgets/issues/7?utm_source=x", now=NOW)
        assert result.outcome == "found"
        assert [t.item.id for t in result.traces] == [item_id]


def test_why_not_finds_an_item_by_a_stored_url_that_carries_no_id(db: Database) -> None:
    _source(db, "example", hosts=("example.org",))
    record = RawRecord(
        external_id="p1", kind="page", url="https://example.org/post/1", title="A post"
    )
    [item_id] = _store(db, "example", record)
    with db.read() as s:
        result = why_not(db, s, "https://example.org/post/1/", now=NOW)
        assert result.outcome == "found"
        assert [t.item.id for t in result.traces] == [item_id]


def test_unresolved_link_target_is_not_found_but_lists_who_mentions_it(db: Database) -> None:
    _source(db, "arxiv")
    _source(db, "hackernews", role="attention", hosts=("news.ycombinator.com",))
    story = RawRecord(
        external_id="42",
        kind="story",
        url="https://news.ycombinator.com/item?id=42",
        title="Show HN: sparse attention on a Cortex-M4",
        ids=(("hn", "42"),),
        links=(("mentions", "arxiv", "2611.09999"),),
    )
    [story_id] = _store(db, "hackernews", story)
    with db.read() as s:
        result = why_not(db, s, "https://arxiv.org/abs/2611.09999", now=NOW)
    assert result.outcome == "not_ingested"
    assert result.traces == []
    assert result.mentioned_by == [(story_id, "Show HN: sparse attention on a Cortex-M4")]
    assert ("arxiv", "2611.09999") in result.parsed


def test_why_not_offers_title_candidates(db: Database) -> None:
    ids = _notes(db, 8)
    with db.read() as s:
        result = why_not(db, s, "note number", now=NOW)
        nothing = why_not(db, s, "zzyzx unmatched words", now=NOW)
        empty = why_not(db, s, "   ", now=NOW)
    assert result.outcome == "candidates"
    assert result.parsed == [] and result.traces == [] and result.reasons == []
    assert len(result.candidates) == 5
    assert {c[0] for c in result.candidates} <= set(ids)
    assert all(title.startswith("Note number") for _id, title in result.candidates)
    for blank in (nothing, empty):
        assert blank.outcome == "not_ingested"
        assert blank.reasons == ["Nothing stored matches this text."]


def test_why_not_explains_a_blocked_source(db: Database) -> None:
    with db.write() as s:
        sync_registry(s, load_registry(), Settings(), now=NOW)
    with db.read() as s:
        result = why_not(db, s, "https://openreview.net/forum?id=abc123", now=NOW)
    assert result.outcome == "not_ingested"
    assert any("HTTP 403 without a token" in reason for reason in result.reasons)
    assert any("OpenReview" in reason and "blocked" in reason for reason in result.reasons)
    assert not any("was running" in reason for reason in result.reasons)


def test_why_not_says_when_no_source_reads_the_reference(db: Database) -> None:
    _source(db, "arxiv")
    with db.read() as s:
        result = why_not(db, s, "https://example.com/some/page", now=NOW)
    assert result.reasons == ["No source reads this kind of reference yet."]


def test_why_not_reports_a_coverage_gap(db: Database) -> None:
    sid = _source(db, "arxiv", interval_s=12 * 3600, created_at=T0 - 41 * HOUR)
    _run(db, sid, T0 - 40 * HOUR)
    _run(db, sid, T0 - 2 * HOUR)  # 38 hours after the first: longer than 3 x 12 h
    with db.read() as s:
        result = why_not(db, s, "https://arxiv.org/abs/2612.00001", now=T0)
    gaps = [r for r in result.reasons if "No successful run between" in r]
    assert gaps == [
        "arxiv: No successful run between 2026-11-29 08:00 UTC and 2026-11-30 22:00 UTC."
    ]
    assert not any("was running" in r for r in result.reasons)


def test_why_not_says_the_source_was_running_when_nothing_else_explains(db: Database) -> None:
    sid = _source(db, "arxiv", interval_s=12 * 3600, created_at=T0 - 31 * HOUR)
    for hours in (30, 18, 6):
        _run(db, sid, T0 - hours * HOUR)
    with db.read() as s:
        result = why_not(db, s, "https://arxiv.org/abs/2612.00001", now=T0)
    assert result.reasons == ["arxiv: The source was running. This may be a miss: record it."]


def test_why_not_makes_no_request(db: Database, monkeypatch: pytest.MonkeyPatch) -> None:
    sid = _source(db, "arxiv")
    _run(db, sid, T0 - 2 * HOUR)

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("a network call was attempted")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    with db.read() as s:
        for pasted in ("https://arxiv.org/abs/2612.00001", "10.1101/2026.01.01.000001"):
            assert why_not(db, s, pasted, now=T0).outcome == "not_ingested"


def test_arxiv_id_older_than_the_intake_month_is_explained(db: Database) -> None:
    sid = _source(db, "arxiv")
    _run(db, sid, datetime(2026, 12, 10, 8, 0, tzinfo=UTC))  # window began 7 days before: 3 Dec
    with db.read() as s:
        old = why_not(db, s, "arXiv:2611.01234", now=datetime(2026, 12, 11, tzinfo=UTC))
    assert "arxiv: Submitted before intake began in December 2026." in old.reasons
    assert not any("No successful run" in r or "was running" in r for r in old.reasons)


def test_arxiv_id_of_the_intake_month_is_never_called_too_old(db: Database) -> None:
    sid = _source(db, "arxiv")
    # Intake began on 26 Nov (7 days before 3 Dec): every id of November or later is in range.
    _run(db, sid, datetime(2026, 12, 3, 8, 0, tzinfo=UTC))
    with db.read() as s:
        november = why_not(db, s, "arXiv:2611.00001", now=datetime(2026, 12, 3, 9, tzinfo=UTC))
        december = why_not(db, s, "arXiv:2612.00001", now=datetime(2026, 12, 3, 9, tzinfo=UTC))
        october = why_not(db, s, "arXiv:2610.99999", now=datetime(2026, 12, 3, 9, tzinfo=UTC))
    for result in (november, december):
        assert not any("Submitted before" in r for r in result.reasons)
    assert "arxiv: Submitted before intake began in November 2026." in october.reasons


def test_intake_month_uses_first_lookback_days_and_the_first_cursorless_run(db: Database) -> None:
    sid = _source(db, "arxiv", config={"first_lookback_days": 30})
    # A first run that ended without completing, then the first complete run, which had a cursor.
    _run(db, sid, datetime(2026, 12, 2, 8, 0, tzinfo=UTC), complete=False)
    _run(db, sid, datetime(2026, 12, 3, 8, 0, tzinfo=UTC), window_from='{"groups": {}}')
    with db.read() as s:
        result = why_not(db, s, "arXiv:2611.00001", now=datetime(2026, 12, 3, 9, tzinfo=UTC))
        older = why_not(db, s, "arXiv:2610.00001", now=datetime(2026, 12, 3, 9, tzinfo=UTC))
    # 2 Dec minus 30 days is 2 Nov, so intake began in November.
    assert not any("Submitted before" in r for r in result.reasons)
    assert "arxiv: Submitted before intake began in November 2026." in older.reasons


# --- coverage gaps ---------------------------------------------------------------------------


def test_snapshot_source_shows_a_gap_after_two_missed_polls(db: Database) -> None:
    snapshot = _source(
        db, "hackernews", interval_s=3600, created_at=T0 - HOUR // 2, hosts=("hn.algolia.com",)
    )
    cursor = _source(db, "arxiv", interval_s=3600, created_at=T0 - HOUR // 2)
    for sid in (snapshot, cursor):
        _run(db, sid, T0)
        _run(db, sid, T0 + 2.5 * HOUR)
    now = T0 + 3 * HOUR
    with db.read() as s:
        assert coverage_gaps(s, snapshot, now=now) == [(T0, T0 + 2.5 * HOUR)]
        # a cursor source makes the gap up on its next run: 2.5 h is under 3 intervals
        assert coverage_gaps(s, cursor, now=now) == []
        assert coverage_gaps(s, cursor, now=now, factor=1.5) == [(T0, T0 + 2.5 * HOUR)]


def test_time_before_the_first_success_is_a_gap(db: Database) -> None:
    sid = _source(db, "hackernews", interval_s=3600, created_at=T0, hosts=("hn.algolia.com",))
    _run(db, sid, T0 + 5 * HOUR)
    with db.read() as s:
        assert coverage_gaps(s, sid, now=T0 + 5 * HOUR + HOUR // 2) == [(T0, T0 + 5 * HOUR)]


def test_time_since_the_last_success_is_a_gap_and_a_source_never_run_is_one(
    db: Database,
) -> None:
    ran = _source(db, "hackernews", interval_s=3600, created_at=T0 - 9 * HOUR, hosts=("a",))
    never = _source(db, "arxiv", interval_s=3600, created_at=T0 - 9 * HOUR)
    _run(db, ran, T0 - 9 * HOUR + HOUR // 2)
    with db.read() as s:
        assert coverage_gaps(s, ran, now=T0) == [(T0 - 9 * HOUR + HOUR // 2, T0)]
        assert coverage_gaps(s, never, now=T0) == [(T0 - 9 * HOUR, T0)]


def test_gaps_lie_between_complete_runs_only(db: Database) -> None:
    sid = _source(db, "arxiv", interval_s=3600, created_at=T0)
    _run(db, sid, T0 + HOUR)
    _run(db, sid, T0 + 5 * HOUR, complete=False)  # a run cut short does not close the gap
    _run(db, sid, T0 + 6 * HOUR, complete=None)  # a run still going does not either
    _run(db, sid, T0 + 8 * HOUR)
    with db.read() as s:
        assert coverage_gaps(s, sid, now=T0 + 9 * HOUR) == [(T0 + HOUR, T0 + 8 * HOUR)]


def test_gap_after_a_long_sleep_is_listed(db: Database) -> None:
    sid = _source(db, "arxiv", interval_s=6 * 3600, created_at=T0)
    _run(db, sid, T0)
    _run(db, sid, T0 + 30 * HOUR)
    with db.read() as s:
        assert coverage_gaps(s, sid, now=T0 + 31 * HOUR) == [(T0, T0 + 30 * HOUR)]


# --- the missed log --------------------------------------------------------------------------


def test_missed_item_is_stored_with_its_failing_stage(db: Database) -> None:
    _source(db, "arxiv")
    [item_id] = _store(db, "arxiv", _paper())
    with db.write() as s:
        absent = record_missed(s, "https://arxiv.org/abs/2612.00001", "should be here", now=NOW)
        known = record_missed(s, "arXiv:2611.01234", "never surfaced", now=NOW + HOUR)
        text = record_missed(s, "a paper about vibration sensing", "", now=NOW + 2 * HOUR)
    with db.read() as s:
        rows = {row.id: row for row in s.scalars(select(MissedItem))}
        assert len(rows) == 3
        assert (rows[absent].failing_stage, rows[absent].note) == ("ingest", "should be here")
        assert (rows[absent].scheme, rows[absent].value) == ("arxiv", "2612.00001")
        assert rows[absent].reference == "https://arxiv.org/abs/2612.00001"
        assert rows[absent].noted_at == NOW
        assert rows[known].failing_stage == build_trace(s, item_id).status.fell_out_at == "screen"
        assert (rows[text].scheme, rows[text].value, rows[text].failing_stage) == (
            None,
            None,
            "ingest",
        )
    with db.write() as s, pytest.raises(ValueError):
        record_missed(s, "  ", "nothing", now=NOW)


# --- which sources a reference is blamed on ---------------------------------------------------


def _healthy(db: Database, key: str, name: str, hosts: tuple[str, ...], **kwargs: Any) -> int:
    """A source that ran a moment ago: nothing but the reference itself can explain a miss."""
    sid = _source(db, key, name=name, hosts=hosts, created_at=T0 - 2 * HOUR, **kwargs)
    _run(db, sid, T0 - HOUR)
    return sid


def _reasons(db: Database, reference: str) -> list[str]:
    with db.read() as s:
        result = why_not(db, s, reference, now=T0)
    assert result.outcome == "not_ingested"
    return result.reasons


def test_source_that_never_ran_is_a_gap_whatever_its_length(db: Database) -> None:
    fresh = _source(db, "arxiv", name="arXiv", created_at=T0 - HOUR)  # 1 h, far under 3 x 12 h
    assert fresh
    expected = "arXiv: No successful run between 2026-11-30 23:00 UTC and 2026-12-01 00:00 UTC."
    assert _reasons(db, "https://arxiv.org/abs/2612.00001") == [expected]
    with db.read() as s:
        assert coverage_gaps(s, fresh, now=T0) == []  # the definition of a gap is unchanged
    _run(db, fresh, T0 - HOUR // 2, complete=False)  # a failed run is no success either
    assert _reasons(db, "https://arxiv.org/abs/2612.00001") == [expected]


def test_a_doi_of_another_publisher_names_no_source(db: Database) -> None:
    _healthy(db, "arxiv", "arXiv", ("arxiv.org",))
    _healthy(db, "biorxiv", "bioRxiv", ("www.biorxiv.org",))
    _healthy(db, "medrxiv", "medRxiv", ("www.medrxiv.org",))
    assert _reasons(db, "10.1145/3580305.3599999") == [
        "No source reads this kind of reference yet."
    ]


def test_a_biorxiv_prefix_doi_names_both_servers(db: Database) -> None:
    _healthy(db, "biorxiv", "bioRxiv", ("www.biorxiv.org",))
    _healthy(db, "medrxiv", "medRxiv", ("www.medrxiv.org",))
    reasons = _reasons(db, "10.1101/2026.01.01.000001")
    assert [r.split(":")[0] for r in reasons] == ["bioRxiv", "medRxiv"]


def test_an_arxiv_doi_gets_only_the_arxiv_reasons(db: Database) -> None:
    sid = _source(db, "arxiv", name="arXiv", created_at=T0 - 20 * 24 * HOUR)
    _run(db, sid, datetime(2026, 11, 20, 8, 0, tzinfo=UTC))  # intake began on 13 Nov
    _healthy(db, "biorxiv", "bioRxiv", ("www.biorxiv.org",))
    _healthy(db, "medrxiv", "medRxiv", ("www.medrxiv.org",))
    assert _reasons(db, "10.48550/arXiv.2610.99999") == [
        "arXiv: Submitted before intake began in November 2026."
    ]
    reasons = _reasons(db, "10.48550/arXiv.2611.09999")
    assert reasons
    assert all(r.startswith("arXiv: ") for r in reasons)


def test_a_biorxiv_url_gets_only_the_biorxiv_reasons(db: Database) -> None:
    _healthy(db, "biorxiv", "bioRxiv", ("api.biorxiv.org", "www.biorxiv.org"))
    _healthy(db, "medrxiv", "medRxiv", ("api.biorxiv.org", "www.medrxiv.org"))
    reasons = _reasons(db, "https://www.biorxiv.org/content/10.1101/2026.01.01.000001v1")
    assert reasons == ["bioRxiv: The source was running. This may be a miss: record it."]


def test_a_github_issue_url_gets_only_the_issue_source(db: Database) -> None:
    hosts = ("api.github.com", "github.com")
    _healthy(db, "github_releases", "GitHub releases", hosts, role="technology")
    _healthy(db, "github_issues", "GitHub issues", hosts, role="problem")
    reasons = _reasons(db, "https://github.com/acme/widgets/issues/99")
    assert reasons == ["GitHub issues: The source was running. This may be a miss: record it."]
    both = _reasons(db, "https://github.com/acme/widgets")  # a repo: either could carry it
    assert [r.split(":")[0] for r in both] == ["GitHub releases", "GitHub issues"]


def _resolver_world(db: Database) -> None:
    """The registry's shape: doi.org belongs to a planned Crossref row, not to a paper source."""
    _source(
        db, "crossref", name="Crossref", hosts=("api.crossref.org", "doi.org"),
        state="planned", reason="connector not built",
    )  # fmt: skip
    sid = _source(db, "arxiv", name="arXiv", created_at=T0 - 20 * 24 * HOUR)
    _run(db, sid, datetime(2026, 11, 20, 8, 0, tzinfo=UTC))  # intake began on 13 Nov
    _healthy(db, "biorxiv", "bioRxiv", ("www.biorxiv.org",))
    _healthy(db, "medrxiv", "medRxiv", ("www.medrxiv.org",))


def test_a_doi_org_url_of_an_arxiv_doi_reaches_arxiv_only(db: Database) -> None:
    _resolver_world(db)
    reasons = _reasons(db, "https://doi.org/10.48550/arXiv.2610.99999")
    assert reasons == ["arXiv: Submitted before intake began in November 2026."]


def test_a_doi_org_url_of_a_biorxiv_doi_reaches_both_servers(db: Database) -> None:
    _resolver_world(db)
    reasons = _reasons(db, "https://doi.org/10.1101/2026.01.01.000001")
    assert [r.split(":")[0] for r in reasons] == ["bioRxiv", "medRxiv"]


def test_a_doi_org_url_of_another_doi_keeps_the_resolver_host(db: Database) -> None:
    _resolver_world(db)
    reasons = _reasons(db, "https://doi.org/10.1145/3580305.3599999")
    assert reasons == ["Crossref is planned: connector not built."]


def test_a_repository_that_fails_in_every_run_is_a_gap_of_its_own(db: Database) -> None:
    # Final review finding 19: one repository failed every six hours while its siblings
    # succeeded, and "Why not?" said the source was running.
    hosts = ("api.github.com", "github.com")
    sid = _source(
        db, "github_issues", name="GitHub issues", hosts=hosts, role="problem",
        interval_s=6 * 3600, created_at=T0 - 73 * HOUR,
        config={"repos": ["acme/widgets", "acme/other"]},
    )  # fmt: skip
    for hours in range(72, 0, -6):
        _run(db, sid, T0 - hours * HOUR, error="repository acme/widgets: HTTP 404")
    reasons = _reasons(db, "https://github.com/acme/widgets/issues/5")
    assert not any("was running" in r for r in reasons)
    assert any(
        "repository acme/widgets failed in 12 runs" in r and "HTTP 404" in r for r in reasons
    )
    assert (
        "GitHub issues: No successful run that read repository acme/widgets between "
        "2026-11-27 23:00 UTC and 2026-12-01 00:00 UTC." in reasons
    )
    # Its sibling was read in every run: nothing explains a miss there.
    assert _reasons(db, "https://github.com/acme/other/issues/5") == [
        "GitHub issues: The source was running. This may be a miss: record it."
    ]
