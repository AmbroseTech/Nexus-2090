"""Structured messages exchanged between models, agents and the orchestrator."""

from copy import deepcopy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from nexus.agents.specs import CAPABILITIES

Capability = Literal[
    "research", "strategy", "analysis", "architecture", "engineering", "security_review", "documentation", "synthesis"
]
assert set(Capability.__args__) == set(CAPABILITIES)  # type: ignore[attr-defined]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlanTask(Strict):
    key: str = Field(pattern=r"^T\d{1,2}$")
    title: str = Field(min_length=3, max_length=160)
    description: str = Field(min_length=10, max_length=1500)
    capability: Capability
    depends_on: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=6)
    mode: Literal["solo", "debate"] = "solo"
    priority: int = Field(default=5, ge=1, le=10)


class Plan(Strict):
    title: str = Field(min_length=3, max_length=120)
    complexity: Literal["simple", "moderate", "complex"]
    objectives: list[str] = Field(min_length=1, max_length=8)
    constraints: list[str] = Field(default_factory=list, max_length=8)
    tasks: list[PlanTask] = Field(min_length=1)


class Finding(Strict):
    claim: str = Field(max_length=600)
    sources: list[str] = Field(default_factory=list)


class TaskOutput(Strict):
    summary: str = Field(min_length=10, max_length=1500)
    report: str = Field(max_length=16000)
    findings: list[Finding] = Field(default_factory=list, max_length=12)
    files: list[str] = Field(default_factory=list, max_length=30)
    limitations: list[str] = Field(default_factory=list, max_length=8)


class Position(Strict):
    answer: str = Field(max_length=1200)
    evidence: list[Finding] = Field(default_factory=list, max_length=6)
    confidence: float = Field(ge=0, le=1)


class Adjudication(Strict):
    decision: str = Field(max_length=1500)
    reasoning_summary: str = Field(max_length=1500)
    disagreements: list[str] = Field(default_factory=list, max_length=6)
    missing_evidence_query: str | None = None


class CriterionJudgement(Strict):
    criterion: int
    quote: str = Field(max_length=500)
    reason: str = Field(max_length=500)
    met: bool


class ClaimJudgement(Strict):
    claim: int
    quote: str = Field(max_length=500)
    supported: bool


class Review(Strict):
    criteria: list[CriterionJudgement]
    claims: list[ClaimJudgement] = Field(default_factory=list)


class Conflict(Strict):
    first: str
    second: str
    explanation: str


class ConflictReport(Strict):
    conflicts: list[Conflict] = Field(default_factory=list, max_length=5)


class Replan(Strict):
    reason: str = Field(max_length=600)
    decision: Literal["proceed_with_gap", "replace", "block"]
    title: str = ""
    description: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=4)


class AgentMessage(Strict):
    sender: str
    recipient: str
    kind: Literal["assignment", "handoff", "submission", "verdict", "position", "decision", "lessons"]
    body: dict[str, Any]


_DROP = {
    "maxLength",
    "minLength",
    "maxItems",
    "pattern",
    "title",
    "description",
    "default",
    "format",
    "minimum",
    "maximum",
    "exclusiveMinimum",
    "exclusiveMaximum",
}


def llm_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for constrained decoding: references inlined and size limits removed.

    Grammar compilers expand large length limits into huge grammars. Limits are still enforced by pydantic.
    """
    root = model.model_json_schema()
    defs = root.pop("$defs", {})

    def walk(n: Any, props: bool = False) -> Any:
        if isinstance(n, dict):
            if "$ref" in n:
                return walk(deepcopy(defs[n["$ref"].rsplit("/", 1)[-1]]))
            out = {k: walk(v, k == "properties") for k, v in n.items() if props or k not in _DROP}
            if not props and out.get("type") == "object" and "properties" in out:
                out["required"] = list(out["properties"])
            return out
        return [walk(x) for x in n] if isinstance(n, list) else n

    return walk(root)
