"""The shared polite fetcher: every source connector fetches through it.

It paces requests per host, keeps hourly budgets, caps the decoded size of a body, retries
what is worth retrying and sends conditional requests from ``http_cache``. It only reads that
table: the answer's validators come back in :class:`FetchResult`, and whoever stores the page
writes them in the same transaction (otherwise a crash between the answer and the store would
turn the next request into a 304 for records that never arrived).

No secret leaves this module in an error or a log line: see :func:`redact`.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import re
import sys
import time
import zlib
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable, Mapping
from contextlib import aclosing
from dataclasses import dataclass, replace
from datetime import UTC
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import httpx

from tnl import cli
from tnl.config import load_settings
from tnl.db import Database, run_db
from tnl.db.models import HttpCache
from tnl.fetch.throttle import USER_AGENT, HostThrottle, HourlyBudget

log = logging.getLogger(__name__)

GITHUB_HOST = "api.github.com"
GITHUB_TOKEN_BUDGET = 4000  # requests an hour with a token
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
RETRY_WAITS_S = (2.0, 8.0, 30.0)
MAX_RETRY_AFTER_S = 120.0
UNKNOWN_RESET_S = 3600.0  # how long a host stays closed when its reset time is unreadable
RATE_LIMIT_RETRY_S = 900.0  # how long a host that still says 429 after the retries is left alone
MIN_RATE_LIMIT_DEFER_S = 30.0  # the least a 429 that ends a request defers it ("Retry-After: 0")
MIN_COOLDOWN_S = RETRY_WAITS_S[0]  # every 429 closes its host at least this long
EARLY_WAKE_S = 0.5  # a closed host opens this much before its deadline (timer resolution)
DECODE_STEP = 64 * 1024  # decoded bytes produced per step, so a bomb is stopped near the cap
_CAP_EXTENSION = "tnl_max_bytes"
_ORIGIN_EXTENSION = "tnl_origin_host"  # the host a request was sent to before any redirect

# Query parameters that carry secrets, matched in any URL or message text.
_SECRET_PARAM = re.compile(
    r"(?i)(?<![\w.-])(key|api_key|access_token|token|client_secret)=[^&#\s'\"]*"
)
_USERINFO = re.compile(r"(?<=//)[^/@\s?#]+@")


def redact(text: str) -> str:
    """Hide secret query parameters and URL credentials; header values never get here."""
    return _SECRET_PARAM.sub(r"\1=***", _USERINFO.sub("***@", text))


class _RedactHttpxLog(logging.Filter):
    """httpx logs every request URL at INFO, query string included; httpcore's DEBUG trace logs
    response headers, a redirect's ``Location`` among them (final review, finding 12).

    The message and every argument that is text or a URL are redacted. A filter acts only on
    the logger it is added to, so it is added to each logger of the two libraries.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact(str(arg)) if isinstance(arg, httpx.URL | str | bytes) else arg
                for arg in record.args
            )
        record.msg = redact(str(record.msg))
        return True


_WIRE_LOGGERS = (
    "httpx",
    "httpcore",
    "httpcore.connection",
    "httpcore.http11",
    "httpcore.http2",
    "httpcore.proxy",
    "httpcore.socks",
)
for _name in _WIRE_LOGGERS:
    logging.getLogger(_name).addFilter(_RedactHttpxLog())


def retry_after_s(headers: Mapping[str, str], wall_now: float) -> float | None:
    """The delay a ``Retry-After`` header asks for, in seconds (0 or more); None without one."""
    value = headers.get("retry-after", "").strip()
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        pass
    else:  # "inf", "nan" or 1e400 say nothing usable: as if there were no header
        return max(0.0, seconds) if math.isfinite(seconds) else None
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0.0, moment.timestamp() - wall_now)


@dataclass(frozen=True)
class HostPolicy:
    min_interval_s: float = 3.0
    hourly_budget: int | None = None


DEFAULT_POLICIES: dict[str, HostPolicy] = {
    "api.github.com": HostPolicy(1.0, 50),
    "api.stackexchange.com": HostPolicy(1.0, 12),
    "hn.algolia.com": HostPolicy(1.0),
    "hacker-news.firebaseio.com": HostPolicy(0.2),
}  # every other host: 3 s, no budget


class FetchError(Exception):
    """A request that did not give a usable answer.

    ``outcome`` is one of ``http_error``, ``unexpected_status``, ``timeout``, ``too_large``,
    ``redirect_loop``, ``budget``, ``error``. The message and ``url`` are redacted.
    """

    def __init__(
        self, outcome: str, message: str, *, url: str, http_status: int | None = None
    ) -> None:
        super().__init__(redact(message))
        self.outcome = outcome
        self.http_status = http_status
        self.url = redact(url)


class TooLargeError(FetchError):
    def __init__(self, url: str, limit: int, bytes_read: int) -> None:
        super().__init__("too_large", f"body is over {limit} bytes", url=url)
        self.bytes_read = bytes_read  # decoded bytes read when the read stopped


class BudgetExhaustedError(FetchError):
    def __init__(
        self, message: str, *, url: str, retry_in_s: float, http_status: int | None = None
    ) -> None:
        super().__init__("budget", message, url=url, http_status=http_status)
        self.retry_in_s = retry_in_s


@dataclass(frozen=True)
class FetchResult:
    url: str  # the request URL as sent, query included, before any redirect
    status: int
    headers: Mapping[str, str]
    body: bytes
    not_modified: bool
    elapsed_s: float
    validators: tuple[str | None, str | None]  # (ETag, Last-Modified) of this answer
    cache_key: str
    """The ``http_cache`` key of this request: the URL as sent, query parameters merged, before
    any redirect, with the values of secret query parameters (``key``, ``api_key``,
    ``access_token``, ``token``, ``client_secret``) replaced by ``***``. ``conditional=True``
    looks the table up by this string. Connectors put it into ``Page.validators`` so that
    ``store_page`` writes the row under the same key; no secret is ever stored.
    """

    def json(self) -> Any:
        return json.loads(self.body)

    def text(self) -> str:
        match = re.search(r"charset=\"?([\w.:-]+)", self.headers.get("content-type", ""), re.I)
        try:
            return self.body.decode(match.group(1) if match else "utf-8", errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


class _CappedStream(httpx.AsyncByteStream):
    """The raw bytes of one response, cut off with an error once they pass the cap."""

    def __init__(self, inner: httpx.AsyncByteStream, limit: int, url: str) -> None:
        self._inner = inner
        self._limit = limit
        self._url = url

    async def __aiter__(self) -> AsyncIterator[bytes]:
        total = 0
        async for chunk in self._inner:
            total += len(chunk)
            if total > self._limit:
                raise TooLargeError(self._url, self._limit, total)
            yield chunk

    async def aclose(self) -> None:
        await self._inner.aclose()


class PoliteTransport(httpx.AsyncBaseTransport):
    """Throttle, hourly budget and a raw byte cap for any client built on it.

    It also adds the GitHub token to HTTPS requests for ``api.github.com`` on the default port
    and to nothing else (final review, finding 11), and closes a host's budget when GitHub says
    its quota is spent; the answer that says so is a :class:`BudgetExhaustedError` when it is a
    403 or a 429 (finding 7), and defers by at least ``MIN_RATE_LIMIT_DEFER_S`` even when the
    reset time has passed. Every 429 closes the host that answered, and the host first asked
    when a redirect led there, for its ``Retry-After``, at least ``MIN_COOLDOWN_S``, so that no
    other request of the host goes out meanwhile (finding 9); the cooldown is checked before and
    again after the spacing wait. A delay that is not a finite number never closes a host for
    good. A budget that is out raises :class:`BudgetExhaustedError`; it never sleeps through
    the hour.
    """

    def __init__(
        self,
        inner: httpx.AsyncBaseTransport,
        *,
        policies: Mapping[str, HostPolicy],
        max_bytes: int,
        github_token: str | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self._inner = inner
        self._policies = policies
        self._max_bytes = max_bytes
        self._github_token = github_token
        self._sleep = sleep
        self._clock = clock
        self._wall_clock = wall_clock
        self._throttle = HostThrottle(clock=clock, sleep=sleep)
        self._budget = HourlyBudget(clock=clock)
        self._closed_until: dict[str, float] = {}  # host -> monotonic deadline

    def hold(self, host: str, seconds: float) -> None:
        """Close ``host`` for ``seconds`` from now (a deadline already later is kept).

        A delay that is not a finite number closes it for ``UNKNOWN_RESET_S``, never for good.
        """
        host = host.lower()
        if not math.isfinite(seconds):
            seconds = UNKNOWN_RESET_S
        until = self._clock() + max(0.0, seconds)
        self._closed_until[host] = max(until, self._closed_until.get(host, until))

    def _check_closed(self, host: str, url: str) -> None:
        now = self._clock()
        closed = self._closed_until.get(host)
        if closed is not None:
            # A timer may wake a little early: a retry that waited out its Retry-After passes.
            if closed > now + EARLY_WAKE_S:
                raise BudgetExhaustedError(
                    f"{host} asked to be left alone", url=url, retry_in_s=closed - now
                )
            del self._closed_until[host]

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host.lower()
        url = str(request.url)
        policy = self._policies.get(host, HostPolicy())
        # A redirect copies the extensions: the answer of the last hop knows the first host.
        origin = request.extensions.setdefault(_ORIGIN_EXTENSION, host)
        self._check_closed(host, url)
        if policy.hourly_budget is not None:
            wait = self._budget.take(host, policy.hourly_budget)
            if wait is not None:
                raise BudgetExhaustedError(
                    f"the hourly budget for {host} is used up", url=url, retry_in_s=wait
                )
        delay = self._throttle.reserve(host, policy.min_interval_s)
        if delay > 0:
            await self._sleep(delay)
            self._check_closed(host, url)  # another request may have met a 429 meanwhile
        if (
            host == GITHUB_HOST
            and request.url.scheme == "https"
            and request.url.port in (None, 443)
            and self._github_token
            and "authorization" not in request.headers
        ):
            request.headers["Authorization"] = f"Bearer {self._github_token}"

        response = await self._inner.handle_async_request(request)
        status = response.status_code
        if status == 429:
            advised = retry_after_s(response.headers, self._wall_clock())
            # The host that answered, and the one first asked when a redirect led here.
            for closed in {host, str(origin).lower()}:
                self.hold(closed, max(advised or 0.0, MIN_COOLDOWN_S))
        if host == GITHUB_HOST:
            spent = self._note_quota(host, response)
            if spent is not None and status in (403, 429):
                await response.aclose()
                # A reset already passed (clock skew) still defers by the positive minimum.
                wait = max(spent, MIN_RATE_LIMIT_DEFER_S)
                self.hold(host, wait)
                raise BudgetExhaustedError(
                    f"HTTP {status}, {host} says its quota is spent",
                    url=url,
                    retry_in_s=wait,
                    http_status=status,
                )
        limit = request.extensions.get(_CAP_EXTENSION, self._max_bytes)
        # A new Response, so that a client reading it in one go meets the cap as well.
        return httpx.Response(
            status_code=response.status_code,
            headers=response.headers,
            stream=_CappedStream(response.stream, limit, url),  # type: ignore[arg-type]
            extensions=response.extensions,
        )

    def _note_quota(self, host: str, response: httpx.Response) -> float | None:
        """Close ``host`` when GitHub says its quota is spent; the wait, else None."""
        if response.headers.get("x-ratelimit-remaining", "").strip() != "0":
            return None
        try:
            wait = max(0.0, float(response.headers["x-ratelimit-reset"]) - self._wall_clock())
        except (KeyError, ValueError):
            wait = UNKNOWN_RESET_S
        if not math.isfinite(wait):
            wait = UNKNOWN_RESET_S
        self.hold(host, wait)
        return wait

    async def aclose(self) -> None:
        await self._inner.aclose()


def _status_error(status: int, url: str) -> FetchError:
    if status >= 400:
        return FetchError("http_error", f"HTTP {status}", url=url, http_status=status)
    return FetchError("unexpected_status", f"HTTP {status}, not 200", url=url, http_status=status)


def _rate_limited(
    status: int, advised: float | None, url: str, *, attempts: int | None = None
) -> BudgetExhaustedError:
    """The budget error of a 429 that ends a request: never a delay below the minimum."""
    delay = RATE_LIMIT_RETRY_S if advised is None else max(advised, MIN_RATE_LIMIT_DEFER_S)
    said = f"HTTP {status}" if attempts is None else f"HTTP {status} after {attempts} attempts"
    return BudgetExhaustedError(said, url=url, retry_in_s=delay, http_status=status)


async def _decoded(response: httpx.Response, url: str) -> AsyncGenerator[bytes]:
    """The body, decoded in steps of at most ``DECODE_STEP`` bytes.

    httpx decodes a whole network chunk at once, so a few KB of gzip would become megabytes in
    one piece before any cap could act. Gzip and deflate are decoded here in bounded steps;
    anything else goes through httpx's own decoding.

    A compressed body is whole or it is an error, never a prefix: gzip members that follow
    each other are all decoded, a stream that ends before its end marker raises, and so do
    bytes after the last complete stream that are not another gzip member.
    """
    codings = [c.strip().lower() for c in response.headers.get("content-encoding", "").split(",")]
    codings = [c for c in codings if c]
    if codings not in (["gzip"], ["x-gzip"], ["deflate"]):
        async for chunk in response.aiter_bytes():
            yield chunk
        return
    is_gzip = codings != ["deflate"]
    decoder = zlib.decompressobj(zlib.MAX_WBITS | 16 if is_gzip else zlib.MAX_WBITS)
    started = False  # the current decoder has accepted a header
    next_member = False  # the current decoder was made for bytes after the end of a stream
    raw_tried = False  # deflate: the headerless reading has been tried too
    received = False
    async for raw in response.aiter_raw():
        received = received or bool(raw)
        data = raw
        while data:
            if decoder.eof:
                if not is_gzip:
                    raise _after_the_end(url)
                decoder = zlib.decompressobj(zlib.MAX_WBITS | 16)  # the next gzip member
                started, next_member = False, True
            try:
                out = decoder.decompress(data, DECODE_STEP)
            except zlib.error:
                if next_member and not started:
                    raise _after_the_end(url) from None
                if started or is_gzip or raw_tried:
                    raise
                decoder = zlib.decompressobj(-zlib.MAX_WBITS)  # deflate without a zlib header
                raw_tried = True
                continue
            started = True
            if out:
                yield out
            data = decoder.unused_data if decoder.eof else decoder.unconsumed_tail
    while out := decoder.decompress(b"", DECODE_STEP):
        yield out
    if received and not decoder.eof:
        raise FetchError("error", "truncated compressed body", url=url)


def _after_the_end(url: str) -> FetchError:
    return FetchError("error", "unexpected bytes after the end of the compressed body", url=url)


async def _read_capped(response: httpx.Response, limit: int, url: str) -> bytes:
    chunks: list[bytes] = []
    total = 0
    async with aclosing(_decoded(response, url)) as stream:
        async for chunk in stream:
            total += len(chunk)
            if total > limit:
                raise TooLargeError(url, limit, total)
            chunks.append(chunk)
    return b"".join(chunks)


@dataclass(frozen=True)
class _Answer:
    status: int
    headers: httpx.Headers
    body: bytes
    host: str  # the host that answered, after any redirect


class Fetcher:
    """Polite HTTP for the whole application. One instance per process.

    ``policies`` overrides :data:`DEFAULT_POLICIES` host by host. With a ``github_token``,
    ``api.github.com`` gets the token and a 4,000 an hour budget (unless ``policies`` says
    otherwise). ``db`` is only read, and only for ``conditional`` requests.
    """

    client: httpx.AsyncClient
    strict_client: httpx.AsyncClient

    def __init__(
        self,
        *,
        db: Database | None = None,
        policies: Mapping[str, HostPolicy] | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        max_bytes: int = 20_000_000,
        timeout_s: float = 30.0,
        retries: int = 3,
        github_token: str | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        merged = dict(DEFAULT_POLICIES)
        if github_token:
            merged[GITHUB_HOST] = replace(merged[GITHUB_HOST], hourly_budget=GITHUB_TOKEN_BUDGET)
        for host, policy in (policies or {}).items():
            merged[host.lower()] = policy
        self._db = db
        self._max_bytes = max_bytes
        self._retries = retries
        self._sleep = sleep
        self._clock = clock
        self._wall_clock = wall_clock
        polite = PoliteTransport(
            transport or httpx.AsyncHTTPTransport(),
            policies=merged,
            max_bytes=max_bytes,
            github_token=github_token,
            sleep=sleep,
            clock=clock,
            wall_clock=wall_clock,
        )
        common: dict[str, Any] = {
            "transport": polite,
            "headers": {"User-Agent": USER_AGENT},
            "follow_redirects": True,
            "max_redirects": 5,
            "timeout": timeout_s,
        }
        self._polite = polite
        self.client = httpx.AsyncClient(**common)
        self.strict_client = httpx.AsyncClient(
            **common, event_hooks={"response": [self._require_200]}
        )

    async def _require_200(self, response: httpx.Response) -> None:
        """Response hook of the strict client; a redirect is followed, not judged.

        A 429 is the budget of the whole host, as for :meth:`get` (final review, finding 8).
        """
        if response.status_code == 200 or response.is_redirect:
            return
        url = str(response.request.url)
        if response.status_code == 429:
            error = _rate_limited(429, self._retry_after(response.headers), url)
            first = response.request.extensions.get(_ORIGIN_EXTENSION)
            for host in {response.request.url.host, *([str(first)] if first else [])}:
                self._polite.hold(host, error.retry_in_s)
            raise error
        raise _status_error(response.status_code, url)

    async def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        conditional: bool = False,
        max_bytes: int | None = None,
    ) -> FetchResult:
        return await self._fetch(
            "GET", url, params=params, headers=headers, conditional=conditional, max_bytes=max_bytes
        )

    async def post_json(self, url: str, body: Any, *, max_bytes: int | None = None) -> FetchResult:
        return await self._fetch("POST", url, json_body=body, max_bytes=max_bytes)

    async def head(self, url: str) -> FetchResult:
        return await self._fetch("HEAD", url)

    async def aclose(self) -> None:
        await self.client.aclose()
        await self.strict_client.aclose()

    def _cached_validators(self, key: str) -> tuple[str | None, str | None]:
        assert self._db is not None
        with self._db.read() as s:
            row = s.get(HttpCache, key)
            return (None, None) if row is None else (row.etag, row.last_modified)

    async def _fetch(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        json_body: Any = None,
        conditional: bool = False,
        max_bytes: int | None = None,
    ) -> FetchResult:
        started = self._clock()
        limit = self._max_bytes if max_bytes is None else max_bytes
        try:
            target = httpx.URL(url).copy_merge_params(dict(params or {}))
        except httpx.InvalidURL:
            raise FetchError("error", "invalid URL", url=url) from None
        key = str(target)  # the URL as sent, before any redirect; it may hold a secret
        cache_key = redact(key)  # what http_cache is keyed by, and what is safe to store
        sent = dict(headers or {})
        cached: tuple[str | None, str | None] = (None, None)
        if conditional:
            if self._db is None:
                raise ValueError("a conditional request needs a database to read validators from")
            cached = await run_db(lambda: self._cached_validators(cache_key))
            if cached[0] is not None:
                sent.setdefault("If-None-Match", cached[0])
            if cached[1] is not None:
                sent.setdefault("If-Modified-Since", cached[1])
        body_args = {"json": json_body} if method == "POST" else {}
        request = self.client.build_request(
            method, target, headers=sent, extensions={_CAP_EXTENSION: limit}, **body_args
        )

        for attempt in range(self._retries + 1):
            last = attempt == self._retries
            wait = RETRY_WAITS_S[min(attempt, len(RETRY_WAITS_S) - 1)]
            try:
                answer = await self._once(request, key, limit, read_body=method != "HEAD")
            except FetchError:
                raise
            except httpx.TooManyRedirects:
                raise FetchError("redirect_loop", "more than 5 redirects", url=key) from None
            except httpx.UnsupportedProtocol:
                raise FetchError("error", "unsupported URL protocol", url=key) from None
            except httpx.TransportError as exc:  # timeouts and connection errors
                outcome = "timeout" if isinstance(exc, httpx.TimeoutException) else "error"
                message = f"{type(exc).__name__}: {exc}"
                if last:
                    raise FetchError(outcome, message, url=key) from None
                log.warning("fetch %s: %s, retrying in %.0f s", redact(key), redact(message), wait)
                await self._sleep(wait)
                continue
            except (httpx.HTTPError, zlib.error) as exc:  # a body that cannot be decoded
                raise FetchError("error", f"{type(exc).__name__}: {exc}", url=key) from None

            status = answer.status
            if status == 200 or (status == 304 and conditional):
                return self._result(key, cache_key, answer, cached, started)
            if status not in RETRY_STATUSES:
                raise _status_error(status, key)
            advised = self._retry_after(answer.headers)
            if advised is not None and advised > MAX_RETRY_AFTER_S:
                for host in {target.host, answer.host}:
                    self._polite.hold(host, advised)
                raise BudgetExhaustedError(
                    f"HTTP {status}, the host asks for {advised:.0f} s",
                    url=key,
                    retry_in_s=advised,
                    http_status=status,
                )
            if last:
                if status == 429:
                    # Still rate limited after the retries: the whole host is, not one request,
                    # and every other request of the host waits as long (finding 9).
                    error = _rate_limited(429, advised, key, attempts=self._retries + 1)
                    for host in {target.host, answer.host}:  # first asked, and answered
                        self._polite.hold(host, error.retry_in_s)
                    raise error
                raise _status_error(status, key)
            wait = max(wait, advised or 0.0)
            log.warning("fetch %s: HTTP %s, retrying in %.0f s", redact(key), status, wait)
            await self._sleep(wait)
        raise AssertionError("unreachable: the last attempt returns or raises")  # pragma: no cover

    async def _once(
        self, request: httpx.Request, key: str, limit: int, *, read_body: bool
    ) -> _Answer:
        response = await self.client.send(request, stream=True)
        try:
            body = b""
            if response.status_code == 200 and read_body:
                body = await _read_capped(response, limit, key)
            return _Answer(response.status_code, response.headers, body, response.request.url.host)
        finally:
            await response.aclose()

    def _retry_after(self, headers: httpx.Headers) -> float | None:
        return retry_after_s(headers, self._wall_clock())

    def _result(
        self,
        key: str,
        cache_key: str,
        answer: _Answer,
        cached: tuple[str | None, str | None],
        started: float,
    ) -> FetchResult:
        etag = answer.headers.get("etag")
        modified = answer.headers.get("last-modified")
        not_modified = answer.status == 304
        if not_modified:  # a 304 may leave out the validators it was asked about
            etag, modified = etag or cached[0], modified or cached[1]
        return FetchResult(
            url=key,
            status=answer.status,
            headers=answer.headers,
            body=answer.body,
            not_modified=not_modified,
            elapsed_s=self._clock() - started,
            validators=(etag, modified),
            cache_key=cache_key,
        )


def _configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("url")
    parser.add_argument("--out", type=Path, default=None, help="file to save the raw body to")
    parser.add_argument(
        "--post-json", type=Path, default=None, help="POST the JSON in this file instead of a GET"
    )
    parser.add_argument("--head", action="store_true", help="print the status and headers only")


async def _capture(namespace: argparse.Namespace) -> int:
    fetcher = Fetcher(github_token=load_settings().github_token)
    try:
        if namespace.head:
            result = await fetcher.head(namespace.url)
            print(f"HTTP {result.status}")
            for name, value in result.headers.items():
                print(f"{name}: {value}")
            return 0
        if namespace.post_json is not None:
            payload = json.loads(namespace.post_json.read_text("utf-8"))
            result = await fetcher.post_json(namespace.url, payload)
        else:
            result = await fetcher.get(namespace.url)
        namespace.out.parent.mkdir(parents=True, exist_ok=True)
        namespace.out.write_bytes(result.body)
        print(f"saved {len(result.body)} bytes to {namespace.out} (HTTP {result.status})")
        return 0
    except FetchError as exc:
        print(f"fetch failed ({exc.outcome}): {exc}", file=sys.stderr)
        return 1
    finally:
        await fetcher.aclose()


def _handler(namespace: argparse.Namespace) -> int:
    """Neither migrates nor locks, and never touches the database: it may run beside a server."""
    if namespace.head == (namespace.out is not None):
        print("give exactly one of --out FILE and --head", file=sys.stderr)
        return 2
    if namespace.head and namespace.post_json is not None:
        print("--head cannot be combined with --post-json", file=sys.stderr)
        return 2
    try:
        return asyncio.run(_capture(namespace))
    except (OSError, ValueError) as exc:  # unreadable or invalid --post-json file, bad out path
        print(f"fetch failed: {exc}", file=sys.stderr)
        return 1


cli.register("fetch", "fetch one URL politely and save the raw answer", _handler, _configure)
