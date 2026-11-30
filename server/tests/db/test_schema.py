from __future__ import annotations

import shutil
import sqlite3
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, StatementError

from tests.conftest import NOW
from tnl import cli
from tnl.db import Database, migrate
from tnl.db.migrate import check, upgrade
from tnl.db.models import (
    Base,
    Event,
    Item,
    Source,
    SourceRun,
    WorkJob,
)

TABLES = {
    "sources",
    "items",
    "item_sources",
    "item_ids",
    "links",
    "observations",
    "traces",
    "screen_batches",
    "screen_batch_items",
    "screen_results",
    "llm_calls",
    "llm_cache",
    "llm_backends",
    "work_queue",
    "schedules",
    "source_runs",
    "rejected_records",
    "http_cache",
    "embeddings",
    "embed_failures",
    "demand_evidence",
    "missed_items",
    "events",
}


def _names(db: Database) -> set[str]:
    with db.read() as s:
        rows = s.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).all()
    return {r[0] for r in rows}


def _source(key: str = "arxiv") -> Source:
    return Source(
        key=key,
        name=key,
        role="technology",
        connector="arxiv",
        config={},
        state="active",
        interval_s=3600,
        created_at=NOW,
    )


def _item(source_id: int, title: str = "Energy harvesting sensor", **kw: object) -> Item:
    return Item(
        source_id=source_id,
        kind="paper",
        url=f"https://example.org/{title}",
        title=title,
        body="A body about radios",
        authors=[],
        first_seen_at=NOW,
        content_hash="h",
        **kw,
    )


def _add_item(db: Database, title: str = "Energy harvesting sensor", **kw: object) -> int:
    with db.write() as s:
        source = _source()
        s.add(source)
        s.flush()
        item = _item(source.id, title, **kw)
        s.add(item)
        s.flush()
        return item.id


def _job(key: str | None, state: str) -> WorkJob:
    return WorkJob(kind="k", payload={}, dedupe_key=key, state=state, run_after=NOW, created_at=NOW)


def test_upgrade_creates_every_table(tmp_path: Path) -> None:
    database = Database(tmp_path / "t.db")
    head = upgrade(database)
    assert head == "0001"
    names = _names(database)
    assert TABLES <= names
    assert "items_fts" in names
    assert database.vec_available
    assert "item_vec" in names
    assert {t.name for t in Base.metadata.sorted_tables} == TABLES
    assert len(TABLES) == 23
    database.dispose()


def test_upgrade_without_sqlite_vec_skips_item_vec(tmp_path: Path) -> None:
    database = Database(tmp_path / "t.db", load_vec=False)
    upgrade(database)
    names = _names(database)
    assert "items_fts" in names
    assert "item_vec" not in names
    assert not any(n.startswith("item_vec") for n in names)
    database.dispose()


def test_upgrade_twice_is_a_no_op(tmp_path: Path) -> None:
    database = Database(tmp_path / "t.db")
    backups = tmp_path / "backups"
    assert upgrade(database, backup_dir=backups) == "0001"
    assert upgrade(database, backup_dir=backups) == "0001"
    with database.read() as s:
        assert s.execute(text("SELECT version_num FROM alembic_version")).all() == [("0001",)]
    assert not backups.exists()  # an empty database and an up-to-date one need no copy
    database.dispose()


def test_models_match_the_migration(db: Database) -> None:
    with db.read() as s:
        context = MigrationContext.configure(
            s.connection(),
            opts={"compare_type": True, "include_object": migrate.include_object},
        )
        assert compare_metadata(context, Base.metadata) == []


def test_fts_follows_inserts(db: Database) -> None:
    item_id = _add_item(db)
    with db.read() as s:
        hits = s.execute(text("SELECT rowid FROM items_fts WHERE items_fts MATCH 'sensors'")).all()
    assert hits == [(item_id,)]  # the porter stemmer matches "sensors" to "sensor"


def test_fts_follows_updates_and_deletes(db: Database) -> None:
    item_id = _add_item(db)
    with db.write() as s:
        s.get_one(Item, item_id).latest_text = "Quantum thermometer revision"
    match = text("SELECT rowid FROM items_fts WHERE items_fts MATCH :q")
    with db.read() as s:
        assert s.execute(match, {"q": "thermometer"}).all() == [(item_id,)]
        assert s.execute(match, {"q": "radios"}).all() == [(item_id,)]  # body still indexed
    with db.write() as s:
        s.get_one(Item, item_id).title = "Wind turbine"
    with db.read() as s:
        assert s.execute(match, {"q": "sensor"}).all() == []
        assert s.execute(match, {"q": "turbine"}).all() == [(item_id,)]
    with db.write() as s:
        s.execute(text("DELETE FROM items WHERE id = :i"), {"i": item_id})
    with db.read() as s:
        assert s.execute(match, {"q": "turbine"}).all() == []


def test_two_active_jobs_cannot_share_a_dedupe_key(db: Database) -> None:
    with db.write() as s:
        s.add(_job("embed", "done"))
        s.add(_job("embed", "queued"))  # a done job with that key does not block
        s.add(_job(None, "queued"))
        s.add(_job(None, "queued"))  # no key, no limit
    with pytest.raises(IntegrityError), db.write() as s:
        s.add(_job("embed", "leased"))
    with db.write() as s:
        s.add(_job("other", "leased"))
    with pytest.raises(IntegrityError), db.write() as s:
        s.add(_job("other", "queued"))


def test_check_constraint_refuses_an_unknown_state(db: Database) -> None:
    with pytest.raises(IntegrityError), db.write() as s:
        s.add(_job("x", "finished"))


def test_naive_datetime_is_rejected(db: Database) -> None:
    with pytest.raises(StatementError, match="naive datetime"), db.write() as s:
        s.add(Event(at=datetime(2026, 12, 1, 12, 0), type="t", data={}))


def test_datetime_round_trips_as_aware_utc(db: Database) -> None:
    local = datetime(2026, 12, 1, 14, 30, 5, 123456, tzinfo=timezone(timedelta(hours=2)))
    with db.write() as s:
        s.add(Event(at=local, type="t", data={"a": 1}))
    with db.read() as s:
        event = s.scalars(select(Event)).one()
        assert event.at == local
        assert event.at.tzinfo is not None
        assert event.at.utcoffset() == timedelta(0)
        assert event.at.hour == 12
        stored = s.execute(text("SELECT at FROM events")).scalar_one()
    assert stored == "2026-12-01T12:30:05.123456+00:00"


def test_a_null_json_is_sql_null_and_a_null_datetime_stays_none(db: Database) -> None:
    with db.write() as s:
        source = _source()
        s.add(source)
        s.flush()
        assert source.cursor is None and source.last_success_at is None
    with db.read() as s:
        assert s.execute(text("SELECT cursor, resume, last_success_at FROM sources")).one() == (
            None,
            None,
            None,
        )
        row = s.scalars(select(Source)).one()
        assert row.hosts == [] and row.consecutive_failures == 0


def test_rulings_columns_exist(db: Database) -> None:
    with db.read() as s:
        sources = {r[1] for r in s.execute(text("PRAGMA table_info(sources)"))}
        rejected = {r[1] for r in s.execute(text("PRAGMA table_info(rejected_records)"))}
        runs = {r[1] for r in s.execute(text("PRAGMA table_info(source_runs)"))}
    assert "hosts" in sources and "raw_hash" in rejected and "complete" in runs
    with db.write() as s:
        source = _source()
        s.add(source)
        s.flush()
        for n in range(2):
            s.execute(
                text(
                    "INSERT INTO rejected_records (source_id, at, reason, raw, raw_hash) "
                    "VALUES (:s, :at, 'r', x'00', :h)"
                ),
                {"s": source.id, "at": NOW.isoformat(), "h": f"hash{n}"},
            )
    with pytest.raises(IntegrityError), db.write() as s:
        s.execute(
            text(
                "INSERT INTO rejected_records (source_id, at, reason, raw, raw_hash) "
                "VALUES (1, :at, 'r', x'00', 'hash0')"
            ),
            {"at": NOW.isoformat()},
        )


def test_upgrade_backs_up_a_non_empty_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = Database(tmp_path / "t.db")
    upgrade(database)
    _add_item(database)

    scripts = tmp_path / "scripts"
    shutil.copytree(migrate.MIGRATIONS_DIR, scripts, ignore=shutil.ignore_patterns("__pycache__"))
    (scripts / "versions" / "0002_stub.py").write_text(
        'from alembic import op\n\nrevision = "0002"\ndown_revision = "0001"\n'
        "branch_labels = None\ndepends_on = None\n\n\n"
        'def upgrade() -> None:\n    op.execute("CREATE TABLE stub (id INTEGER)")\n\n\n'
        "def downgrade() -> None:\n    pass\n"
    )
    monkeypatch.setattr(migrate, "MIGRATIONS_DIR", scripts)

    backups = tmp_path / "backups"
    assert upgrade(database, backup_dir=backups) == "0002"
    assert "stub" in _names(database)
    files = list(backups.iterdir())
    assert len(files) == 1
    copy = sqlite3.connect(files[0])
    try:
        assert copy.execute("SELECT version_num FROM alembic_version").fetchall() == [("0001",)]
        assert copy.execute("SELECT count(*) FROM items").fetchone() == (1,)
    finally:
        copy.close()
    database.dispose()


def test_upgrade_of_an_empty_database_makes_no_backup(tmp_path: Path) -> None:
    database = Database(tmp_path / "t.db")
    upgrade(database, backup_dir=tmp_path / "backups")
    assert not (tmp_path / "backups").exists()
    database.dispose()


def test_check_is_clean_on_a_fresh_database(db: Database) -> None:
    assert check(db, now=NOW) == []
    _add_item(db)
    assert check(db, now=NOW) == []


def test_check_reports_fts_drift(db: Database) -> None:
    _add_item(db)
    with db.write() as s:  # take the item out of the index behind the triggers' back
        s.execute(
            text(
                "INSERT INTO items_fts(items_fts, rowid, title, body, latest_text) "
                "SELECT 'delete', id, title, body, latest_text FROM items"
            )
        )
    problems = check(db, now=NOW)
    assert len(problems) == 1
    assert "search index" in problems[0]


def test_check_reports_a_vector_without_an_embedding(db: Database) -> None:
    import sqlite_vec

    blob = sqlite_vec.serialize_float32([0.0] * 384)
    with db.write() as s:
        s.execute(text("INSERT INTO item_vec(item_id, embedding) VALUES (7, :v)"), {"v": blob})
    problems = check(db, now=NOW)
    assert len(problems) == 1
    assert "item_vec" in problems[0]


def test_check_reports_expired_leases_and_unfinished_runs(db: Database) -> None:
    with db.write() as s:
        source = _source()
        s.add(source)
        s.flush()
        late = _job("a", "leased")
        late.lease_until = NOW - timedelta(minutes=1)
        fine = _job("b", "leased")
        fine.lease_until = NOW + timedelta(minutes=1)
        s.add_all([late, fine])
        s.add(
            SourceRun(
                source_id=source.id,
                started_at=NOW,
                outcome="running",
                pages=0,
                records_seen=0,
                items_new=0,
                items_seen_again=0,
                versions=0,
                rejected=0,
            )
        )
    problems = check(db, now=NOW)
    assert len(problems) == 2
    assert any("lease" in p for p in problems)
    assert any("running" in p for p in problems)


def test_check_reports_a_database_that_is_not_migrated(tmp_path: Path) -> None:
    database = Database(tmp_path / "t.db")
    problems = check(database, now=NOW)
    assert len(problems) == 1
    assert "tnl db upgrade" in problems[0]
    database.dispose()


def test_cli_upgrade_and_check(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "var" / "tnl.db"
    assert cli.main(["db", "upgrade", "--db", str(path)]) == 0
    assert path.is_file()
    capsys.readouterr()
    assert cli.main(["db", "check", "--db", str(path)]) == 0
    assert capsys.readouterr().out == ""


def test_cli_check_reports_problems_and_a_missing_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "nope.db"
    assert cli.main(["db", "check", "--db", str(missing)]) == 1
    assert "no database" in capsys.readouterr().out
    assert not missing.exists()  # a check never creates the file

    path = tmp_path / "tnl.db"
    cli.main(["db", "upgrade", "--db", str(path)])
    database = Database(path)
    with database.write() as s:
        run = SourceRun(
            source_id=1,
            started_at=datetime.now(UTC),
            outcome="running",
            pages=0,
            records_seen=0,
            items_new=0,
            items_seen_again=0,
            versions=0,
            rejected=0,
        )
        s.add(_source())
        s.add(run)
    database.dispose()
    capsys.readouterr()
    assert cli.main(["db", "check", "--db", str(path)]) == 1
    assert "running" in capsys.readouterr().out
