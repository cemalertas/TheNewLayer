from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select

from tests.conftest import NOW
from tnl import events, queue
from tnl.db import Database
from tnl.db.models import Event, WorkJob


def _enqueue(db: Database, kind: str = "k", **kw: object) -> int:
    with db.write() as s:
        job_id = queue.enqueue(s, kind, {"n": 1}, now=NOW, **kw)  # type: ignore[arg-type]
    assert job_id is not None
    return job_id


def _claim(db: Database, owner: str, now: object = NOW, **kw: object) -> list[queue.Job]:
    with db.write() as s:
        return queue.claim(s, owner=owner, now=now, **kw)  # type: ignore[arg-type]


def _row(db: Database, job_id: int) -> WorkJob:
    with db.read() as s:
        job = s.get(WorkJob, job_id)
        assert job is not None
        s.expunge(job)  # keeps its loaded values after the read session ends
        return job


def _dead_events(db: Database) -> list[Event]:
    with db.read() as s:
        found = list(s.scalars(select(Event).where(Event.type == "job.dead").order_by(Event.id)))
        s.expunge_all()
        return found


def test_claim_is_exclusive(db: Database) -> None:
    job_id = _enqueue(db)
    first = _claim(db, "a")
    second = _claim(db, "b")
    assert [j.id for j in first] == [job_id]
    assert second == []
    assert first[0] == queue.Job(
        id=job_id, kind="k", payload={"n": 1}, attempts=0, max_attempts=5, lease_owner="a"
    )
    row = _row(db, job_id)
    assert row.state == "leased"
    assert row.lease_owner == "a"
    assert row.lease_until == NOW + timedelta(seconds=300)
    assert row.started_at == NOW


def test_claim_respects_run_after_and_priority(db: Database) -> None:
    later = _enqueue(db, run_after=NOW + timedelta(seconds=10), priority=9)
    low = _enqueue(db, priority=0)
    high = _enqueue(db, priority=5)
    low2 = _enqueue(db, priority=0)
    other_kind = _enqueue(db, kind="other", priority=7)

    assert [j.id for j in _claim(db, "a", kinds=["k"], limit=10)] == [high, low, low2]
    assert [j.id for j in _claim(db, "a", limit=10)] == [other_kind]
    assert _claim(db, "a", now=NOW + timedelta(seconds=9)) == []
    assert [j.id for j in _claim(db, "a", now=NOW + timedelta(seconds=10))] == [later]


def test_claim_respects_the_limit(db: Database) -> None:
    ids = [_enqueue(db) for _ in range(3)]
    assert [j.id for j in _claim(db, "a", limit=2)] == ids[:2]
    assert [j.id for j in _claim(db, "a", limit=2)] == ids[2:]


def test_claim_skips_excluded_ids(db: Database) -> None:
    first = _enqueue(db)
    second = _enqueue(db)
    assert [j.id for j in _claim(db, "a", exclude={first})] == [second]
    # A worker whose own lease lapsed does not take its running job a second time.
    lapsed = NOW + timedelta(seconds=301)
    assert [j.id for j in _claim(db, "a", now=lapsed, exclude=[first, second])] == []
    assert _row(db, second).interrupts == 0
    assert [j.id for j in _claim(db, "a", now=lapsed, exclude=[first])] == [second]


def test_expired_lease_is_claimable_again(db: Database) -> None:
    job_id = _enqueue(db)
    _claim(db, "a")
    assert _claim(db, "b", now=NOW + timedelta(seconds=300)) == []  # not yet lapsed
    later = NOW + timedelta(seconds=301)
    taken = _claim(db, "b", now=later)
    assert [(j.id, j.lease_owner, j.attempts) for j in taken] == [(job_id, "b", 0)]
    row = _row(db, job_id)
    assert row.interrupts == 1
    assert row.attempts == 0
    assert row.lease_owner == "b"
    assert row.started_at == later


def test_late_worker_cannot_complete_a_job_it_lost(db: Database) -> None:
    job_id = _enqueue(db)
    _claim(db, "a")
    later = NOW + timedelta(seconds=301)
    _claim(db, "b", now=later)
    with db.write() as s:
        assert queue.complete(s, job_id, owner="a", now=later) is False
        assert queue.heartbeat(s, job_id, owner="a", now=later) is False
        assert queue.release(s, job_id, owner="a", now=later) is False
        assert queue.fail(s, job_id, owner="a", now=later, error="x") == "lost"
        assert queue.defer(s, job_id, owner="a", now=later, run_after=later, reason="r") == "lost"
    row = _row(db, job_id)
    assert (row.state, row.lease_owner, row.attempts, row.deferrals) == ("leased", "b", 0, 0)
    with db.write() as s:
        assert queue.complete(s, job_id, owner="b", now=later) is True
    row = _row(db, job_id)
    assert (row.state, row.finished_at, row.lease_owner, row.lease_until) == (
        "done",
        later,
        None,
        None,
    )
    with db.write() as s:  # a finished job is nobody's lease
        assert queue.complete(s, job_id, owner="b", now=later) is False


def test_heartbeat_extends_the_lease(db: Database) -> None:
    job_id = _enqueue(db)
    _claim(db, "a")
    beat = NOW + timedelta(seconds=200)
    with db.write() as s:
        assert queue.heartbeat(s, job_id, owner="a", now=beat, lease_s=300) is True
    assert _row(db, job_id).lease_until == beat + timedelta(seconds=300)
    assert _claim(db, "b", now=NOW + timedelta(seconds=301)) == []


def test_fail_requeues_with_backoff_then_dies(db: Database) -> None:
    job_id = _enqueue(db, max_attempts=2)
    _claim(db, "a")
    with db.write() as s:
        assert queue.fail(s, job_id, owner="a", now=NOW, error="ValueError: one") == "queued"
    row = _row(db, job_id)
    assert (row.state, row.attempts, row.last_error) == ("queued", 1, "ValueError: one")
    assert row.run_after == NOW + timedelta(seconds=60)
    assert (row.lease_owner, row.lease_until) == (None, None)
    assert _dead_events(db) == []

    retry = NOW + timedelta(seconds=60)
    assert [j.attempts for j in _claim(db, "a", now=retry)] == [1]
    with db.write() as s:
        assert queue.fail(s, job_id, owner="a", now=retry, error="ValueError: two") == "dead"
    row = _row(db, job_id)
    assert (row.state, row.attempts, row.last_error) == ("dead", 2, "ValueError: two")
    assert row.finished_at == retry
    [event] = _dead_events(db)
    assert event.at == retry
    assert event.data == {
        "job_id": job_id,
        "kind": "k",
        "reason": "attempts",
        "error": "ValueError: two",
    }


def test_fail_keeps_the_start_of_a_long_error(db: Database) -> None:
    job_id = _enqueue(db)
    _claim(db, "a")
    error = "E" * 3000 + "F" * 10_000
    with db.write() as s:
        queue.fail(s, job_id, owner="a", now=NOW, error=error)
    stored = _row(db, job_id).last_error
    assert stored is not None
    assert stored.startswith("E" * 3000)
    assert len(stored) < len(error)
    assert "13000" in stored  # the original length is named in the marker


def test_backoff_doubles_and_is_capped() -> None:
    assert [queue.backoff_s(n) for n in (1, 2, 3, 6, 7, 50)] == [
        60.0,
        120.0,
        240.0,
        1920.0,
        3600.0,
        3600.0,
    ]


def test_interrupted_final_attempt_is_not_lost(db: Database) -> None:
    job_id = _enqueue(db, max_attempts=2)
    _claim(db, "a")
    with db.write() as s:
        queue.fail(s, job_id, owner="a", now=NOW, error="x")
    retry = NOW + timedelta(seconds=60)
    _claim(db, "a", now=retry)  # the final attempt, then the process dies
    row = _row(db, job_id)
    assert (row.state, row.attempts) == ("leased", row.max_attempts - 1)

    with db.write() as s:
        assert queue.release_stale(s, now=retry, keep_owner="new") == 1
    row = _row(db, job_id)
    assert (row.state, row.attempts, row.interrupts) == ("queued", 1, 1)
    assert (row.lease_owner, row.lease_until) == (None, None)
    assert [(j.id, j.attempts) for j in _claim(db, "new", now=retry)] == [(job_id, 1)]


def test_poison_job_dies_after_five_interrupts(db: Database) -> None:
    job_id = _enqueue(db)
    for n in range(1, queue.MAX_INTERRUPTS):
        assert len(_claim(db, f"p{n}")) == 1
        with db.write() as s:
            assert queue.release_stale(s, now=NOW, keep_owner="survivor") == 1
        row = _row(db, job_id)
        assert (row.state, row.interrupts, row.attempts) == ("queued", n, 0)
    assert len(_claim(db, "p5")) == 1
    with db.write() as s:
        assert queue.release_stale(s, now=NOW, keep_owner="survivor") == 1
    row = _row(db, job_id)
    assert (row.state, row.interrupts, row.attempts) == ("dead", 5, 0)
    assert row.last_error == "interrupted 5 times"
    assert (row.lease_owner, row.finished_at) == (None, NOW)
    [event] = _dead_events(db)
    assert event.data == {
        "job_id": job_id,
        "kind": "k",
        "reason": "interrupts",
        "error": "interrupted 5 times",
    }
    assert _claim(db, "p6") == []


def test_lapsed_poison_job_is_not_handed_out_by_claim(db: Database) -> None:
    job_id = _enqueue(db)
    now = NOW
    for n in range(queue.MAX_INTERRUPTS):
        now += timedelta(seconds=301)
        taken = _claim(db, f"w{n}", now=now)
        assert [j.id for j in taken] == [job_id]
        assert _row(db, job_id).interrupts == n  # the first claim is not an interrupt
    # The fifth lapsed lease would be the fifth interrupt: the job dies instead of running.
    now += timedelta(seconds=301)
    assert _claim(db, "w5", now=now) == []
    row = _row(db, job_id)
    assert (row.state, row.interrupts, row.last_error) == ("dead", 5, "interrupted 5 times")
    assert (row.lease_owner, row.lease_until, row.finished_at) == (None, None, now)
    [event] = _dead_events(db)
    assert event.data["reason"] == "interrupts"


def _lease_with_four_interrupts(db: Database, owner: str, **kw: object) -> int:
    """A job leased to ``owner`` at ``NOW`` whose next interrupt is the last one."""
    job_id = _enqueue(db, **kw)
    for _ in range(1, queue.MAX_INTERRUPTS):
        _claim(db, "w")
        with db.write() as s:
            queue.release_stale(s, now=NOW)
    assert [j.id for j in _claim(db, owner)] == [job_id]
    assert _row(db, job_id).interrupts == queue.MAX_INTERRUPTS - 1
    return job_id


def test_selected_poison_job_dies_and_counts_against_the_limit(db: Database) -> None:
    poison = _lease_with_four_interrupts(db, "a", priority=1)
    healthy = _enqueue(db)
    later = NOW + timedelta(seconds=301)
    # The poison job is the one selected; it dies, so this claim returns nothing.
    assert _claim(db, "v", now=later) == []
    assert _row(db, poison).state == "dead"
    assert _row(db, healthy).state == "queued"
    assert [e.data["job_id"] for e in _dead_events(db)] == [poison]
    assert [j.id for j in _claim(db, "v", now=later)] == [healthy]


def test_claim_does_not_end_a_lease_it_did_not_select(db: Database) -> None:
    lapsed = _lease_with_four_interrupts(db, "a")
    urgent = _enqueue(db, priority=5)
    later = NOW + timedelta(seconds=301)
    assert [j.id for j in _claim(db, "b", now=later, limit=1)] == [urgent]
    row = _row(db, lapsed)
    assert (row.state, row.lease_owner, row.interrupts) == ("leased", "a", 4)
    assert _dead_events(db) == []
    with db.write() as s:
        assert queue.complete(s, lapsed, owner="a", now=later) is True
    assert _row(db, lapsed).state == "done"


def test_one_claim_can_lease_some_jobs_and_bury_others(db: Database) -> None:
    poison = _lease_with_four_interrupts(db, "a", priority=1)
    healthy = _enqueue(db)
    later = NOW + timedelta(seconds=301)
    with db.write() as s:
        taken = queue.claim(s, owner="b", now=later, limit=2)
        assert [j.id for j in taken] == [healthy]
        assert [e.data["job_id"] for e in events.read_since(s, 0)] == [poison]
    dead, leased = _row(db, poison), _row(db, healthy)
    assert (dead.state, dead.interrupts, dead.last_error) == ("dead", 5, "interrupted 5 times")
    assert (dead.lease_owner, dead.lease_until, dead.finished_at) == (None, None, later)
    assert dead.started_at == NOW  # the dying row keeps its last start
    assert (leased.state, leased.lease_owner, leased.interrupts) == ("leased", "b", 0)
    assert (leased.started_at, leased.lease_until) == (later, later + timedelta(seconds=300))
    assert (leased.finished_at, leased.last_error) == (None, None)


def test_defer_spends_no_attempt_and_is_bounded(db: Database) -> None:
    job_id = _enqueue(db)
    for _ in range(1, queue.MAX_DEFERRALS):
        [job] = _claim(db, "a")
        assert job.attempts == 0
        with db.write() as s:
            assert (
                queue.defer(s, job_id, owner="a", now=NOW, run_after=NOW, reason="more pages")
                == "queued"
            )
    row = _row(db, job_id)
    assert (row.state, row.attempts, row.deferrals) == ("queued", 0, queue.MAX_DEFERRALS - 1)
    assert row.last_error == "more pages"
    assert (row.lease_owner, row.lease_until) == (None, None)
    assert _dead_events(db) == []

    _claim(db, "a")
    with db.write() as s:
        assert (
            queue.defer(s, job_id, owner="a", now=NOW, run_after=NOW, reason="more pages") == "dead"
        )
    row = _row(db, job_id)
    assert (row.state, row.attempts, row.deferrals) == ("dead", 0, 500)
    assert row.last_error == "deferred 500 times"
    [event] = _dead_events(db)
    assert event.data == {
        "job_id": job_id,
        "kind": "k",
        "reason": "deferrals",
        "error": "deferred 500 times",
    }


def test_defer_sets_run_after(db: Database) -> None:
    job_id = _enqueue(db)
    _claim(db, "a")
    wake = NOW + timedelta(minutes=15)
    with db.write() as s:
        queue.defer(s, job_id, owner="a", now=NOW, run_after=wake, reason="rate limit")
    assert _row(db, job_id).run_after == wake
    assert _claim(db, "a", now=wake - timedelta(seconds=1)) == []
    assert len(_claim(db, "a", now=wake)) == 1


def test_release_counts_nothing(db: Database) -> None:
    job_id = _enqueue(db)
    _claim(db, "a")
    with db.write() as s:
        assert queue.release(s, job_id, owner="a", now=NOW) is True
    row = _row(db, job_id)
    assert (row.state, row.attempts, row.interrupts, row.deferrals) == ("queued", 0, 0, 0)
    assert (row.lease_owner, row.lease_until) == (None, None)
    assert [j.id for j in _claim(db, "b")] == [job_id]


def test_dedupe_blocks_active_duplicates_only(db: Database) -> None:
    first = _enqueue(db, dedupe_key="src:arxiv")
    with db.write() as s:
        assert queue.enqueue(s, "k", {}, now=NOW, dedupe_key="src:arxiv") is None
        assert queue.active_job_id(s, "src:arxiv") == first
        assert queue.active_job_id(s, "src:other") is None
    _claim(db, "a")
    with db.write() as s:  # a leased job still holds its key
        assert queue.enqueue(s, "k", {}, now=NOW, dedupe_key="src:arxiv") is None
        assert queue.complete(s, first, owner="a", now=NOW) is True
        assert queue.active_job_id(s, "src:arxiv") is None
    third = _enqueue(db, dedupe_key="src:arxiv")
    assert third != first
    with db.read() as s:
        assert queue.active_job_id(s, "src:arxiv") == third
    # Jobs without a key never block each other.
    assert _enqueue(db) != _enqueue(db)


def test_release_stale_requeues_other_owners(db: Database) -> None:
    mine = _enqueue(db)
    theirs = _enqueue(db)
    queued = _enqueue(db)
    _claim(db, "me", exclude=[theirs, queued])
    _claim(db, "dead-process", exclude=[queued])
    with db.write() as s:
        # Whatever its lease time: the lease of "dead-process" has not lapsed.
        assert queue.release_stale(s, now=NOW, keep_owner="me") == 1
    assert (_row(db, mine).state, _row(db, mine).lease_owner) == ("leased", "me")
    assert (_row(db, theirs).state, _row(db, theirs).interrupts) == ("queued", 1)
    assert (_row(db, queued).state, _row(db, queued).interrupts) == ("queued", 0)
    with db.write() as s:  # without keep_owner every lease is stale
        assert queue.release_stale(s, now=NOW) == 1
    assert (_row(db, mine).state, _row(db, mine).interrupts) == ("queued", 1)


def test_counts_by_kind_and_state(db: Database) -> None:
    a = _enqueue(db, kind="a")
    _enqueue(db, kind="a")
    _enqueue(db, kind="b")
    _claim(db, "w", kinds=["a"])
    with db.write() as s:
        queue.complete(s, a, owner="w", now=NOW)
        assert queue.counts(s) == {
            "a": {"queued": 1, "leased": 0, "done": 1, "dead": 0},
            "b": {"queued": 1, "leased": 0, "done": 0, "dead": 0},
        }


def test_functions_never_commit(db: Database) -> None:
    job_id = _enqueue(db)
    try:
        with db.write() as s:
            queue.claim(s, owner="a", now=NOW)
            queue.fail(s, job_id, owner="a", now=NOW, error="x")
            raise RuntimeError("roll back")
    except RuntimeError:
        pass
    row = _row(db, job_id)
    assert (row.state, row.attempts, row.lease_owner) == ("queued", 0, None)
