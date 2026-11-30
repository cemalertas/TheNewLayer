import pytest

from tnl import smoke
from tnl.smoke import fts_probe, knn_probe, run_smoke


@pytest.fixture(scope="module")
def report(tmp_path_factory):
    """One real run shared by the read-only assertions (the embedding model is slow to load)."""
    return run_smoke(tmp_path_factory.mktemp("smoke") / "s.db")


def test_sqlite_has_wal_and_fts5(report):
    assert report.wal is True and report.fts5 is True


def test_fts5_ranks_title_match_first(tmp_path):
    hits = fts_probe(
        tmp_path / "f.db",
        docs=[("a", "energy harvesting sensor"), ("b", "cooking pasta")],
        query="sensor",
    )
    assert hits[0] == "a"


def test_knn_returns_nearest_vector(tmp_path):
    ids = knn_probe(
        tmp_path / "v.db",
        vectors={"x": [1.0, 0.0, 0.0], "y": [0.0, 1.0, 0.0]},
        query=[0.9, 0.1, 0.0],
        k=1,
    )
    assert ids == ["x"]


def test_embedding_dimension_is_384(report):
    assert report.embed_dim == 384


def test_report_is_ok_on_this_machine(report):
    assert report.ok is True, report.errors


def test_failure_is_reported_not_raised(tmp_path, monkeypatch):
    def broken(conn):
        raise RuntimeError("no ext")

    monkeypatch.setattr(smoke, "_load_vec", broken)
    monkeypatch.setattr(smoke, "_embed_check", lambda: ("stub", 384, 1.0))
    r = run_smoke(tmp_path / "s.db")
    assert r.vec_loaded is False and "no ext" in " ".join(r.errors)
    assert r.numpy_knn_ok is True
    assert r.ok is True  # the NumPy fallback keeps the system usable


def test_report_says_whether_sqlite_has_the_wal_reset_fix(report):
    assert report.wal_reset_fix is True


def test_report_is_not_ok_on_a_sqlite_without_the_wal_reset_fix(report):
    from dataclasses import replace

    assert replace(report, wal_reset_fix=False).ok is False
