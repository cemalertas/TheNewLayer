import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from tnl import cli
from tnl.probe import (
    HostThrottle,
    ProbeResult,
    ProbeTarget,
    load_targets,
    make_client,
    probe,
    run_probes,
    write_report,
)


def target(**kw: object) -> ProbeTarget:
    base: dict[str, object] = {
        "key": "t",
        "kind": "technology",
        "url": "https://example.test/api",
        "expect": "json",
    }
    base.update(kw)
    return ProbeTarget(**base)  # type: ignore[arg-type]


def client_for(handler: object) -> httpx.AsyncClient:
    return make_client(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]


async def test_json_ok_counts_top_level_items() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"results": [1, 2, 3]})

    async with client_for(handler) as c:
        r = await probe(target(), c)
    assert r.status == "ok" and r.sample_count == 3 and r.http_status == 200
    assert r.content_type is not None and "json" in r.content_type
    assert r.bytes_read > 0 and r.key == "t"


async def test_json_top_level_list_and_no_list() -> None:
    bodies = iter([[1, 2], {"a": 1}])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=next(bodies))

    async with client_for(handler) as c:
        assert (await probe(target(), c)).sample_count == 2
        assert (await probe(target(), c)).sample_count is None


async def test_atom_counts_entries() -> None:
    xml = (
        '<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom">'
        "<entry><id>1</id></entry><entry><id>2</id></entry></feed>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=xml, headers={"content-type": "application/atom+xml"})

    async with client_for(handler) as c:
        r = await probe(target(expect="atom"), c)
    assert r.status == "ok" and r.sample_count == 2


async def test_rss_counts_items() -> None:
    xml = "<rss><channel><item/><item/><item/></channel></rss>"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=xml, headers={"content-type": "application/xml"})

    async with client_for(handler) as c:
        r = await probe(target(expect="xml"), c)
    assert r.status == "ok" and r.sample_count == 3


async def test_target_needing_key_is_skipped_without_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        pytest.fail("a target with needs set must never be requested")

    async with client_for(handler) as c:
        r = await probe(target(needs="key"), c)
        r2 = await probe(target(needs="contact"), c)
    assert r.status == "skipped" and "key" in r.detail
    assert r2.status == "skipped" and "contact" in r2.detail
    assert r.http_status is None and r.bytes_read == 0


async def test_user_agent_is_generic() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers["user-agent"])
        return httpx.Response(200, json=[])

    async with client_for(handler) as c:
        assert c.headers["user-agent"] == "tnl/0.1"
        await probe(target(), c)
    assert seen == ["tnl/0.1"]


def test_every_target_in_file_loads_and_has_unique_key() -> None:
    targets = load_targets()
    keys = [t.key for t in targets]
    assert len(keys) == len(set(keys)) and len(keys) >= 40
    assert all(t.kind in {"technology", "problem", "linking", "attention"} for t in targets)
    assert all(t.expect in {"json", "xml", "atom", "gzip", "html"} for t in targets)
    assert all(t.needs in {None, "key", "contact"} for t in targets)
    assert all(t.url.startswith("http") for t in targets if t.needs is None)
    assert {t.key for t in targets if t.needs == "key"} >= {"sam_gov", "nexar", "epo_ops"}
    assert {t.key for t in targets if t.needs == "contact"} >= {"sec_edgar", "crossref_polite"}


def test_duplicate_keys_are_rejected(tmp_path: Path) -> None:
    f = tmp_path / "t.toml"
    f.write_text(
        '[[target]]\nkey="a"\nkind="linking"\nurl="http://x"\nexpect="json"\n'
        '[[target]]\nkey="a"\nkind="linking"\nurl="http://y"\nexpect="json"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_targets(f)


async def test_http_403_is_http_error_with_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, text="forbidden")

    async with client_for(handler) as c:
        r = await probe(target(), c)
    assert r.status == "http_error" and r.http_status == 403 and "403" in r.detail


async def test_connection_failure_is_http_error_without_status() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with client_for(handler) as c:
        r = await probe(target(), c)
    assert r.status == "http_error" and r.http_status is None and "refused" in r.detail


async def test_slow_endpoint_times_out() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, json=[])

    async with client_for(handler) as c:
        r = await probe(target(), c, timeout_s=0.2)
    assert r.status == "timeout" and r.elapsed_s < 2


async def test_body_over_cap_stops_reading() -> None:
    sent = 0

    async def body() -> AsyncIterator[bytes]:
        nonlocal sent
        for _ in range(80):  # 5 MB in 64 KiB chunks
            sent += 65536
            yield b"x" * 65536

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body(), headers={"content-type": "application/json"})

    async with client_for(handler) as c:
        r = await probe(target(), c, max_bytes=1000)
    assert r.status == "too_large" and r.bytes_read <= 1000 + 65536
    assert sent < 5_000_000


async def test_redirect_loop_is_reported() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://example.test/api"})

    async with client_for(handler) as c:
        r = await probe(target(), c)
    assert r.status == "redirect_loop"


async def test_redirect_is_followed() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "https://example.test/new"})
        return httpx.Response(200, json=[1])

    async with client_for(handler) as c:
        r = await probe(target(url="https://example.test/old"), c)
    assert r.status == "ok" and r.sample_count == 1


async def test_html_when_json_expected_is_wrong_type() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text="<html><body>Login</body></html>", headers={"content-type": "text/html"}
        )

    async with client_for(handler) as c:
        r = await probe(target(), c)
    assert r.status == "wrong_type" and r.http_status == 200
    assert r.content_type is not None and "html" in r.content_type


async def test_html_served_as_xml_target_is_wrong_type() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<!DOCTYPE html><html></html>")

    async with client_for(handler) as c:
        r = await probe(target(expect="atom"), c)
    assert r.status == "wrong_type"


async def test_html_target_ok() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, text="<!DOCTYPE html><html></html>", headers={"content-type": "text/html"}
        )

    async with client_for(handler) as c:
        r = await probe(target(expect="html"), c)
    assert r.status == "ok" and r.sample_count is None


async def test_head_target_reads_no_body() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        return httpx.Response(200, headers={"content-type": "application/gzip"})

    async with client_for(handler) as c:
        r = await probe(target(method="HEAD", expect="gzip"), c)
    assert methods == ["HEAD"]
    assert r.status == "ok" and r.bytes_read == 0 and r.sample_count is None


async def test_gzip_expected_but_json_served_is_wrong_type() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"a": 1})

    async with client_for(handler) as c:
        r = await probe(target(method="HEAD", expect="gzip"), c)
    assert r.status == "wrong_type"


async def test_post_target_sends_json_body() -> None:
    seen: list[tuple[str, str, bytes]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.headers.get("content-type", ""), request.content))
        return httpx.Response(200, json={"results": [1]})

    body = '{"criteria":{},"limit":3,"offset":0}'
    async with client_for(handler) as c:
        r = await probe(target(method="POST", json_body=body), c)
        await probe(target(method="POST"), c)
    assert r.status == "ok"
    assert seen[0] == ("POST", "application/json", body.encode())
    assert seen[1] == ("POST", "", b"")


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


async def test_same_host_requests_are_spaced() -> None:
    fake = FakeTime()
    throttle = HostThrottle(3.0, clock=fake.clock, sleep=fake.sleep)

    def handler(request: httpx.Request) -> httpx.Response:
        fake.now += 0.5  # the request itself takes half a second
        return httpx.Response(200, json=[])

    a = target(key="a", url="https://one.test/a")
    b = target(key="b", url="https://one.test/b")
    c = target(key="c", url="https://two.test/c")
    async with client_for(handler) as client:
        await run_probes([a, b, c], client, throttle)
    assert fake.sleeps == [pytest.approx(3.0)]  # only b waited; c is another host


async def test_skipped_target_does_not_start_host_clock() -> None:
    fake = FakeTime()
    throttle = HostThrottle(3.0, clock=fake.clock, sleep=fake.sleep)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    skipped = target(key="s", needs="key")
    async with client_for(handler) as client:
        await run_probes([skipped, target(key="a")], client, throttle)
    assert fake.sleeps == []


async def test_run_probes_never_retries() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503)

    async with client_for(handler) as client:
        results = await run_probes([target()], client)
    assert calls == 1 and results[0].status == "http_error"


def test_write_report_creates_dirs_and_timestamped_json(tmp_path: Path) -> None:
    t = target()
    r = ProbeResult("t", "ok", 200, "application/json", 10, 3, 0.1, "")
    when = datetime(2026, 11, 30, 4, 5, 6, tzinfo=UTC)
    out = write_report([t], [r], tmp_path / "deep" / "probes", when)
    assert out.name == "20261130T040506Z.json"
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["results"][0]["key"] == "t" and data["results"][0]["url"] == t.url


def test_cli_registers_probe_and_rejects_unknown_key(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["probe", "--only", "no_such_key"]) == 2
    assert "no_such_key" in capsys.readouterr().err


# ── honesty checks: HTTP 200 alone does not mean the source is usable ──────────


async def test_empty_body_on_get_is_empty_not_ok() -> None:
    async with client_for(lambda request: httpx.Response(200, content=b"")) as client:
        r = await probe(target(expect="html"), client)
    assert r.status == "empty"


async def test_status_202_is_unexpected_status_not_ok() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(202, json={"results": [1]})

    async with client_for(handler) as client:
        r = await probe(target(), client)
    assert r.status == "unexpected_status" and r.http_status == 202


async def test_items_field_counts_the_named_list_not_the_first_one() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"messages": [{"status": "ok"}], "collection": [1, 2]})

    async with client_for(handler) as client:
        r = await probe(target(items_field="collection"), client)
    assert r.status == "ok" and r.sample_count == 2


async def test_items_field_follows_a_dotted_path() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"hits": {"hits": [1, 2, 3, 4]}})

    async with client_for(handler) as client:
        r = await probe(target(items_field="hits.hits"), client)
    assert r.sample_count == 4


async def test_fewer_items_than_required_is_too_few() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"messages": [{"status": "bad dates"}], "collection": []})

    async with client_for(handler) as client:
        r = await probe(target(items_field="collection", min_items=1), client)
    assert r.status == "too_few" and r.sample_count == 0 and "at least 1" in r.detail


async def test_missing_items_field_counts_as_zero() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "nope"})

    async with client_for(handler) as client:
        r = await probe(target(items_field="results", min_items=1), client)
    assert r.status == "too_few" and r.sample_count == 0
