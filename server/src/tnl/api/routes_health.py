"""Health: versions, SQLite, the vector index, the queue and the embedder."""

from __future__ import annotations

import platform
import sqlite3
from importlib.metadata import version

from fastapi import APIRouter, Request

from tnl import queue
from tnl.api.deps import RuntimeDep
from tnl.api.schemas import EmbedderOut, HealthOut
from tnl.embed import missing_count

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", operation_id="getHealth", response_model=HealthOut)
def get_health(request: Request, runtime: RuntimeDep) -> HealthOut:
    """The embedder is described, not loaded: asking never starts a model download."""
    embedder = runtime.embedder
    with runtime.db.read() as s:
        counts = queue.counts(s)
        missing = missing_count(s, embedder.model)
    return HealthOut(
        versions={
            "tnl": version("tnl"),
            "python": platform.python_version(),
            "fastapi": version("fastapi"),
        },
        sqlite_version=sqlite3.sqlite_version,
        vec_available=runtime.db.vec_available,
        queue=counts,
        embedder=EmbedderOut(
            model=embedder.model,
            revision=embedder.revision,
            dim=embedder.dim,
            items_missing=missing,
        ),
        # False also while the worker or the scheduler is down (final review, finding 16).
        background=bool(request.app.state.background) and not request.app.state.down,
    )
