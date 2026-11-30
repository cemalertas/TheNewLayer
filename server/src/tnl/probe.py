"""Source endpoint probes: one polite request per source, recorded as JSON."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
import tomllib
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib import resources
from pathlib import Path
from typing import Any

import httpx

from tnl import cli

KINDS = frozenset({"technology", "problem", "linking", "attention"})
EXPECTS = frozenset({"json", "xml", "atom", "gzip", "html"})
NEEDS = frozenset({"key", "contact"})
USER_AGENT = "tnl/0.1"
HOST_SPACING_S = 3.0
VAR_DIR = Path(__file__).resolve().parents[2] / "var" / "probes"


@dataclass(frozen=True)
class ProbeTarget:
    key: str
    kind: str  # technology | problem | linking | attention
    url: str
    method: str = "GET"
    expect: str = "json"  # json | xml | atom | gzip | html
    needs: str | None = None  # key | contact | None
    note: str = ""
    json_body: str | None = None
    items_field: str | None = None  # dotted path to the list of records in a JSON answer
    min_items: int = 0  # fewer records than this means the request did not really work


@dataclass(frozen=True)
class ProbeResult:
    key: str
    # ok | http_error | unexpected_status | empty | too_few | timeout | too_large
    # | redirect_loop | wrong_type | skipped
    status: str
    http_status: int | None
    content_type: str | None
    bytes_read: int
    sample_count: int | None
    elapsed_s: float
    detail: str


class HostThrottle:
    """Keeps at least ``min_interval_s`` between two requests to the same host.

    ``clock`` and ``sleep`` are injectable so tests never wait.
    """

    def __init__(
        self,
        min_interval_s: float = HOST_SPACING_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._interval = min_interval_s
        self._clock = clock
        self._sleep = sleep
        self._last: dict[str, float] = {}

    async def wait(self, host: str) -> None:
        last = self._last.get(host)
        if last is None:
            return
        delay = last + self._interval - self._clock()
        if delay > 0:
            await self._sleep(delay)

    def mark(self, host: str) -> None:
        self._last[host] = self._clock()


def load_targets(path: Path | None = None) -> list[ProbeTarget]:
    """Read targets from ``path``, or from the packaged ``probe_targets.toml``."""
    if path is None:
        text = resources.files("tnl.data").joinpath("probe_targets.toml").read_text("utf-8")
    else:
        text = path.read_text("utf-8")
    targets: list[ProbeTarget] = []
    seen: set[str] = set()
    for raw in tomllib.loads(text).get("target", []):
        target = ProbeTarget(**raw)
        if target.key in seen:
            raise ValueError(f"duplicate probe target key: {target.key}")
        seen.add(target.key)
        if target.kind not in KINDS:
            raise ValueError(f"{target.key}: bad kind {target.kind!r}")
        if target.expect not in EXPECTS:
            raise ValueError(f"{target.key}: bad expect {target.expect!r}")
        if target.needs is not None and target.needs not in NEEDS:
            raise ValueError(f"{target.key}: bad needs {target.needs!r}")
        targets.append(target)
    return targets


def make_client(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
        max_redirects=5,
        transport=transport,
    )


def _sample_count(target: ProbeTarget, body: bytes) -> int | None:
    if target.expect == "json":
        data = json.loads(body)
        if target.items_field is not None:
            node: Any = data
            for part in target.items_field.split("."):
                node = node.get(part) if isinstance(node, dict) else None
            return len(node) if isinstance(node, list) else 0
        if isinstance(data, list):
            return len(data)
        if isinstance(data, dict):
            for value in data.values():
                if isinstance(value, list):
                    return len(value)
        return None
    if target.expect in ("xml", "atom"):
        text = body.decode("utf-8", errors="replace")
        return len(re.findall(r"<(?:[\w.-]+:)?(?:entry|item)[\s>/]", text))
    return None


def _looks_like_html(text: str) -> bool:
    head = text.lstrip("﻿ \t\r\n")[:200].lower()
    return head.startswith(("<!doctype html", "<html"))


def _wrong_type(expect: str, content_type: str, encoding: str, body: bytes) -> str | None:
    """Return why the response is not the expected kind, or None when it fits."""
    if expect == "json":
        if "html" in content_type:
            return "expected JSON, got HTML"
        try:
            json.loads(body)
        except ValueError:
            return "body is not valid JSON"
    elif expect in ("xml", "atom"):
        text = body.decode("utf-8", errors="replace").lstrip("﻿ \t\r\n")
        if "html" in content_type or _looks_like_html(text):
            return "expected XML, got HTML"
        if not text.startswith("<"):
            return "body is not XML"
    elif expect == "html":
        if "html" not in content_type and not _looks_like_html(body.decode("utf-8", "replace")):
            return "expected HTML"
    elif expect == "gzip":
        gzip_like = any(m in content_type for m in ("gzip", "octet-stream")) or "gzip" in encoding
        if not gzip_like:
            return "expected gzip content type"
        if body and not body.startswith(b"\x1f\x8b"):
            return "body lacks the gzip magic bytes"
    return None


async def _fetch(
    target: ProbeTarget, client: httpx.AsyncClient, max_bytes: int, timeout_s: float
) -> ProbeResult:
    started = time.monotonic()
    request_args: dict[str, Any] = {}
    if target.json_body is not None:
        request_args["content"] = target.json_body.encode("utf-8")
        request_args["headers"] = {"Content-Type": "application/json"}

    def result(
        status: str,
        http: int | None,
        ctype: str | None,
        size: int,
        count: int | None,
        detail: str = "",
    ) -> ProbeResult:
        elapsed = time.monotonic() - started
        return ProbeResult(target.key, status, http, ctype, size, count, elapsed, detail)

    async with client.stream(
        target.method, target.url, timeout=timeout_s, **request_args
    ) as response:
        code = response.status_code
        ctype = response.headers.get("content-type")
        if code >= 400:
            return result("http_error", code, ctype, 0, None, f"HTTP {code}")
        if code != 200:
            # 202 and friends are how bot walls and queues answer: not a usable response.
            return result("unexpected_status", code, ctype, 0, None, f"HTTP {code}, not 200")
        chunks: list[bytes] = []
        total = 0
        if target.method.upper() != "HEAD":
            stream = response.aiter_raw() if target.expect == "gzip" else response.aiter_bytes()
            async for chunk in stream:
                total += len(chunk)
                if total > max_bytes:
                    return result("too_large", code, ctype, total, None, f"over {max_bytes} bytes")
                chunks.append(chunk)
        body = b"".join(chunks)
        if target.method.upper() != "HEAD" and total == 0:
            return result("empty", code, ctype, 0, None, "empty body")
        encoding = response.headers.get("content-encoding", "").lower()
        problem = _wrong_type(target.expect, (ctype or "").lower(), encoding, body)
        if problem is not None:
            return result("wrong_type", code, ctype, total, None, problem)
        count = _sample_count(target, body)
        if count is None and target.min_items > 0 and target.expect == "json":
            # Valid JSON with no list in it, where records were expected: an error document.
            detail = f"no record list found, expected at least {target.min_items}"
            return result("too_few", code, ctype, total, None, detail)
        if count is not None and count < target.min_items:
            detail = f"{count} records, expected at least {target.min_items}"
            return result("too_few", code, ctype, total, count, detail)
        return result("ok", code, ctype, total, count)


async def probe(
    target: ProbeTarget,
    client: httpx.AsyncClient,
    max_bytes: int = 2_000_000,
    timeout_s: float = 20.0,
    throttle: HostThrottle | None = None,
) -> ProbeResult:
    """Make one request for ``target`` and classify the answer. Never retries, never raises."""
    if target.needs is not None:
        return ProbeResult(target.key, "skipped", None, None, 0, None, 0.0, f"needs {target.needs}")
    host = httpx.URL(target.url).host
    if throttle is not None:
        await throttle.wait(host)
    started = time.monotonic()

    def failed(status: str, detail: str) -> ProbeResult:
        elapsed = time.monotonic() - started
        return ProbeResult(target.key, status, None, None, 0, None, elapsed, detail)

    try:
        async with asyncio.timeout(timeout_s):
            return await _fetch(target, client, max_bytes, timeout_s)
    except (TimeoutError, httpx.TimeoutException):
        return failed("timeout", f"no complete answer within {timeout_s}s")
    except httpx.TooManyRedirects:
        return failed("redirect_loop", "more than 5 redirects")
    except httpx.HTTPError as exc:
        return failed("http_error", f"{type(exc).__name__}: {exc}")
    finally:
        if throttle is not None:
            throttle.mark(host)


async def run_probes(
    targets: Sequence[ProbeTarget],
    client: httpx.AsyncClient,
    throttle: HostThrottle | None = None,
    **probe_args: Any,
) -> list[ProbeResult]:
    """Probe every target in order, one at a time."""
    return [await probe(t, client, throttle=throttle, **probe_args) for t in targets]


def write_report(
    targets: Sequence[ProbeTarget],
    results: Sequence[ProbeResult],
    out_dir: Path,
    now: datetime | None = None,
) -> Path:
    """Write ``<UTC timestamp>.json`` into ``out_dir`` (created if missing)."""
    now = now or datetime.now(UTC)
    by_key = {t.key: t for t in targets}
    rows = [
        {
            **asdict(r),
            "kind": by_key[r.key].kind,
            "method": by_key[r.key].method,
            "url": by_key[r.key].url,
            "expect": by_key[r.key].expect,
        }
        for r in results
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{now.strftime('%Y%m%dT%H%M%SZ')}.json"
    payload = {"generated_at": now.isoformat(), "results": rows}
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def format_table(results: Sequence[ProbeResult]) -> str:
    lines = [f"{'key':<26} {'status':<13} {'http':>4} {'bytes':>8} {'n':>4} {'secs':>6}  detail"]
    for r in results:
        http = "-" if r.http_status is None else str(r.http_status)
        count = "-" if r.sample_count is None else str(r.sample_count)
        lines.append(
            f"{r.key:<26} {r.status:<13} {http:>4} {r.bytes_read:>8} {count:>4} "
            f"{r.elapsed_s:>6.1f}  {r.detail}"
        )
    return "\n".join(lines)


def _configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--only", default=None, help="comma-separated target keys to probe")


async def _run(targets: list[ProbeTarget]) -> list[ProbeResult]:
    async with make_client() as client:
        return await run_probes(targets, client, HostThrottle())


def _handler(namespace: argparse.Namespace) -> int:
    targets = load_targets()
    if namespace.only:
        wanted = [k.strip() for k in namespace.only.split(",") if k.strip()]
        unknown = sorted(set(wanted) - {t.key for t in targets})
        if unknown:
            print(f"unknown target key(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
        targets = [t for t in targets if t.key in wanted]
    results = asyncio.run(_run(targets))
    path = write_report(targets, results, VAR_DIR)
    print(format_table(results))
    print(f"\nwrote {path}")
    return 0


cli.register("probe", "probe source endpoints and record what answers", _handler, _configure)
