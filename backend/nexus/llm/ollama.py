import time
from typing import Any

import httpx

from nexus.errors import InvalidOutput, ModelTimeout, ModelUnavailable, RateLimited
from nexus.llm.base import Completion, ModelInfo, ProviderHealth


class OllamaProvider:
    name = "ollama"

    def __init__(self, url: str, timeout_s: float, context: int):
        self.context = context
        self.client = httpx.AsyncClient(base_url=url, timeout=httpx.Timeout(timeout_s, connect=5))
        self._caps: dict[str, list[str]] = {}

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            r = await self.client.post(path, json=body)
        except httpx.TimeoutException as e:
            raise ModelTimeout(f"Ollama did not answer in time ({type(e).__name__})") from e
        except httpx.HTTPError as e:
            raise ModelUnavailable(f"Ollama is unreachable: {type(e).__name__}") from e
        if r.status_code == 404:
            raise ModelUnavailable(
                f"Model '{body.get('model')}' is not installed. Run: ollama pull {body.get('model')}"
            )
        if r.status_code in (429, 503):
            raise RateLimited("Ollama is at capacity", float(r.headers.get("retry-after", 5)))
        if r.status_code >= 400:
            raise ModelUnavailable(f"Ollama returned HTTP {r.status_code}: {r.text[:200]}")
        return r.json()

    async def health(self) -> ProviderHealth:
        try:
            r = await self.client.get("/api/tags", timeout=5)
            r.raise_for_status()
        except httpx.HTTPError as e:
            return ProviderHealth(
                self.name,
                False,
                f"Unreachable ({type(e).__name__})",
                instructions="Start Ollama with `ollama serve` or `docker compose up ollama`, then pull a model.",
            )
        models = []
        for m in r.json().get("models", []):
            d = m.get("details", {})
            models.append(
                ModelInfo(
                    m["name"],
                    self.name,
                    m.get("size"),
                    d.get("parameter_size"),
                    d.get("quantization_level"),
                    await self.capabilities(m["name"]),
                )
            )
        return ProviderHealth(self.name, True, f"{len(models)} model(s) installed", models)

    async def capabilities(self, model: str) -> list[str]:
        if model not in self._caps:
            try:
                r = await self.client.post("/api/show", json={"model": model}, timeout=5)
                self._caps[model] = r.json().get("capabilities", []) if r.is_success else []
            except httpx.HTTPError:
                return []
        return self._caps[model]

    async def loaded(self) -> list[dict[str, Any]]:
        try:
            r = await self.client.get("/api/ps", timeout=5)
            return [
                {"name": m["name"], "size": m.get("size"), "vram": m.get("size_vram")}
                for m in r.json().get("models", [])
            ]
        except (httpx.HTTPError, ValueError):
            return []

    async def chat(self, model, messages, *, schema=None, temperature=0.2, max_tokens=1200) -> Completion:
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens, "num_ctx": self.context},
        }
        if schema:
            body["format"] = schema
        t0 = time.monotonic()
        d = await self._post("/api/chat", body)
        text = d.get("message", {}).get("content", "")
        if not text.strip():
            raise InvalidOutput("Model returned an empty response")
        return Completion(
            text,
            self.name,
            d.get("model", model),
            d.get("prompt_eval_count"),
            d.get("eval_count"),
            int((time.monotonic() - t0) * 1000),
            d.get("done_reason") == "length",
        )

    async def embed(self, model, texts):
        d = await self._post("/api/embed", {"model": model, "input": texts, "truncate": True})
        return d["embeddings"]
