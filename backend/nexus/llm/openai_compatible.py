import asyncio
import json
import time
from typing import Any

import httpx

from nexus.errors import InvalidOutput, ModelTimeout, ModelUnavailable, RateLimited
from nexus.llm.base import Completion, ModelInfo, ProviderHealth


class OpenAICompatibleProvider:
    """Optional provider for vLLM, llama.cpp, LM Studio or any hosted OpenAI-style endpoint."""

    name = "openai-compatible"

    def __init__(self, url: str, key: str | None, timeout_s: float):
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.client = httpx.AsyncClient(
            base_url=url.rstrip("/") + "/", headers=headers, timeout=httpx.Timeout(timeout_s, connect=5)
        )

    async def health(self) -> ProviderHealth:
        try:
            r = await self.client.get("models", timeout=8)
            r.raise_for_status()
            models = [ModelInfo(m["id"], self.name) for m in r.json().get("data", [])]
            return ProviderHealth(self.name, True, f"{len(models)} model(s) offered", models)
        except (httpx.HTTPError, ValueError) as e:
            return ProviderHealth(
                self.name,
                False,
                f"Unreachable ({type(e).__name__})",
                instructions="Check NEXUS_OPENAI_COMPATIBLE_URL and NEXUS_OPENAI_COMPATIBLE_KEY.",
            )

    async def chat(self, model, messages, *, schema=None, temperature=0.2, max_tokens=1200) -> Completion:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if "gpt-oss" in model:
            body["reasoning_effort"] = "low"  # leaves more of max_tokens for the answer
        if schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "output", "schema": schema},
            }
        t0 = time.monotonic()
        r = await self._post(body)
        if r.status_code == 400 and schema:
            # The endpoint refused the schema or the output did not match it. Ask for plain JSON instead;
            # the gateway still validates the result and asks for repairs.
            note = f"Answer with one JSON object that matches this JSON schema: {json.dumps(schema)}"
            body["messages"] = [*messages, {"role": "system", "content": note}]
            body["response_format"] = {"type": "json_object"}
            r = await self._post(body)
        if r.status_code == 429:
            raise RateLimited("Endpoint rate limit reached", _retry_after(r))
        if r.status_code >= 400:
            raise ModelUnavailable(f"Endpoint returned HTTP {r.status_code}: {_reason(r)}")
        d = r.json()
        text = (d["choices"][0]["message"].get("content") or "") if d.get("choices") else ""
        if not text.strip():
            raise InvalidOutput("Model returned an empty response")
        usage = d.get("usage") or {}
        return Completion(
            text,
            self.name,
            d.get("model", model),
            usage.get("prompt_tokens"),
            usage.get("completion_tokens"),
            int((time.monotonic() - t0) * 1000),
            d["choices"][0].get("finish_reason") == "length",
        )

    async def _post(self, body: dict[str, Any]) -> httpx.Response:
        """Send a chat request, waiting out short rate limits."""
        for attempt in range(5):
            try:
                r = await self.client.post("chat/completions", json=body)
            except httpx.TimeoutException as e:
                raise ModelTimeout("Endpoint did not answer in time") from e
            except httpx.HTTPError as e:
                raise ModelUnavailable(f"Endpoint is unreachable: {type(e).__name__}") from e
            wait = _retry_after(r) or 20.0
            # A long wait means a daily limit, so report it instead of hanging.
            if r.status_code != 429 or wait > 90 or attempt == 4:
                break
            await asyncio.sleep(wait + 1)
        return r

    async def embed(self, model, texts):
        raise ModelUnavailable("Embeddings are served by Ollama")


def _reason(r: httpx.Response) -> str:
    try:
        return str(r.json()["error"]["message"])[:300]
    except (KeyError, TypeError, ValueError):
        return "no reason given"


def _retry_after(r: httpx.Response) -> float | None:
    try:
        return float(r.headers["retry-after"])
    except (KeyError, ValueError):
        return None
