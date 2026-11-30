"""Local models through the Ollama HTTP API. No quota, no network beyond localhost."""

from __future__ import annotations

import re
import time
from typing import Any

import httpx

from tnl.llm.base import (
    LLMResult,
    LLMTimeoutError,
    LLMUnavailableError,
    extract_json,
    validate,
)

_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


class OllamaBackend:
    name = "ollama"

    def __init__(
        self,
        default_model: str,
        base_url: str = "http://127.0.0.1:11434",
        transport: httpx.AsyncBaseTransport | None = None,
        think: bool | str | None = None,
        num_ctx: int | None = None,
    ) -> None:
        self._default_model = default_model
        self._base_url = base_url.rstrip("/")
        self._transport = transport
        self._think = think  # False, True, "low"/"medium"/"high", or None to leave the default
        self._num_ctx = num_ctx

    async def complete_json(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        model: str | None = None,
        timeout_s: float = 300.0,
    ) -> LLMResult:
        used = model or self._default_model
        options: dict[str, Any] = {"temperature": 0}
        if self._num_ctx is not None:
            options["num_ctx"] = self._num_ctx
        body: dict[str, Any] = {
            "model": used,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            "format": schema,
            "stream": False,
            "options": options,
        }
        if self._think is not None:
            body["think"] = self._think
        url = f"{self._base_url}/api/chat"
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=timeout_s) as client:
                response = await client.post(url, json=body)
                if response.status_code == 400 and "think" in body and "think" in response.text:
                    # This model has no reasoning switch; ask again without the option.
                    body.pop("think")
                    response = await client.post(url, json=body)
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(f"ollama: no answer within {timeout_s:g}s") from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailableError(f"ollama: cannot reach {url}: {exc}") from exc
        latency = time.perf_counter() - started

        if response.status_code != 200:
            raise LLMUnavailableError(
                f"ollama: HTTP {response.status_code} for model {used!r}: {response.text[:200]}"
            )

        payload = response.json()
        content = str(payload.get("message", {}).get("content", ""))
        data = extract_json(_THINK.sub("", content))
        validate(data, schema)

        tokens_in, tokens_out = payload.get("prompt_eval_count"), payload.get("eval_count")
        return LLMResult(
            data=data,
            backend=self.name,
            model=used,
            latency_s=latency,
            input_tokens=tokens_in if isinstance(tokens_in, int) else None,
            output_tokens=tokens_out if isinstance(tokens_out, int) else None,
            raw=content,
        )
