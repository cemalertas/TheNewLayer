"""What every route needs from the application: the runtime, and the one clock."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request

from tnl.clock import utcnow
from tnl.runtime import Runtime


def get_runtime(request: Request) -> Runtime:
    runtime: Runtime | None = request.app.state.runtime
    if runtime is None:  # only `tnl openapi` builds the application without one
        raise HTTPException(status_code=503, detail="the application has no database")
    return runtime


def get_now() -> datetime:
    return utcnow()


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
NowDep = Annotated[datetime, Depends(get_now)]
