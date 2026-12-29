from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True)
class Completion:
    text: str
    provider: str
    model: str
    prompt_tokens: int | None
    completion_tokens: int | None
    duration_ms: int
    truncated: bool = False


@dataclass(frozen=True)
class ModelInfo:
    name: str
    provider: str
    size_bytes: int | None = None
    parameters: str | None = None
    quantization: str | None = None
    capabilities: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ProviderHealth:
    provider: str
    ok: bool
    detail: str
    models: list[ModelInfo] = field(default_factory=list)
    instructions: str | None = None


class Provider(Protocol):
    name: str

    async def health(self) -> ProviderHealth: ...

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
    ) -> Completion: ...

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]: ...
