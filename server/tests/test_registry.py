"""The source registry: the packaged file, the sync rules and the schedules that follow."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tnl.config import Settings
from tnl.connectors import CONNECTORS
from tnl.db import Database
from tnl.db.models import ROLES, Schedule, Source
from tnl.intake import source_schedules
from tnl.registry import (
    SourceEntry,
    effective_state,
    is_runnable,
    load_registry,
    sync_registry,
)
from tnl.runtime import build_runtime

SPEC_KEYS = {
    # built in this plan
    "arxiv", "hf_daily_papers", "biorxiv", "medrxiv", "github_releases", "ietf_drafts",
    "nsf_awards", "nih_reporter", "github_issues", "stackexchange", "federal_register",
    "cpsc_recalls", "hackernews",
    # blocked
    "openreview", "sbir_awards", "sbir_solicitations", "fcc_eas", "dblp", "eur_lex",
    # planned
    "fda_maude", "eu_funding", "arxiv_oai", "openalex", "crossref", "semantic_scholar", "pypi",
    "crates_io", "gharchive", "zenodo", "openfda_510k", "nasa_t2", "clinicaltrials", "grants_gov",
    # needs a key or a contact address
    "sam_gov", "regulations_gov", "uspto_odp", "epo_ops", "nexar", "crossref_polite", "sec_edgar",
}  # fmt: skip
BUILT_IN_THIS_PLAN = (
    "arxiv", "hf_daily_papers", "biorxiv", "medrxiv", "github_releases", "ietf_drafts",
    "nsf_awards", "nih_reporter", "github_issues", "stackexchange", "federal_register",
    "cpsc_recalls", "hackernews",
)  # fmt: skip
RUNNABLE = {"active", "trial"}


def _entry(key: str, **fields: object) -> SourceEntry:
    base: dict[str, object] = {
        "key": key,
        "name": key.title(),
        "role": "technology",
        "connector": "selftest",  # registered in every process
        "interval_s": 3600,
        "config": {"pages": 1},
        "hosts": ("example.org",),
    }
    base.update(fields)
    return SourceEntry(**base)  # type: ignore[arg-type]


def _sync(db: Database, entries: list[SourceEntry], settings: Settings | None = None) -> None:
    with db.write() as s:
        sync_registry(s, entries, settings or Settings(), now=NOW)


def _rows(db: Database) -> dict[str, Source]:
    with db.read() as s:
        rows = {row.key: row for row in s.scalars(select(Source))}
        s.expunge_all()  # the read's rollback would expire them
        return rows


def test_packaged_registry_loads_with_unique_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TNL_SELFTEST", raising=False)
    entries = load_registry()
    keys = [e.key for e in entries]
    assert len(keys) == len(set(keys))
    assert "selftest" not in keys
    for entry in entries:
        assert entry.role in ROLES, entry.key
        assert entry.interval_s >= 3600, entry.key
        assert entry.name, entry.key
        assert isinstance(entry.config, dict), entry.key


def test_every_spec_source_has_a_row_and_a_host() -> None:
    entries = load_registry()
    assert len(SPEC_KEYS) == 40
    assert SPEC_KEYS <= {e.key for e in entries}
    assert all(e.hosts for e in entries)
    assert all(h and "/" not in h for e in entries for h in e.hosts)
    hosts = {e.key: e.hosts for e in entries}
    assert "openreview.net" in hosts["openreview"]


def test_selftest_row_only_under_its_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TNL_SELFTEST", "1")
    [selftest] = [e for e in load_registry() if e.key == "selftest"]
    assert selftest.connector == "selftest"
    assert selftest.config == {"pages": 30, "per_page": 20, "sleep_s": 0.1}
    assert selftest.hosts


def test_registry_file_states_and_reasons(db: Database) -> None:
    _sync(db, load_registry())
    rows = _rows(db)
    assert rows["openreview"].state == "blocked"
    assert rows["sbir_awards"].state_reason == "HTTP 403"
    assert rows["fcc_eas"].state_reason == "HTTP 403, bot wall"
    assert rows["dblp"].state_reason == "HTTP 202, bot wall"
    assert rows["fda_maude"].state_reason == "needs a choice of device areas"
    assert rows["eu_funding"].state_reason == "request shape unverified, 0 records"
    assert rows["openalex"].state_reason == "arrives with the step that reads it"
    assert rows["grants_gov"].state_reason == (
        "answered or listed in step 0; not in the design's source lists"
    )
    planned = {e.key: e.planned for e in load_registry()}
    for key in BUILT_IN_THIS_PLAN:
        row = rows[key]
        if row.connector in CONNECTORS:
            assert row.state in RUNNABLE, key
        else:
            # A row whose capture found a wall says so in its own planned text.
            wanted = planned[key] or "connector not built"
            assert (row.state, row.state_reason) == ("planned", wanted), key
    assert rows["crossref_polite"].state == "needs_contact"
    assert rows["sec_edgar"].state_reason == "no contact address"


def test_unregistered_connector_is_planned_not_scheduled(db: Database) -> None:
    _sync(db, [_entry("x", connector="not_built")])
    row = _rows(db)["x"]
    assert (row.state, row.state_reason) == ("planned", "connector not built")
    with db.read() as s:
        assert source_schedules(s) == []


def test_needs_key_without_key_is_not_scheduled(db: Database) -> None:
    _sync(db, [_entry("x", needs="key:sam_key")])
    row = _rows(db)["x"]
    assert (row.state, row.state_reason) == ("needs_key", "sam_key")
    with db.read() as s:
        assert source_schedules(s) == []
    _sync(db, [_entry("x", needs="key:sam_key")], Settings(sam_key="k-1"))
    row = _rows(db)["x"]
    assert (row.state, row.state_reason) == ("active", None)


def test_needs_contact_follows_the_contact_address(db: Database) -> None:
    _sync(db, [_entry("x", needs="contact")])
    assert _rows(db)["x"].state == "needs_contact"
    _sync(db, [_entry("x", needs="contact")], Settings(contact_email="someone@example.org"))
    assert _rows(db)["x"].state == "active"


def test_needs_key_wins_over_planned(db: Database) -> None:
    _sync(db, load_registry())
    row = _rows(db)["sam_gov"]
    assert (row.state, row.state_reason) == ("needs_key", "sam_key")
    _sync(db, [_entry("x", needs="key:epo_key", planned="later", connector="nope")])
    assert _rows(db)["x"].state == "needs_key"


def test_blocked_wins_over_everything(db: Database) -> None:
    _sync(db, [_entry("x", blocked="HTTP 403", needs="key:sam_key", planned="later")])
    row = _rows(db)["x"]
    assert (row.state, row.state_reason) == ("blocked", "HTTP 403")


def test_every_non_runnable_state_has_a_reason(db: Database) -> None:
    entries = [*load_registry(), _entry("paused_one"), _entry("trial_one", trial=True)]
    _sync(db, entries)
    with db.write() as s:
        row = s.scalars(select(Source).where(Source.key == "paused_one")).one()
        row.owner_state = "paused"
    _sync(db, entries)
    rows = _rows(db)
    assert rows["paused_one"].state == "paused"
    assert rows["paused_one"].state_reason == "paused by the owner"
    assert rows["trial_one"].state == "trial"
    for row in rows.values():
        if row.state in RUNNABLE:
            assert row.state_reason is None, row.key
        else:
            assert row.state_reason, row.key


def test_blocked_source_keeps_its_reason(db: Database) -> None:
    entries = load_registry()
    _sync(db, entries)
    _sync(db, entries, Settings(sam_key="k", contact_email="a@example.org"))
    row = _rows(db)["openreview"]
    assert (row.state, row.state_reason) == ("blocked", "HTTP 403 without a token")


def test_owner_pause_survives_a_key_being_removed_and_restored(db: Database) -> None:
    _sync(db, [_entry("x"), _entry("y")])
    with db.write() as s:
        row = s.scalars(select(Source).where(Source.key == "x")).one()
        row.owner_state = "paused"
    _sync(db, [_entry("y")])
    row = _rows(db)["x"]
    assert (row.state, row.state_reason, row.owner_state) == (
        "retired",
        "removed from the registry file",
        "paused",
    )
    _sync(db, [_entry("x"), _entry("y")])
    row = _rows(db)["x"]
    assert (row.state, row.state_reason, row.owner_state) == (
        "paused",
        "paused by the owner",
        "paused",
    )


def test_removed_key_is_retired_and_returns_with_the_key(db: Database) -> None:
    _sync(db, [_entry("x", note="first")])
    _sync(db, [])
    row = _rows(db)["x"]
    assert (row.state, row.state_reason, row.owner_state) == (
        "retired",
        "removed from the registry file",
        None,
    )
    _sync(db, [_entry("x", note="back")])
    row = _rows(db)["x"]
    assert (row.state, row.state_reason, row.note) == ("active", None, "back")


def test_file_wins_for_the_described_fields(db: Database) -> None:
    _sync(db, [_entry("x")])
    changed = _entry(
        "x",
        name="New name",
        role="problem",
        interval_s=7200,
        config={"pages": 2},
        note="n",
        hosts=("a.example", "b.example"),
    )
    _sync(db, [changed])
    row = _rows(db)["x"]
    assert (row.name, row.role, row.interval_s, row.config, row.note, row.hosts) == (
        "New name",
        "problem",
        7200,
        {"pages": 2},
        "n",
        ["a.example", "b.example"],
    )


def test_sync_never_touches_cursor_or_resume(db: Database) -> None:
    _sync(db, [_entry("x")])
    with db.write() as s:
        row = s.scalars(select(Source).where(Source.key == "x")).one()
        row.cursor = {"date": "2026-11-30"}
        row.resume = {"page": 3}
        row.consecutive_failures = 2
    _sync(db, [_entry("x", config={"pages": 9})])
    _sync(db, [])
    _sync(db, [_entry("x")])
    row = _rows(db)["x"]
    assert (row.cursor, row.resume, row.consecutive_failures) == (
        {"date": "2026-11-30"},
        {"page": 3},
        2,
    )


def test_effective_state_works_on_one_stored_row(db: Database) -> None:
    entries = [_entry("x", needs="key:sam_key")]
    _sync(db, entries, Settings(sam_key="k"))
    with db.write() as s:
        row = s.scalars(select(Source).where(Source.key == "x")).one()
        assert effective_state(row, Settings(sam_key="k"), entries=entries) == ("active", None)
        row.owner_state = "paused"
        assert effective_state(row, Settings(sam_key="k"), entries=entries) == (
            "paused",
            "paused by the owner",
        )
        assert effective_state(row, Settings(), entries=entries) == ("needs_key", "sam_key")
        assert effective_state(row, Settings(), entries=[]) == (
            "retired",
            "removed from the registry file",
        )
        assert is_runnable(row) is True  # the stored state, not yet recomputed
        row.state = "paused"
        assert is_runnable(row) is False


def test_schedules_cover_only_runnable_sources(db: Database) -> None:
    _sync(
        db,
        [
            _entry("a", interval_s=7200),
            _entry("b", connector="nope"),
            _entry("c", needs="key:sam_key"),
            _entry("d", trial=True),
            _entry("e", blocked="HTTP 403"),
        ],
    )
    with db.read() as s:
        specs = {spec.key: spec for spec in source_schedules(s)}
    assert set(specs) == {"source:a", "source:d"}
    assert specs["source:a"].job_kind == "source.fetch"
    assert specs["source:a"].payload == {"source_key": "a"}
    assert specs["source:a"].interval_s == 7200


def test_source_schedules_are_part_of_all_schedules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TNL_SELFTEST", "1")
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    runtime = build_runtime(settings)
    try:
        assert "source.fetch" in runtime.handlers
        with runtime.db.read() as s:
            enabled = {r.key for r in s.scalars(select(Schedule).where(Schedule.enabled))}
            assert s.scalars(select(Source.state).where(Source.key == "selftest")).one() == "active"
    finally:
        runtime.db.dispose()
    # Every built connector has a schedule of its own; selftest has one only under its variable.
    assert {"events.prune", "source:selftest"} <= enabled

    monkeypatch.delenv("TNL_SELFTEST")
    runtime = build_runtime(replace(settings))
    try:
        with runtime.db.read() as s:
            enabled = {r.key for r in s.scalars(select(Schedule).where(Schedule.enabled))}
            state = s.scalars(select(Source.state).where(Source.key == "selftest")).one()
    finally:
        runtime.db.dispose()
    assert "events.prune" in enabled and "source:selftest" not in enabled
    assert state == "retired"


def test_bad_registry_file_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "sources.toml"
    path.write_text(
        '[[source]]\nkey = "a"\nname = "A"\nrole = "technology"\nconnector = "a"\n'
        'interval_hours = 1\nhosts = ["a.example"]\n'
        '[[source]]\nkey = "a"\nname = "B"\nrole = "technology"\nconnector = "a"\n'
        'interval_hours = 1\nhosts = ["a.example"]\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="more than once"):
        load_registry(path)
    path.write_text(
        '[[source]]\nkey = "a"\nname = "A"\nrole = "technology"\nconnector = "a"\n'
        "interval_hours = 1\nhosts = []\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="host"):
        load_registry(path)
    path.write_text(
        '[[source]]\nkey = "a"\nname = "A"\nrole = "technology"\nconnector = "a"\n'
        'interval_hours = 1\nhosts = ["a.example"]\nneeds = "key:no_such_field"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="no_such_field"):
        load_registry(path)


OUTLET_KEYS = {
    "outlet_ars_technica", "outlet_the_verge", "outlet_techcrunch", "outlet_wired",
    "outlet_the_register", "outlet_mit_technology_review", "outlet_ieee_spectrum",
    "outlet_hackaday", "outlet_venturebeat", "outlet_tom_s_hardware", "outlet_cnx_software",
    "outlet_quanta_magazine",
}  # fmt: skip


def test_outlets_file_has_twelve_rss_rows_with_feed_urls() -> None:
    outlets = [e for e in load_registry() if e.key.startswith("outlet_")]
    assert {e.key for e in outlets} == OUTLET_KEYS
    for entry in outlets:
        assert entry.connector == "scraper", entry.key
        assert entry.config["scrape_method"] == "rss", entry.key
        assert entry.config["feed_url"].startswith("https://"), entry.key
        assert entry.config["fetch_full_content"] is False, entry.key
        assert entry.hosts and entry.interval_s >= 3600, entry.key


def test_outlet_sources_have_role_attention() -> None:
    outlets = [e for e in load_registry() if e.key.startswith("outlet_")]
    assert len(outlets) == 12
    assert {e.role for e in outlets} == {"attention"}


def test_outlets_load_without_a_path_or_with_an_outlets_path_only(tmp_path: Path) -> None:
    empty = tmp_path / "sources.toml"
    empty.write_text("", encoding="utf-8")
    assert load_registry(empty) == []
    outlets = tmp_path / "outlets.txt"
    outlets.write_text(
        "# one\nSome Site|https://some.example/|Cat|rss|https://some.example/feed||3\n",
        encoding="utf-8",
    )
    [entry] = load_registry(empty, outlets_path=outlets)
    assert (entry.key, entry.role, entry.interval_s) == ("outlet_some_site", "attention", 10800)
    assert entry.hosts == ("some.example",)
    outlets.write_text("only|three|fields\n", encoding="utf-8")
    with pytest.raises(ValueError, match="do not parse"):
        load_registry(empty, outlets_path=outlets)


def test_outlet_rows_become_runnable_sources(db: Database) -> None:
    _sync(db, load_registry())
    row = _rows(db)["outlet_hackaday"]
    assert row.state in RUNNABLE
    assert row.role == "attention"
