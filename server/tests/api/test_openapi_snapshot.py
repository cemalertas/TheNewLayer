"""``server/openapi.json`` is the contract Tasks 20 to 23 are built from."""

from __future__ import annotations

import json
from pathlib import Path

from tnl.api.app import create_app

SNAPSHOT = Path(__file__).resolve().parents[2] / "openapi.json"


def test_openapi_snapshot_is_current() -> None:
    current = create_app(None).openapi()
    stored = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert current == stored, "the API changed: run `uv run tnl openapi --out openapi.json`"


def test_every_route_has_an_operation_id_and_a_response_model() -> None:
    paths = create_app(None).openapi()["paths"]
    operations = {
        op["operationId"]: (method, path)
        for path, methods in paths.items()
        for method, op in methods.items()
    }
    assert set(operations) == {
        "getHealth",
        "listItems",
        "getItem",
        "getItemTrace",
        "whyNot",
        "recordMissed",
        "searchItems",
        "listSources",
        "runSource",
        "setSourceState",
        "resumeBackend",
    }
    for methods in paths.values():
        for op in methods.values():
            ok = next(r for code, r in op["responses"].items() if code.startswith("2"))
            assert ok["content"]["application/json"]["schema"]
