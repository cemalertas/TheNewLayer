"""Settings: defaults, then ``<data_dir>/config.toml``, then ``TNL_<FIELD>`` variables."""

from __future__ import annotations

import os
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field, fields, replace
from pathlib import Path
from typing import Any

HOST = "127.0.0.1"  # a constant, not a setting: the app never listens on another address

_SERVER_DIR = Path(__file__).resolve().parents[2]
_DEFAULT_DATA_DIR = _SERVER_DIR / "var"


@dataclass(frozen=True)
class Settings:
    data_dir: Path = _DEFAULT_DATA_DIR
    db_path: Path = _DEFAULT_DATA_DIR / "tnl.db"
    port: int = 8600
    worker_concurrency: int = 4
    contact_email: str | None = field(default=None, repr=False)
    github_token: str | None = field(default=None, repr=False)
    stackexchange_key: str | None = field(default=None, repr=False)
    sam_key: str | None = field(default=None, repr=False)
    regulations_key: str | None = field(default=None, repr=False)
    uspto_key: str | None = field(default=None, repr=False)
    epo_key: str | None = field(default=None, repr=False)
    nexar_key: str | None = field(default=None, repr=False)
    claude_billing_confirmed: bool = False
    codex_daily_calls: int = 5
    codex_daily_items: int = 50
    codex_hours: tuple[int, int] = (1, 7)  # local hours, start inclusive, end exclusive
    claude_daily_calls: int = 6
    claude_daily_items: int = 60


_FIELDS = {f.name for f in fields(Settings)}
_INT_FIELDS = {
    "port",
    "worker_concurrency",
    "codex_daily_calls",
    "codex_daily_items",
    "claude_daily_calls",
    "claude_daily_items",
}
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


def _coerce(name: str, value: Any, source: str) -> Any:
    try:
        if name in ("data_dir", "db_path"):
            return Path(str(value))
        if name == "claude_billing_confirmed":
            if isinstance(value, bool):
                return value
            text = str(value).strip().lower()
            if text in _TRUE:
                return True
            if text in _FALSE:
                return False
            raise ValueError(value)
        if name == "codex_hours":
            parts = value if isinstance(value, list | tuple) else str(value).split(",")
            start, end = (int(p) for p in parts)
            return (start, end)
        if name in _INT_FIELDS:
            if isinstance(value, bool):
                raise ValueError(value)
            return int(value)
        text = str(value)
        return text if text else None
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{source}: bad value {value!r} for {name}") from exc


def load_settings(
    env: Mapping[str, str] | None = None, config_file: Path | None = None
) -> Settings:
    """Build the settings. ``TNL_DATA_DIR`` moves the folder that holds ``config.toml``.

    Only an unknown key in the file is an error; other ``TNL_*`` variables belong to other
    modules and are ignored.
    """
    environ = os.environ if env is None else env
    data_dir = _DEFAULT_DATA_DIR
    if "TNL_DATA_DIR" in environ:
        data_dir = _coerce("data_dir", environ["TNL_DATA_DIR"], "TNL_DATA_DIR")
    values: dict[str, Any] = {"data_dir": data_dir}

    path = config_file if config_file is not None else data_dir / "config.toml"
    if path.is_file():
        with path.open("rb") as handle:
            data = tomllib.load(handle)
        for key, raw in data.items():
            if key not in _FIELDS:
                raise ValueError(f"{path}: unknown setting {key!r}")
            values[key] = _coerce(key, raw, str(path))
    for name in _FIELDS:
        key = f"TNL_{name.upper()}"
        if key in environ:
            values[name] = _coerce(name, environ[key], key)

    settings = Settings(**values)
    if "db_path" not in values:
        settings = replace(settings, db_path=settings.data_dir / "tnl.db")
    return settings
