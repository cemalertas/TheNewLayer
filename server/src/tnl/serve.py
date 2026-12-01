"""``tnl serve``: the API, the worker and the scheduler in one process; and ``tnl openapi``.

``tnl`` with no subcommand runs ``serve``. The server takes the instance lock before it opens
the database, recovers what an ended process left behind, and listens on ``HOST`` only, with
one uvicorn worker. Ctrl+C stops uvicorn, then the lifespan stops the worker, which gives back
every job it still holds.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import signal
import socket
import sys
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import uvicorn
from uvicorn.server import HANDLED_SIGNALS

from tnl import cli
from tnl.api.app import create_app
from tnl.config import HOST, load_settings
from tnl.runtime import InstanceRunningError, Runtime, build_runtime, instance_lock
from tnl.sqlite_guard import UnsafeSQLiteError
from tnl.worker import EXIT_LOCKED

# Seconds uvicorn waits for open connections (a stream, say) before it ends them.
CONNECTION_GRACE_S = 5


class _Server(uvicorn.Server):
    """Uvicorn's server, except that a stop by signal does not re-raise the signal.

    ``uvicorn.Server.capture_signals`` raises the captured signal again once it has shut down,
    so that ``uvicorn.run`` ends like any process stopped by that signal. Here the signal would
    reach the default handler of the process instead: Ctrl+C would cancel the main task and end
    in ``KeyboardInterrupt`` (skipping ``runtime.aclose``), and Ctrl+Break would end the process
    on the spot. The server stops by returning from ``serve`` instead, and ``tnl serve`` exits 0.
    """

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        """End the open event streams first: uvicorn waits for connections before the lifespan."""
        if self.app_stop is not None:
            self.app_stop.set()
        await super().shutdown(sockets)

    app_stop: asyncio.Event | None = None

    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        if threading.current_thread() is not threading.main_thread():
            yield
            return
        original = {sig: signal.signal(sig, self.handle_exit) for sig in HANDLED_SIGNALS}
        try:
            yield
        finally:
            for sig, handler in original.items():
                signal.signal(sig, handler)


def _configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--port", type=int, default=None, help="port (default: the setting)")
    parser.add_argument(
        "--no-worker",
        action="store_true",
        help="serve the API only: no worker, no scheduler, so nothing is fetched",
    )


def _handle(namespace: argparse.Namespace) -> int:
    settings = load_settings()
    if namespace.port is not None:
        settings = replace(settings, port=namespace.port)
    logging.basicConfig(format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("tnl").setLevel(logging.INFO)
    try:
        with instance_lock(settings.db_path):
            runtime = build_runtime(settings)
            try:
                runtime.recover()
                asyncio.run(_serve(runtime, run_background=not namespace.no_worker))
            finally:
                runtime.db.dispose()
    except InstanceRunningError as exc:
        print(exc, file=sys.stderr)
        return EXIT_LOCKED
    except UnsafeSQLiteError as exc:
        print(exc, file=sys.stderr)
        return 1
    except SystemExit as exc:  # uvicorn exits when it cannot bind the port
        return exc.code if isinstance(exc.code, int) else 1
    except KeyboardInterrupt:  # Ctrl+C before the server took over the signals: a normal stop
        return 0
    return 0


async def _serve(runtime: Runtime, *, run_background: bool) -> None:
    app = create_app(runtime, run_background=run_background)
    config = uvicorn.Config(
        app,
        host=HOST,
        port=runtime.settings.port,
        workers=1,
        timeout_graceful_shutdown=CONNECTION_GRACE_S,
        log_level="info",
    )
    try:
        server = _Server(config)
        server.app_stop = app.state.stop
        await server.serve()
    finally:
        await runtime.aclose()


def _configure_openapi(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--out", type=Path, required=True, help="file to write")


def _handle_openapi(namespace: argparse.Namespace) -> int:
    """Write the API description without opening a database."""
    text = json.dumps(create_app(None).openapi(), indent=2, ensure_ascii=False) + "\n"
    namespace.out.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {namespace.out}")
    return 0


cli.register("serve", "run the API, the worker and the scheduler", _handle, _configure)
cli.register("openapi", "write the OpenAPI description", _handle_openapi, _configure_openapi)
