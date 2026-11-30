import json

import httpx
import pytest

from tnl.llm.base import LLMOutputError, LLMUnavailableError
from tnl.llm.ollama import OllamaBackend

from .conftest import SCHEMA


def backend(handler) -> OllamaBackend:
    return OllamaBackend(default_model="m", transport=httpx.MockTransport(handler))


def reply(content: str, **extra) -> httpx.Response:
    return httpx.Response(200, json={"message": {"content": content}, **extra})


async def test_posts_schema_as_format_and_parses_content():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return reply('{"ok": true}', prompt_eval_count=12, eval_count=5)

    r = await backend(handler).complete_json(system="SYS", prompt="PROMPT", schema=SCHEMA)
    body = seen["body"]
    assert seen["url"] == "http://127.0.0.1:11434/api/chat"
    assert body["format"] == SCHEMA and body["stream"] is False and body["model"] == "m"
    assert body["messages"] == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": "PROMPT"},
    ]
    assert r.data == {"ok": True} and r.backend == "ollama" and r.model == "m"
    assert r.input_tokens == 12 and r.output_tokens == 5


async def test_explicit_model_overrides_default():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["model"] = json.loads(request.content)["model"]
        return reply('{"ok": true}')

    r = await backend(handler).complete_json(system="s", prompt="p", schema=SCHEMA, model="other")
    assert seen["model"] == "other" and r.model == "other"


async def test_connection_refused_raises_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(LLMUnavailableError) as e:
        await backend(handler).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert "11434" in str(e.value)


async def test_missing_model_raises_unavailable_naming_the_model():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "model 'm' not found"})

    with pytest.raises(LLMUnavailableError) as e:
        await backend(handler).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert "not found" in str(e.value)


async def test_content_failing_schema_raises_output_error():
    with pytest.raises(LLMOutputError):
        await backend(lambda request: reply('{"ok": "yes"}')).complete_json(
            system="s", prompt="p", schema=SCHEMA
        )


async def test_thinking_text_around_json_is_tolerated():
    r = await backend(lambda request: reply('<think>hmm</think>\n{"ok": false}')).complete_json(
        system="s", prompt="p", schema=SCHEMA
    )
    assert r.data == {"ok": False}


async def test_think_and_context_options_are_sent_when_configured():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return reply('{"ok": true}')

    b = OllamaBackend(
        default_model="m", transport=httpx.MockTransport(handler), think=False, num_ctx=16384
    )
    await b.complete_json(system="s", prompt="p", schema=SCHEMA)
    assert seen["think"] is False and seen["options"]["num_ctx"] == 16384
    assert seen["options"]["temperature"] == 0


async def test_think_is_not_sent_by_default():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return reply('{"ok": true}')

    await backend(handler).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert "think" not in seen and "num_ctx" not in seen["options"]


async def test_model_that_rejects_think_is_retried_without_it():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "think" in body:
            return httpx.Response(400, json={"error": '"m" does not support thinking'})
        return reply('{"ok": true}')

    b = OllamaBackend(default_model="m", transport=httpx.MockTransport(handler), think=False)
    r = await b.complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True} and len(bodies) == 2 and "think" not in bodies[1]
