from __future__ import annotations

from pathlib import Path

import pytest

from tnl.config import HOST, Settings, load_settings


def test_defaults_point_at_server_var(tmp_path: Path) -> None:
    s = load_settings(env={}, config_file=tmp_path / "none.toml")
    assert s.db_path.name == "tnl.db"
    assert s.db_path.parent == s.data_dir
    assert s.data_dir.name == "var"
    assert s.data_dir.parent.name == "server"
    assert s.port == 8600
    assert HOST == "127.0.0.1"


def test_env_overrides_file(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("port = 1\nworker_concurrency = 2\n")
    s = load_settings(env={"TNL_DATA_DIR": str(tmp_path), "TNL_PORT": "9"})
    assert s.port == 9
    assert s.worker_concurrency == 2
    assert s.db_path == tmp_path / "tnl.db"


def test_claude_billing_defaults_to_false(tmp_path: Path) -> None:
    assert (
        load_settings(env={}, config_file=tmp_path / "none.toml").claude_billing_confirmed is False
    )


def test_unknown_key_in_file_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("prot = 1\n")
    with pytest.raises(ValueError, match="prot"):
        load_settings(env={"TNL_DATA_DIR": str(tmp_path)})


def test_unrelated_tnl_variables_are_ignored(tmp_path: Path) -> None:
    s = load_settings(env={"TNL_DATA_DIR": str(tmp_path), "TNL_SELFTEST": "1"})
    assert isinstance(s, Settings)


def test_values_are_coerced(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text("codex_hours = [2, 5]\n")
    s = load_settings(
        env={
            "TNL_DATA_DIR": str(tmp_path),
            "TNL_CLAUDE_BILLING_CONFIRMED": "true",
            "TNL_CLAUDE_DAILY_CALLS": "3",
            "TNL_CONTACT_EMAIL": "a@b.c",
        }
    )
    assert s.codex_hours == (2, 5)
    assert s.claude_billing_confirmed is True
    assert s.claude_daily_calls == 3
    assert s.contact_email == "a@b.c"


def test_explicit_config_file(tmp_path: Path) -> None:
    f = tmp_path / "other.toml"
    f.write_text("port = 77\n")
    assert load_settings(env={}, config_file=f).port == 77


def test_bad_value_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="TNL_PORT"):
        load_settings(env={"TNL_PORT": "abc"}, config_file=tmp_path / "none.toml")


def test_repr_hides_secrets_and_contact(tmp_path: Path) -> None:
    names = [
        "contact_email",
        "github_token",
        "stackexchange_key",
        "sam_key",
        "regulations_key",
        "uspto_key",
        "epo_key",
        "nexar_key",
    ]
    env = {f"TNL_{n.upper()}": f"MARKER-{n}" for n in names}
    s = load_settings(env=env, config_file=tmp_path / "none.toml")
    assert s.github_token == "MARKER-github_token"
    text = repr(s)
    assert "MARKER" not in text
