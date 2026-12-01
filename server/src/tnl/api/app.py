"""The FastAPI application: routes, the host check, the web build and the background tasks."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from tnl.api import routes_events, routes_health, routes_items, routes_sources, routes_trace
from tnl.config import Settings
from tnl.db import run_db
from tnl.runtime import Runtime

log = logging.getLogger(__name__)

ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
VITE_DEV_PORT = 5173  # `npm run dev` in web/: its proxy passes the browser's Origin on
STATE_CHANGING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
# A background task that ends while the server runs is started again after this delay, at
# most MAX_RESTARTS times; health says "background": false while one is down.
RESTART_DELAY_S = 30.0
MAX_RESTARTS = 5


async def supervise(
    name: str,
    start: Callable[[], Awaitable[None]],
    stop: asyncio.Event,
    down: set[str],
    *,
    before_restart: Callable[[], Awaitable[object]] | None = None,
) -> None:
    """Run ``start()`` until ``stop`` is set (final review and targeted round, finding 16).

    When it raises (a ``CancelledError`` from inside it too, unless this task itself is being
    cancelled), or returns while the server still runs, the task is logged and named in
    ``down`` at once (so health shows it), then, after ``before_restart()``, started again
    after ``RESTART_DELAY_S``, at most ``MAX_RESTARTS`` times; after that it stays down, and in
    ``down``, until shutdown.
    """
    restarts = 0
    while True:
        try:
            await start()
            if stop.is_set():
                return
            log.error("background task %s returned while the server runs", name)
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if stop.is_set() or (current is not None and current.cancelling()):
                raise  # the shutdown, or a cancel of this supervisor: not a death
            log.error("background task %s was cancelled while the server runs", name)
        except Exception:
            if stop.is_set():
                log.exception("background task %s ended with an error while stopping", name)
                return
            log.exception("background task %s ended with an error", name)
        down.add(name)
        while True:  # until it may start again, or for good
            if restarts >= MAX_RESTARTS:
                log.error("background task %s is not started again (%s restarts)", name, restarts)
                await stop.wait()
                return
            restarts += 1
            try:
                await asyncio.wait_for(stop.wait(), timeout=RESTART_DELAY_S)
                return  # the server stops: no restart
            except TimeoutError:
                pass
            if before_restart is None:
                break
            try:
                await before_restart()
                break
            except Exception:
                # Never restarted on a state it could not clean up: the next round tries again.
                log.exception("background task %s: cleaning up before its restart failed", name)
        log.warning("restarting background task %s (%s of %s)", name, restarts, MAX_RESTARTS)
        down.discard(name)


def allowed_origins(port: int) -> frozenset[str]:
    """The app's own origins on ``port`` and the Vite dev server's."""
    return frozenset(f"http://{host}:{p}" for host in ALLOWED_HOSTS for p in (port, VITE_DEV_PORT))


class OriginCheck:
    """Refuse a state-changing request whose ``Origin`` is present and not one of the app's.

    Final review, finding 14: the bodyless run and resume endpoints accept a plain form POST,
    which another page (any other localhost port included) could send. A request without
    ``Origin`` (the CLI, the tests) passes; a read is never refused for its ``Origin``.
    """

    def __init__(self, app: ASGIApp, *, origins: frozenset[str]) -> None:
        self.app = app
        self.origins = origins

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in STATE_CHANGING:
            origin = Headers(scope=scope).get("origin")
            if origin is not None and origin.strip().lower().rstrip("/") not in self.origins:
                refused = JSONResponse(
                    {"detail": "this request comes from a page of another origin"},
                    status_code=403,
                )
                await refused(scope, receive, send)
                return
        await self.app(scope, receive, send)


# How long a stopping worker waits for running jobs before it cancels them and gives them back.
STOP_GRACE_S = 10.0

NO_BUILD_PAGE = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><title>TheNewLayer</title></head>
<body>
<h1>The web app is not built</h1>
<p>The API is running; the pages are not. Build them once:</p>
<pre>cd web
npm install
npm run build</pre>
<p>Then reload this page. The API is described at <a href="/docs">/docs</a>.</p>
</body>
</html>
"""


def web_dist() -> Path:
    """Where the web build lives: ``web/dist`` at the root of the repository."""
    return Path(__file__).resolve().parents[4] / "web" / "dist"


def create_app(runtime: Runtime | None, *, run_background: bool = True) -> FastAPI:
    """Build the application over ``runtime``.

    ``None`` is for ``tnl openapi``, which opens no database: the routes exist and answer 503.
    With ``run_background`` the lifespan runs the worker and the scheduler as tasks, and on
    shutdown stops them (the worker gives back every lease it still holds).
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = app.state.stop
        tasks: list[asyncio.Task[None]] = []
        if run_background and runtime is not None:
            down: set[str] = app.state.down
            worker, scheduler = runtime.worker, runtime.scheduler
            tasks = [
                asyncio.create_task(
                    supervise(
                        "worker",
                        lambda: worker.run(stop, grace_s=STOP_GRACE_S),
                        stop,
                        down,
                        # The dead worker's stop cancelled its jobs: their source runs are
                        # still "running", and are closed as Runtime.recover() does at start.
                        before_restart=lambda: run_db(runtime.close_interrupted_runs),
                    ),
                    name="worker",
                ),
                asyncio.create_task(
                    supervise("scheduler", lambda: scheduler.run(stop), stop, down),
                    name="scheduler",
                ),
            ]
        try:
            yield
        finally:
            stop.set()
            for outcome in await asyncio.gather(*tasks, return_exceptions=True):
                if isinstance(outcome, BaseException):
                    log.error("a background task ended with an error", exc_info=outcome)

    app = FastAPI(title="TheNewLayer", version=version("tnl"), lifespan=lifespan)
    app.state.runtime = runtime
    # Set when the server starts to stop: the worker, the scheduler and the open event
    # streams end. `tnl serve` sets it before uvicorn waits for connections to close.
    app.state.stop = asyncio.Event()
    app.state.background = run_background and runtime is not None
    app.state.down = set()  # background tasks that ended while the server runs
    # No CORS: the web app is served by this same application.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    port = runtime.settings.port if runtime is not None else Settings().port
    app.add_middleware(OriginCheck, origins=allowed_origins(port))
    for module in (routes_health, routes_items, routes_trace, routes_sources, routes_events):
        app.include_router(module.router)

    @app.get("/{path:path}", include_in_schema=False, response_model=None)
    def web(path: str) -> Response:
        """The web build when there is one, else a page that says how to make it."""
        if path == "api" or path.startswith("api/"):
            raise HTTPException(status_code=404, detail="no such API route")
        dist = web_dist()
        index = dist / "index.html"
        if not index.is_file():
            return HTMLResponse(NO_BUILD_PAGE)
        target = (dist / path).resolve()
        if path and target.is_relative_to(dist.resolve()) and target.is_file():
            return FileResponse(target)
        return FileResponse(index)  # the web app routes unknown paths itself

    return app
