from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from nexus.config import Settings
from nexus.db import Database


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    pass


@dataclass
class ToolContext:
    mission_id: str
    task_id: str | None
    owner_id: str
    agent: str
    workspace: Path
    git_dir: Path
    settings: Settings
    db: Database
    services: Any


Handler = Callable[[ToolContext, Any], Awaitable[BaseModel]]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input: type[BaseModel]
    output: type[BaseModel]
    permission: str
    handler: Handler
    timeout_s: float = 30
    needs_approval: bool = False
    external: bool = False

    def describe(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "permission": self.permission,
            "timeout_s": self.timeout_s,
            "needs_approval": self.needs_approval,
            "returns_untrusted_content": self.external,
            "input_schema": self.input.model_json_schema(),
            "output_schema": self.output.model_json_schema(),
        }

    def signature(self) -> str:
        props = self.input.model_json_schema().get("properties", {})
        req = set(self.input.model_json_schema().get("required", []))
        args = ", ".join(f"{k}{'' if k in req else '?'}" for k in props)
        gate = " [needs human approval]" if self.needs_approval else ""
        return f"- {self.name}({args}): {self.description}{gate}"
