import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import update

from nexus.config import Settings
from nexus.db import Database
from nexus.errors import BudgetExceeded, InvalidOutput, ModelTimeout, ModelUnavailable, NexusError
from nexus.llm.base import Completion, Provider, ProviderHealth
from nexus.llm.ollama import OllamaProvider
from nexus.llm.openai_compatible import OpenAICompatibleProvider
from nexus.models import Mission, ModelCall

T = TypeVar("T", bound=BaseModel)
Emit = Callable[..., Awaitable[None]]


class Gateway:
    """Single door to every model. Records each call, successful or not, with the model that really ran."""

    def __init__(self, settings: Settings, db: Database, providers: dict[str, Provider] | None = None):
        self.s = settings
        self.db = db
        self._slots = asyncio.Semaphore(settings.model_concurrency)
        self._health: tuple[float, list[ProviderHealth]] | None = None
        if providers is None:
            providers = {
                "ollama": OllamaProvider(settings.ollama_url, settings.model_timeout_s, settings.model_context)
            }
            if settings.openai_compatible_url:
                key = settings.openai_compatible_key
                providers["openai-compatible"] = OpenAICompatibleProvider(
                    settings.openai_compatible_url,
                    key.get_secret_value() if key else None,
                    settings.model_timeout_s,
                )
        self.providers = providers

    def resolve(self, model: str) -> tuple[Provider, str]:
        """`provider/model` selects a provider explicitly; a bare name goes to Ollama."""
        head, _, tail = model.partition("/")
        if tail and head in self.providers:
            return self.providers[head], tail
        return next(iter(self.providers.values())), model

    async def health(self, fresh: bool = False) -> list[ProviderHealth]:
        if fresh or not self._health or time.monotonic() - self._health[0] > 15:
            found = await asyncio.gather(*(p.health() for p in self.providers.values()))
            self._health = (time.monotonic(), list(found))
        return self._health[1]

    async def fallback_for(self, model: str) -> str | None:
        """The lightweight model, or any installed chat model, when `model` cannot be used."""
        for h in await self.health(fresh=True):
            names = [m.name for m in h.models if "embedding" not in m.capabilities]
            for name in [self.s.lightweight_model, *names]:
                if h.ok and name in names and name != model:
                    return name if h.provider == "ollama" else f"{h.provider}/{name}"
        return None

    async def complete(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        agent: str,
        purpose: str,
        mission_id: str | None = None,
        task_id: str | None = None,
        schema: dict | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> Completion:
        if mission_id:
            await self._check_budget(mission_id)
        provider, name = self.resolve(model)
        t0 = time.monotonic()
        result: Completion | None = None
        error: str | None = None
        try:
            async with self._slots:
                async with asyncio.timeout(self.s.model_timeout_s):
                    result = await provider.chat(
                        name, messages, schema=schema, temperature=temperature, max_tokens=max_tokens
                    )
            return result
        except TimeoutError as e:
            error = "Model timed out"
            raise ModelTimeout(f"{name} exceeded {self.s.model_timeout_s:.0f}s") from e
        except NexusError as e:
            error = str(e)
            raise
        except asyncio.CancelledError:
            error = "Cancelled"
            raise
        finally:
            await asyncio.shield(
                self._record(provider.name, name, agent, purpose, mission_id, task_id, result, error, t0)
            )

    async def _check_budget(self, mission_id: str) -> None:
        async with self.db.session() as s:
            m = await s.get(Mission, mission_id)
            if m and m.tokens >= self.s.max_tokens_per_mission:
                raise BudgetExceeded(f"Mission used {m.tokens} tokens; the limit is {self.s.max_tokens_per_mission}")

    async def _record(self, provider, name, agent, purpose, mission_id, task_id, result, error, t0) -> None:
        async with self.db.session() as s:
            s.add(
                ModelCall(
                    mission_id=mission_id,
                    task_id=task_id,
                    agent=agent,
                    provider=provider,
                    model=result.model if result else name,
                    purpose=purpose,
                    ok=result is not None,
                    error=error,
                    prompt_tokens=result.prompt_tokens if result else None,
                    completion_tokens=result.completion_tokens if result else None,
                    duration_ms=int((time.monotonic() - t0) * 1000),
                )
            )
            if result and mission_id:
                used = (result.prompt_tokens or 0) + (result.completion_tokens or 0)
                await s.execute(update(Mission).where(Mission.id == mission_id).values(tokens=Mission.tokens + used))
            await s.commit()

    async def structured(
        self,
        out: type[T],
        model: str,
        messages: list[dict[str, str]],
        *,
        validate: Callable[[T], None] | None = None,
        repairs: int = 2,
        schema: dict | None = None,
        **kw,
    ) -> T:
        """Schema-constrained generation. Validation errors are fed back to the model, then raised."""
        messages = list(messages)
        schema = schema or out.model_json_schema()
        last = ""
        for _ in range(repairs + 1):
            c = await self.complete(model, messages, schema=schema, **kw)
            try:
                value = out.model_validate(json.loads(_strip_fence(c.text)))
                if validate:
                    validate(value)
                return value
            except (json.JSONDecodeError, ValidationError, ValueError) as e:
                if c.truncated:
                    # Repeating the fragment would only invite the same oversized answer. The request joins the
                    # last turn because some chat templates reject two user turns in a row.
                    last = "the reply was cut off at the length limit"
                    messages[-1] = {**messages[-1], "content": f"{messages[-1]['content']}\n\n{TOO_LONG}"}
                    continue
                last = _brief(e)
                messages += [
                    {"role": "assistant", "content": c.text[:3000]},
                    {"role": "user", "content": f"That output was rejected: {last}\nReturn corrected JSON only."},
                ]
        raise InvalidOutput(f"Model output failed validation after {repairs} repair(s): {last}")

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        """None means embeddings are unavailable; callers fall back to keyword search and say so."""
        provider = self.providers.get("ollama") or next(iter(self.providers.values()))
        try:
            return await provider.embed(self.s.embed_model, [t[:6000] for t in texts])
        except (ModelUnavailable, ModelTimeout, NexusError):
            return None


TOO_LONG = (
    "Your last reply was cut off at the length limit, so nothing was saved. Reply again with less than half the "
    "length. If you were writing a file, write one small module now and the rest in later steps."
)


def _strip_fence(t: str) -> str:
    t = t.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1].rsplit("```", 1)[0]
    return t


def _brief(e: Exception) -> str:
    if isinstance(e, ValidationError):
        return "; ".join(f"{'.'.join(map(str, i['loc']))}: {i['msg']}" for i in e.errors()[:5])
    return str(e)[:600]
