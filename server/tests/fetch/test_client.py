from __future__ import annotations

import asyncio
import gzip
import json
import logging
import math
import random
import zlib
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy import select

from tnl.db import Database
from tnl.db.models import HttpCache
from tnl.fetch.client import (
    DEFAULT_POLICIES,
    BudgetExhaustedError,
    Fetcher,
    FetchError,
    HostPolicy,
    TooLargeError,
)

URL = "https://example.test/data"
ZERO = {"example.test": HostPolicy(0.0)}  # no spacing: retry tests then list only retry waits
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

Handler = Callable[[httpx.Request], httpx.Response]


class FakeTime:
    def __init__(self) -> None:
        self.now = 1000.0
        self.wall = 1_800_000_000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def wall_clock(self) -> float:
        return self.wall

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds
        self.wall += seconds


class Calls:
    """A handler that records every request and when it arrived, and plays answers in order.

    The last answer repeats. An answer is a response or a function of the request.
    """

    def __init__(self, fake: FakeTime, *answers: httpx.Response | Handler) -> None:
        self.fake = fake
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []
        self.times: list[float] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        self.times.append(self.fake.now)
        index = min(len(self.requests), len(self.answers)) - 1
        answer = self.answers[index]
        return answer(request) if callable(answer) else answer


@pytest.fixture
def fake() -> FakeTime:
    return FakeTime()


@pytest.fixture
async def make(fake: FakeTime) -> AsyncIterator[Callable[..., Fetcher]]:
    built: list[Fetcher] = []

    def factory(handler: Handler, **kw: object) -> Fetcher:
        kw.setdefault("policies", ZERO)
        fetcher = Fetcher(
            transport=httpx.MockTransport(handler),
            sleep=fake.sleep,
            clock=fake.clock,
            wall_clock=fake.wall_clock,
            **kw,  # type: ignore[arg-type]
        )
        built.append(fetcher)
        return fetcher

    yield factory
    for fetcher in built:
        await fetcher.aclose()


def seed_cache(db: Database, url: str, etag: str | None, last_modified: str | None) -> None:
    with db.write() as s:
        s.add(HttpCache(url=url, etag=etag, last_modified=last_modified, updated_at=NOW))


def cache_rows(db: Database) -> list[tuple[str, str | None, str | None]]:
    with db.read() as s:
        rows = s.scalars(select(HttpCache).order_by(HttpCache.url)).all()
        return [(r.url, r.etag, r.last_modified) for r in rows]


def hop_to(location: str) -> Handler:
    def hop(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": location})

    return hop


async def test_user_agent_is_tnl(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(fake, httpx.Response(200, text="ok"))
    await make(calls).get(URL)
    assert calls.requests[0].headers["user-agent"] == "tnl/0.1"


async def test_200_returns_body_and_headers(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(
        fake,
        httpx.Response(
            200,
            json={"a": 1},
            headers={"ETag": '"v1"', "Last-Modified": "Mon, 01 Dec 2026 10:00:00 GMT"},
        ),
    )
    result = await make(calls).get(URL, params={"q": "x"})
    assert result.status == 200
    assert result.json() == {"a": 1}
    assert result.body == b'{"a":1}'
    assert result.headers["content-type"] == "application/json"
    assert result.validators == ('"v1"', "Mon, 01 Dec 2026 10:00:00 GMT")
    assert result.not_modified is False
    assert result.url == URL + "?q=x"
    assert calls.requests[0].url.params["q"] == "x"


async def test_text_follows_the_declared_charset(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    headers = {"content-type": "text/plain; charset=latin-1"}
    calls = Calls(fake, httpx.Response(200, content="café".encode("latin-1"), headers=headers))
    assert (await make(calls).get(URL)).text() == "café"


async def test_202_is_unexpected_status(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(fake, httpx.Response(202, text="queued"))
    with pytest.raises(FetchError) as info:
        await make(calls).get(URL)
    assert info.value.outcome == "unexpected_status"
    assert info.value.http_status == 202
    assert len(calls.requests) == 1


async def test_403_is_not_retried(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(fake, httpx.Response(403))
    with pytest.raises(FetchError) as info:
        await make(calls).get(URL)
    assert info.value.outcome == "http_error"
    assert info.value.http_status == 403
    assert len(calls.requests) == 1
    assert fake.sleeps == []


async def test_503_then_200_retries_and_succeeds(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(503), httpx.Response(200, text="ok"))
    result = await make(calls).get(URL)
    assert result.text() == "ok"
    assert fake.sleeps == [2]


async def test_four_503s_raise_after_three_retries(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(503))
    with pytest.raises(FetchError) as info:
        await make(calls).get(URL)
    assert info.value.outcome == "http_error"
    assert info.value.http_status == 503
    assert len(calls.requests) == 4
    assert fake.sleeps == [2, 8, 30]


@pytest.mark.parametrize("status", [429, 500, 502, 504])
async def test_other_retryable_statuses_are_retried(
    fake: FakeTime, make: Callable[..., Fetcher], status: int
) -> None:
    calls = Calls(fake, httpx.Response(status), httpx.Response(200, text="ok"))
    assert (await make(calls).get(URL)).status == 200
    assert fake.sleeps == [2]


async def test_connection_errors_and_timeouts_are_retried(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    def stall(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    calls = Calls(fake, refuse, stall, httpx.Response(200, text="ok"))
    assert (await make(calls).get(URL)).status == 200
    assert fake.sleeps == [2, 8]


async def test_timeouts_report_the_timeout_outcome(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    def stall(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(FetchError) as info:
        await make(Calls(fake, stall)).get(URL)
    assert info.value.outcome == "timeout"
    assert fake.sleeps == [2, 8, 30]


async def test_a_connection_that_never_works_reports_the_error_outcome(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(FetchError) as info:
        await make(Calls(fake, refuse), retries=1).get(URL)
    assert info.value.outcome == "error"
    assert info.value.http_status is None


async def test_retries_setting_limits_the_attempts(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(503))
    with pytest.raises(FetchError):
        await make(calls, retries=1).get(URL)
    assert len(calls.requests) == 2
    assert fake.sleeps == [2]


async def test_retry_after_is_honoured_up_to_120_seconds(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(
        fake, httpx.Response(429, headers={"Retry-After": "45"}), httpx.Response(200, text="ok")
    )
    await make(calls).get(URL)
    assert fake.sleeps == [45]


async def test_a_429_after_the_retries_is_a_budget_for_the_whole_host(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(429))
    with pytest.raises(BudgetExhaustedError) as info:
        await make(calls).get(URL)
    assert info.value.retry_in_s == 900
    assert info.value.http_status == 429
    assert len(calls.requests) == 4
    assert fake.sleeps == [2, 8, 30]

    calls = Calls(fake, httpx.Response(429, headers={"Retry-After": "30"}))
    with pytest.raises(BudgetExhaustedError) as info:
        await make(calls).get(URL)
    assert info.value.retry_in_s == 30

    # Other statuses stay plain errors after the retries.
    calls = Calls(fake, httpx.Response(503))
    with pytest.raises(FetchError) as plain:
        await make(calls).get(URL)
    assert not isinstance(plain.value, BudgetExhaustedError)


async def test_retry_after_longer_than_120s_raises_budget(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(429, headers={"Retry-After": "121"}))
    with pytest.raises(BudgetExhaustedError) as info:
        await make(calls).get(URL)
    assert info.value.outcome == "budget"
    assert info.value.retry_in_s == 121
    assert info.value.http_status == 429
    assert len(calls.requests) == 1
    assert fake.sleeps == []


async def test_decoded_body_over_cap_raises_too_large(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    bomb = gzip.compress(b"\0" * 5_000_000)
    assert len(bomb) < 10_000  # a few KB of gzip that expand to 5 MB
    calls = Calls(fake, httpx.Response(200, content=bomb, headers={"content-encoding": "gzip"}))
    with pytest.raises(TooLargeError) as info:
        await make(calls, max_bytes=100_000).get(URL)
    assert info.value.outcome == "too_large"
    assert info.value.bytes_read < 300_000  # the read stopped near the cap, not at 5 MB
    assert len(calls.requests) == 1


async def test_small_gzip_body_is_decoded(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    payload = b"hello " * 1000
    headers = {"content-encoding": "gzip"}
    calls = Calls(fake, httpx.Response(200, content=gzip.compress(payload), headers=headers))
    assert (await make(calls).get(URL)).body == payload


async def test_deflate_bomb_is_stopped_too(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    bomb = zlib.compress(b"\0" * 5_000_000)
    calls = Calls(fake, httpx.Response(200, content=bomb, headers={"content-encoding": "deflate"}))
    with pytest.raises(TooLargeError) as info:
        await make(calls, max_bytes=100_000).get(URL)
    assert info.value.bytes_read < 300_000


async def test_a_corrupt_gzip_body_is_an_error_not_a_crash(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    broken = httpx.Response(
        200, stream=httpx.ByteStream(b"not gzip"), headers={"content-encoding": "gzip"}
    )  # stream=, because content= would be decoded (and fail) right here
    calls = Calls(fake, broken)
    with pytest.raises(FetchError) as info:
        await make(calls).get(URL)
    assert info.value.outcome == "error"


class Chunks(httpx.AsyncByteStream):
    """A body delivered in pieces of ``size`` bytes, as a network would."""

    def __init__(self, data: bytes, size: int) -> None:
        self.data = data
        self.size = size

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for start in range(0, len(self.data), self.size):
            yield self.data[start : start + self.size]


def encoded(data: bytes, coding: str | None, size: int = 1 << 20) -> httpx.Response:
    """A 200 whose body is ``data`` as given (already compressed), under ``coding``.

    ``stream=``, because ``content=`` would be decoded by httpx right here.
    """
    headers = {} if coding is None else {"content-encoding": coding}
    return httpx.Response(200, stream=Chunks(data, size), headers=headers)


def raw_deflate(data: bytes) -> bytes:
    packer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    return packer.compress(data) + packer.flush()


NOISE = random.Random(7).randbytes(100_000)  # does not compress: a cut stream loses real data


async def test_every_member_of_a_multi_member_gzip_body_is_returned(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    body = gzip.compress(b"first-member|") + gzip.compress(b"second-member")
    calls = Calls(fake, encoded(body, "gzip"))
    assert (await make(calls).get(URL)).body == b"first-member|second-member"


@pytest.mark.parametrize("size", [1, 3, 17])
async def test_members_split_across_network_chunks_are_still_whole(
    fake: FakeTime, make: Callable[..., Fetcher], size: int
) -> None:
    body = gzip.compress(b"first-member|") + gzip.compress(b"second|") + gzip.compress(b"third")
    calls = Calls(fake, encoded(body, "gzip", size))
    assert (await make(calls).get(URL)).body == b"first-member|second|third"


async def test_the_cap_counts_bytes_across_gzip_members(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    member = gzip.compress(b"\x00" * 60_000)
    calls = Calls(fake, encoded(member * 2, "gzip"))
    with pytest.raises(TooLargeError):
        await make(calls, max_bytes=100_000).get(URL)
    calls = Calls(fake, encoded(member * 2, "gzip"))
    assert len((await make(calls, max_bytes=200_000).get(URL)).body) == 120_000


@pytest.mark.parametrize("coding", ["gzip", "deflate", "raw-deflate"])
@pytest.mark.parametrize("size", [1 << 20, 1000])
async def test_a_truncated_compressed_body_is_an_error_never_a_prefix(
    fake: FakeTime, make: Callable[..., Fetcher], coding: str, size: int
) -> None:
    whole = {
        "gzip": gzip.compress(NOISE),
        "deflate": zlib.compress(NOISE),
        "raw-deflate": raw_deflate(NOISE),
    }[coding]
    calls = Calls(fake, encoded(whole[: len(whole) // 2], coding.replace("raw-", ""), size))
    with pytest.raises(FetchError) as info:
        await make(calls).get(URL)
    assert info.value.outcome == "error"
    assert "truncated" in str(info.value)


async def test_a_gzip_body_cut_inside_the_second_member_is_an_error(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    second = gzip.compress(NOISE)
    body = gzip.compress(b"first-member|") + second[: len(second) // 2]
    with pytest.raises(FetchError) as info:
        await make(Calls(fake, encoded(body, "gzip"))).get(URL)
    assert info.value.outcome == "error"
    assert "truncated" in str(info.value)


async def test_a_gzip_body_cut_inside_the_next_header_is_an_error(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    body = gzip.compress(b"first-member|") + gzip.compress(b"second")[:4]
    with pytest.raises(FetchError) as info:
        await make(Calls(fake, encoded(body, "gzip"))).get(URL)
    assert info.value.outcome == "error"


@pytest.mark.parametrize("tail", [b"junk", b"\x00\x00\x00\x00", b"\x1f"])
@pytest.mark.parametrize("size", [1 << 20, 1])
async def test_bytes_after_the_last_gzip_member_are_an_error(
    fake: FakeTime, make: Callable[..., Fetcher], tail: bytes, size: int
) -> None:
    body = gzip.compress(b"first-member|") + tail
    with pytest.raises(FetchError) as info:
        await make(Calls(fake, encoded(body, "gzip", size))).get(URL)
    assert info.value.outcome == "error"


async def test_junk_after_a_gzip_member_says_so(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    body = gzip.compress(b"first-member|") + b"junk"
    with pytest.raises(FetchError, match="after the end"):
        await make(Calls(fake, encoded(body, "gzip"))).get(URL)


@pytest.mark.parametrize("coding", ["deflate", "raw-deflate"])
async def test_bytes_after_a_deflate_stream_are_an_error(
    fake: FakeTime, make: Callable[..., Fetcher], coding: str
) -> None:
    packed = zlib.compress(b"payload") if coding == "deflate" else raw_deflate(b"payload")
    calls = Calls(fake, encoded(packed + b"junk", "deflate"))
    with pytest.raises(FetchError, match="after the end") as info:
        await make(calls).get(URL)
    assert info.value.outcome == "error"


async def test_a_corrupt_second_gzip_member_is_an_error(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    second = bytearray(gzip.compress(b"second member, long enough to corrupt" * 20))
    second[20:30] = b"\xff" * 10
    body = gzip.compress(b"first-member|") + bytes(second)
    with pytest.raises(FetchError) as info:
        await make(Calls(fake, encoded(body, "gzip"))).get(URL)
    assert info.value.outcome == "error"


async def test_zlib_wrapped_deflate_is_decoded(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, encoded(zlib.compress(b"payload " * 500), "deflate", 100))
    assert (await make(calls).get(URL)).body == b"payload " * 500


async def test_raw_deflate_without_a_zlib_header_is_decoded(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, encoded(raw_deflate(b"payload " * 500), "deflate", 100))
    assert (await make(calls).get(URL)).body == b"payload " * 500


async def test_garbage_under_a_deflate_header_is_an_error_not_a_hang(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    with pytest.raises(FetchError) as info:
        await asyncio.wait_for(
            make(Calls(fake, encoded(b"this is not deflate", "deflate"))).get(URL), timeout=5
        )
    assert info.value.outcome == "error"


async def test_a_body_without_content_encoding_is_returned_as_it_came(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    body = gzip.compress(b"looks like gzip, but nobody said so")
    calls = Calls(fake, encoded(body, None, 5))
    assert (await make(calls).get(URL)).body == body


async def test_an_empty_body_under_a_gzip_header_is_an_empty_body(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, encoded(b"", "gzip"))
    assert (await make(calls).get(URL)).body == b""


async def test_per_call_cap_overrides_the_default(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, content=b"x" * 500))
    fetcher = make(calls, max_bytes=100)
    with pytest.raises(TooLargeError):
        await fetcher.get(URL)
    assert len((await fetcher.get(URL, max_bytes=1000)).body) == 500


async def test_cap_applies_after_a_redirect(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(
        fake, hop_to("https://example.test/final"), httpx.Response(200, content=b"x" * 5000)
    )
    with pytest.raises(TooLargeError):
        await make(calls, max_bytes=1000).get(URL)
    assert [r.url.path for r in calls.requests] == ["/data", "/final"]


async def test_raw_cap_applies_to_any_client_built_on_the_transport(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, content=b"x" * 5000))
    with pytest.raises(TooLargeError):
        await make(calls, max_bytes=1000).client.get(URL)


async def test_redirect_loop_is_reported(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    with pytest.raises(FetchError) as info:
        await make(Calls(fake, hop_to(URL))).get(URL)
    assert info.value.outcome == "redirect_loop"
    assert fake.sleeps == []  # a loop is not retried


async def test_conditional_get_sends_etag_and_returns_not_modified(
    db: Database, fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    seed_cache(db, URL, '"v1"', "Mon, 01 Dec 2026 10:00:00 GMT")
    calls = Calls(fake, httpx.Response(304, headers={"ETag": '"v1"'}))
    result = await make(calls, db=db).get(URL, conditional=True)
    assert result.not_modified is True
    assert result.status == 304
    assert result.body == b""
    sent = calls.requests[0].headers
    assert sent["if-none-match"] == '"v1"'
    assert sent["if-modified-since"] == "Mon, 01 Dec 2026 10:00:00 GMT"
    assert result.validators == ('"v1"', "Mon, 01 Dec 2026 10:00:00 GMT")


async def test_cache_key_is_the_url_as_sent_with_its_query(
    db: Database, fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    seed_cache(db, URL + "?page=2", '"p2"', None)
    seed_cache(db, URL, '"bare"', None)
    calls = Calls(fake, httpx.Response(200, text="x"))
    await make(calls, db=db).get(URL, params={"page": "2"}, conditional=True)
    assert calls.requests[0].headers["if-none-match"] == '"p2"'
    assert "if-modified-since" not in calls.requests[0].headers


async def test_cache_key_has_no_secret_but_keeps_the_rest_of_the_query(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    result = await make(calls).get(URL, params={"key": "SECRET", "q": "x"})
    assert "SECRET" not in result.cache_key
    assert result.cache_key == URL + "?key=***&q=x"
    assert calls.requests[0].url.params["key"] == "SECRET"  # the request itself still sends it


async def test_cache_key_redacts_every_secret_parameter_in_any_case(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    url = f"{URL}?Key=S1&API_KEY=S2&Access_Token=S3&token=S4&client_secret=S5&page=2"
    result = await make(calls).get(url)
    assert (
        result.cache_key
        == f"{URL}?Key=***&API_KEY=***&Access_Token=***&token=***&client_secret=***&page=2"
    )


async def test_cache_key_is_the_request_url_before_any_redirect(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, hop_to("https://example.test/final"), httpx.Response(200, text="x"))
    result = await make(calls).get(URL, params={"q": "1"})
    assert result.cache_key == URL + "?q=1"


async def test_conditional_request_finds_the_row_stored_under_the_redacted_key(
    db: Database, fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    seed_cache(db, URL + "?key=***&q=x", '"v9"', "Mon, 01 Dec 2026 10:00:00 GMT")
    seed_cache(db, URL + "?key=SECRET&q=x", '"leaky"', None)  # a secret key is never looked up
    calls = Calls(fake, httpx.Response(304))
    result = await make(calls, db=db).get(URL, params={"key": "SECRET", "q": "x"}, conditional=True)
    sent = calls.requests[0].headers
    assert sent["if-none-match"] == '"v9"'
    assert sent["if-modified-since"] == "Mon, 01 Dec 2026 10:00:00 GMT"
    assert result.not_modified is True
    assert "SECRET" not in result.cache_key


async def test_cache_key_is_the_url_before_any_redirect(
    db: Database, fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    seed_cache(db, URL, '"first"', None)
    calls = Calls(fake, hop_to("https://example.test/final"), httpx.Response(200, text="x"))
    await make(calls, db=db).get(URL, conditional=True)
    assert calls.requests[0].headers["if-none-match"] == '"first"'


async def test_conditional_without_a_cached_row_sends_no_validators(
    db: Database, fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    await make(calls, db=db).get(URL, conditional=True)
    assert "if-none-match" not in calls.requests[0].headers
    assert "if-modified-since" not in calls.requests[0].headers


async def test_not_conditional_sends_no_validators_even_with_a_cached_row(
    db: Database, fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    seed_cache(db, URL, '"v1"', None)
    calls = Calls(fake, httpx.Response(200, text="x"))
    await make(calls, db=db).get(URL)
    assert "if-none-match" not in calls.requests[0].headers


async def test_304_without_a_conditional_request_is_unexpected(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    with pytest.raises(FetchError) as info:
        await make(Calls(fake, httpx.Response(304))).get(URL)
    assert info.value.outcome == "unexpected_status"


async def test_fetcher_never_writes_http_cache(
    db: Database, fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    seed_cache(db, URL, '"old"', None)
    before = cache_rows(db)
    answers = Calls(
        fake,
        httpx.Response(200, text="new", headers={"ETag": '"new"', "Last-Modified": "x"}),
        httpx.Response(304),
    )
    fetcher = make(answers, db=db)
    await fetcher.get(URL, conditional=True)
    await fetcher.get(URL, conditional=True)
    await fetcher.get("https://example.test/other", conditional=True)
    assert cache_rows(db) == before


async def test_conditional_needs_a_database(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    fetcher = make(Calls(fake, httpx.Response(200)))
    with pytest.raises(ValueError, match="database"):
        await fetcher.get(URL, conditional=True)


async def test_same_host_requests_are_spaced(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, policies={})  # the default: 3 s between two requests to a host
    await fetcher.get(URL)
    await fetcher.get(URL)
    assert fake.sleeps == [pytest.approx(3.0)]
    assert calls.times[1] - calls.times[0] == pytest.approx(3.0)


async def test_policy_spacing_is_per_host(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, policies={"example.test": HostPolicy(0.2)})
    await fetcher.get(URL)
    await fetcher.get(URL)
    await fetcher.get("https://other.test/")  # another host, default policy: no wait
    assert fake.sleeps == [pytest.approx(0.2)]


def test_default_policies_are_the_plan_values() -> None:
    assert DEFAULT_POLICIES == {
        "api.github.com": HostPolicy(1.0, 50),
        "api.stackexchange.com": HostPolicy(1.0, 12),
        "hn.algolia.com": HostPolicy(1.0),
        "hacker-news.firebaseio.com": HostPolicy(0.2),
    }
    assert HostPolicy() == HostPolicy(3.0, None)


async def test_concurrent_requests_to_one_host_do_not_start_together(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, policies={})
    await asyncio.gather(fetcher.get(URL), fetcher.get(URL), fetcher.get(URL))
    assert sorted(calls.times) == [1000.0, 1003.0, 1006.0]


async def test_strict_client_raises_on_202(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    fetcher = make(Calls(fake, httpx.Response(202, text="queued")))
    with pytest.raises(FetchError) as info:
        await fetcher.strict_client.get(URL)
    assert info.value.outcome == "unexpected_status"
    assert info.value.http_status == 202


async def test_strict_client_raises_http_error_and_passes_200(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, text="ok"), httpx.Response(404))
    fetcher = make(calls)
    assert (await fetcher.strict_client.get(URL)).text == "ok"
    with pytest.raises(FetchError) as info:
        await fetcher.strict_client.get(URL)
    assert info.value.outcome == "http_error"


async def test_strict_client_follows_redirects(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    fetcher = make(
        Calls(fake, hop_to("https://example.test/final"), httpx.Response(200, text="ok"))
    )
    assert (await fetcher.strict_client.get(URL)).text == "ok"


async def test_shared_client_goes_through_the_same_politeness(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, policies={})
    await fetcher.client.get(URL)
    await fetcher.client.get(URL)
    assert calls.times[1] - calls.times[0] == pytest.approx(3.0)
    assert calls.requests[0].headers["user-agent"] == "tnl/0.1"


async def test_hourly_budget_raises_instead_of_sleeping(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, policies={"example.test": HostPolicy(0.0, 2)})
    await fetcher.get(URL)
    await fetcher.get(URL)
    with pytest.raises(BudgetExhaustedError) as info:
        await fetcher.get(URL)
    assert info.value.outcome == "budget"
    assert info.value.retry_in_s == pytest.approx(3600)
    assert len(calls.requests) == 2
    assert fake.sleeps == []
    fake.now += 3601
    await fetcher.get(URL)


async def test_retries_use_the_hourly_budget_too(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(503))
    fetcher = make(calls, policies={"example.test": HostPolicy(0.0, 2)})
    with pytest.raises(BudgetExhaustedError):
        await fetcher.get(URL)
    assert len(calls.requests) == 2


def _github(remaining: int, reset: float) -> httpx.Response:
    return httpx.Response(
        200,
        json={"ok": True},
        headers={"x-ratelimit-remaining": str(remaining), "x-ratelimit-reset": str(int(reset))},
    )


async def test_rate_limit_zero_returns_this_answer_and_blocks_the_next(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    gh = "https://api.github.com/search/repositories"
    calls = Calls(fake, _github(0, fake.wall + 100), _github(4, fake.wall + 100))
    fetcher = make(calls, policies={"api.github.com": HostPolicy(0.0, 50)})
    first = await fetcher.get(gh)
    assert first.json() == {"ok": True}
    with pytest.raises(BudgetExhaustedError) as info:
        await fetcher.get(gh)
    assert info.value.retry_in_s == pytest.approx(100)
    assert len(calls.requests) == 1
    fake.now += 101  # the block ends at the reset time
    fake.wall += 101
    assert (await fetcher.get(gh)).status == 200


async def test_rate_limit_deadline_follows_the_wall_clock_not_the_monotonic_one(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    gh = "https://api.github.com/x"
    fake.now = 5.0  # the monotonic and the wall clock share no origin
    fake.wall = 2_000_000_000.0
    calls = Calls(fake, _github(0, 2_000_000_030.0), httpx.Response(200, text="x"))
    fetcher = make(calls, policies={"api.github.com": HostPolicy(0.0)})
    await fetcher.get(gh)
    with pytest.raises(BudgetExhaustedError) as info:
        await fetcher.get(gh)
    assert info.value.retry_in_s == pytest.approx(30)


async def test_rate_limit_remaining_above_zero_blocks_nothing(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    gh = "https://api.github.com/x"
    calls = Calls(fake, _github(7, fake.wall + 100))
    fetcher = make(calls, policies={"api.github.com": HostPolicy(0.0)})
    await fetcher.get(gh)
    await fetcher.get(gh)
    assert len(calls.requests) == 2


async def test_github_token_goes_to_api_github_com_only(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, github_token="tok-123", policies={})
    await fetcher.get("https://api.github.com/user")
    await fetcher.get("https://example.test/data")
    await fetcher.get("https://raw.githubusercontent.com/a/b")
    github, other, raw = calls.requests
    assert github.headers["authorization"] == "Bearer tok-123"
    assert "authorization" not in other.headers
    assert "authorization" not in raw.headers


async def test_github_token_is_not_sent_after_a_redirect_to_another_host(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, hop_to("https://example.test/blob"), httpx.Response(200, text="x"))
    await make(calls, github_token="tok-123").get("https://api.github.com/download")
    assert "authorization" in calls.requests[0].headers
    assert "authorization" not in calls.requests[1].headers


async def test_without_a_token_github_keeps_its_own_policy(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    gh = "https://api.github.com/x"
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, policies={"api.github.com": HostPolicy(0.0, 2)})
    await fetcher.get(gh)
    await fetcher.get(gh)
    with pytest.raises(BudgetExhaustedError):
        await fetcher.get(gh)


async def test_with_a_token_github_budget_is_4000_an_hour(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    gh = "https://api.github.com/x"
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, github_token="t", policies={})
    for _ in range(60):  # the unauthenticated limit is 50
        await fetcher.get(gh)
    assert len(calls.requests) == 60


async def test_post_json_sends_the_body(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(fake, httpx.Response(200, json={"hits": 1}))
    result = await make(calls).post_json(URL, {"q": "pump", "n": 2})
    request = calls.requests[0]
    assert request.method == "POST"
    assert json.loads(request.content) == {"q": "pump", "n": 2}
    assert request.headers["content-type"] == "application/json"
    assert result.json() == {"hits": 1}


async def test_head_returns_status_and_headers_without_a_body(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(200, headers={"Content-Length": "999999999"}))
    result = await make(calls, max_bytes=10).head(URL)
    assert calls.requests[0].method == "HEAD"
    assert result.status == 200
    assert result.body == b""
    assert result.headers["content-length"] == "999999999"


async def test_extra_headers_are_sent(fake: FakeTime, make: Callable[..., Fetcher]) -> None:
    calls = Calls(fake, httpx.Response(200, text="x"))
    await make(calls).get(URL, headers={"Accept": "application/vnd.github+json"})
    assert calls.requests[0].headers["accept"] == "application/vnd.github+json"


async def test_secrets_in_the_query_never_reach_errors_or_logs(
    fake: FakeTime, make: Callable[..., Fetcher], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    secret_url = (
        "https://example.test/data?q=ok&Key=SECRET1&API_KEY=SECRET2&access_token=SECRET3"
        "&token=SECRET4&Client_Secret=SECRET5"
    )
    clean_url = (
        "https://example.test/data?q=ok&Key=***&API_KEY=***&access_token=***"
        "&token=***&Client_Secret=***"
    )
    secrets = [f"SECRET{i}" for i in range(1, 6)]

    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    for answer in (httpx.Response(404), httpx.Response(503), httpx.Response(202), broken):
        with pytest.raises(FetchError) as info:
            await make(Calls(fake, answer), retries=1).get(secret_url)
        error = info.value
        shown = f"{error} {error.url} {error!r}"
        assert not any(s in shown for s in secrets)
        assert error.url == clean_url
    assert not any(s in caplog.text for s in secrets)


async def test_secrets_are_hidden_in_too_large_and_budget_errors(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    url = "https://example.test/data?api_key=SECRET"
    with pytest.raises(TooLargeError) as big:
        await make(Calls(fake, httpx.Response(200, content=b"x" * 100)), max_bytes=10).get(url)
    assert "SECRET" not in f"{big.value} {big.value.url}"
    with pytest.raises(BudgetExhaustedError) as slow:
        await make(Calls(fake, httpx.Response(429, headers={"Retry-After": "999"}))).get(url)
    assert "SECRET" not in f"{slow.value} {slow.value.url}"


async def test_header_values_are_never_in_an_error(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(401, headers={"x-note": "HEADERSECRET"}))
    with pytest.raises(FetchError) as info:
        await make(calls, github_token="TOKENSECRET").get("https://api.github.com/user")
    shown = f"{info.value} {info.value.url}"
    assert "TOKENSECRET" not in shown
    assert "HEADERSECRET" not in shown


async def test_aclose_closes_both_clients() -> None:
    fetcher = Fetcher(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    await fetcher.aclose()
    assert fetcher.client.is_closed
    assert fetcher.strict_client.is_closed


def test_probe_still_exports_host_throttle() -> None:
    import tnl.fetch.throttle as throttle
    import tnl.probe as probe
    from tnl.probe import USER_AGENT, HostThrottle

    assert HostThrottle is throttle.HostThrottle
    assert probe.HostThrottle is throttle.HostThrottle
    assert USER_AGENT is throttle.USER_AGENT
    assert probe.USER_AGENT is throttle.USER_AGENT
    assert USER_AGENT == "tnl/0.1"


# --- final review: quota, rate limits, token and wire logs -----------------------------------


async def test_a_github_403_with_its_quota_spent_is_a_budget_with_the_reset_delay(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    # Final review finding 7: GitHub answers a spent quota with 403 (or 429) and
    # x-ratelimit-remaining 0. It is a budget to wait for, not an error of the repository.
    gh = "https://api.github.com/repos/a/b/releases"
    spent = httpx.Response(
        403,
        json={"message": "API rate limit exceeded"},
        headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(fake.wall + 100))},
    )
    calls = Calls(fake, spent)
    fetcher = make(calls, policies={"api.github.com": HostPolicy(0.0)})
    with pytest.raises(BudgetExhaustedError) as info:
        await fetcher.get(gh)
    assert info.value.retry_in_s == pytest.approx(100)
    assert info.value.http_status == 403
    with pytest.raises(BudgetExhaustedError):
        await fetcher.strict_client.get(gh)  # the host stays closed, for any client
    assert len(calls.requests) == 1


async def test_the_strict_client_turns_a_429_into_a_budget(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    # Final review finding 8: the scraper's client used to raise a plain FetchError for 429.
    calls = Calls(fake, httpx.Response(429, headers={"Retry-After": "300"}))
    fetcher = make(calls)
    with pytest.raises(BudgetExhaustedError) as info:
        await fetcher.strict_client.get(URL)
    assert info.value.retry_in_s == pytest.approx(300)
    assert info.value.http_status == 429
    calls = Calls(fake, httpx.Response(429))
    with pytest.raises(BudgetExhaustedError) as plain:
        await make(calls).strict_client.get(URL)
    assert plain.value.retry_in_s == pytest.approx(900)


async def test_a_429_closes_the_host_for_every_later_request(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    # Final review finding 9: the deferral of one job left the host open to the others.
    calls = Calls(fake, httpx.Response(429, headers={"Retry-After": "600"}))
    fetcher = make(calls)
    with pytest.raises(BudgetExhaustedError):
        await fetcher.get(URL)
    with pytest.raises(BudgetExhaustedError) as again:
        await fetcher.get("https://example.test/other")
    assert again.value.retry_in_s == pytest.approx(600)
    assert len(calls.requests) == 1  # the second request was never sent


async def test_a_429_with_retry_after_zero_defers_by_a_positive_minimum(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    calls = Calls(fake, httpx.Response(429, headers={"Retry-After": "0"}))
    with pytest.raises(BudgetExhaustedError) as info:
        await make(calls).get(URL)
    assert info.value.retry_in_s >= 30
    assert len(calls.requests) == 4


async def test_the_cooldown_is_checked_again_after_the_spacing_wait(fake: FakeTime) -> None:
    # A request waits for its slot; meanwhile another request of the host meets a 429. The
    # waiting one must not be sent when its slot comes.
    calls = Calls(
        fake,
        httpx.Response(200, text="first"),
        httpx.Response(429, headers={"Retry-After": "500"}),
        httpx.Response(200, text="never"),
    )
    nested: list[BaseException] = []

    async def sleep(seconds: float) -> None:
        await fake.sleep(seconds)
        if not nested:
            nested.append(AssertionError("running"))
            try:
                await fetcher.get("https://example.test/meanwhile")
            except BudgetExhaustedError as exc:
                nested[0] = exc

    fetcher = Fetcher(
        transport=httpx.MockTransport(calls),
        policies={"example.test": HostPolicy(3.0)},
        sleep=sleep,
        clock=fake.clock,
        wall_clock=fake.wall_clock,
    )
    try:
        await fetcher.get(URL)
        with pytest.raises(BudgetExhaustedError):
            await fetcher.get(URL)
    finally:
        await fetcher.aclose()
    assert isinstance(nested[0], BudgetExhaustedError)
    assert len(calls.requests) == 2  # the waiting request was not sent


async def test_the_github_token_goes_only_to_https_on_the_default_port(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    # Final review finding 11: a redirect to http://api.github.com got the token again.
    calls = Calls(fake, httpx.Response(200, text="x"))
    fetcher = make(calls, github_token="tok-123", policies={})
    await fetcher.get("http://api.github.com/x")
    await fetcher.get("https://api.github.com:8443/x")
    await fetcher.get("https://api.github.com:443/x")
    plain, other_port, default_port = calls.requests
    assert "authorization" not in plain.headers
    assert "authorization" not in other_port.headers
    assert default_port.headers["authorization"] == "Bearer tok-123"


def test_httpcore_debug_lines_never_show_a_secret(caplog: pytest.LogCaptureFixture) -> None:
    # Final review finding 12: httpcore's DEBUG trace logs response headers, and a redirect's
    # Location can carry the Stack Exchange key.
    caplog.set_level(logging.DEBUG)
    for name in ("httpcore.http11", "httpcore.http2", "httpcore.connection", "httpcore.proxy"):
        logging.getLogger(name).debug(
            "receive_response_headers.complete return_value=(b'HTTP/1.1', 302, b'Found', "
            "[(b'Location', b'https://api.stackexchange.com/2.3/q?key=SECRET1&site=x')])"
        )
        logging.getLogger(name).debug("%s", "https://x.test/?access_token=SECRET2")
    assert "SECRET" not in caplog.text
    assert "key=***" in caplog.text


# --- targeted round: the host that answered, non-finite delays, a passed reset -------------


async def test_a_redirected_429_closes_the_host_that_answered_and_the_first_one(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    # Re-review, finding 9: the cooldown went to the first host only; the host that said 429
    # reopened after two seconds.
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host == "example.test":
            return httpx.Response(302, headers={"location": "https://mirror.test/data"})
        return httpx.Response(429)

    calls = Calls(fake, answer)
    policies = {"example.test": HostPolicy(0.0), "mirror.test": HostPolicy(0.0)}
    fetcher = make(calls, policies=policies, retries=0)
    with pytest.raises(BudgetExhaustedError) as first:
        await fetcher.get(URL)
    assert first.value.retry_in_s == pytest.approx(900)
    for url in ("https://mirror.test/other", "https://example.test/other"):
        with pytest.raises(BudgetExhaustedError) as closed:
            await fetcher.get(url)
        assert closed.value.retry_in_s == pytest.approx(900)
    assert len(calls.requests) == 2  # the redirect and the 429; nothing after

    strict = make(Calls(fake, answer), policies=policies)
    with pytest.raises(BudgetExhaustedError):
        await strict.strict_client.get(URL)
    with pytest.raises(BudgetExhaustedError) as by_strict:
        await strict.get("https://mirror.test/other")
    assert by_strict.value.retry_in_s == pytest.approx(900)


@pytest.mark.parametrize("value", ["inf", "nan", "1e400"])
async def test_a_non_finite_retry_after_never_closes_a_host_for_good(
    fake: FakeTime, make: Callable[..., Fetcher], value: str
) -> None:
    calls = Calls(fake, httpx.Response(429, headers={"Retry-After": value}))
    fetcher = make(calls, retries=0)
    with pytest.raises(BudgetExhaustedError) as info:
        await fetcher.get(URL)
    assert math.isfinite(info.value.retry_in_s) and info.value.retry_in_s >= 30
    fake.now += 3601
    fake.wall += 3601
    calls.answers = [httpx.Response(200, text="ok")]
    assert (await fetcher.get(URL)).status == 200  # the host opened again


async def test_a_github_quota_with_a_non_finite_or_passed_reset_keeps_a_finite_positive_wait(
    fake: FakeTime, make: Callable[..., Fetcher]
) -> None:
    gh = "https://api.github.com/repos/a/b/issues"
    for reset in ("inf", "nan", str(int(fake.wall - 50))):
        spent = httpx.Response(
            403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": reset}
        )
        fetcher = make(Calls(fake, spent), policies={"api.github.com": HostPolicy(0.0)})
        with pytest.raises(BudgetExhaustedError) as info:
            await fetcher.get(gh)
        wait = info.value.retry_in_s
        assert math.isfinite(wait) and 30 <= wait <= 3600, (reset, wait)
